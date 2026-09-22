"""Serviço central de RAG (Retrieval-Augmented Generation) com respostas estritamente fundamentadas.

Fluxo:
1. Geração de embedding com multilingual-e5-small (prefixo 'query: ')
2. Recuperação vetorial via RPC match_documents (pgvector 384)
3. Montagem determinística de contexto com metadados de fontes
4. Geração de resposta fundamentada com Qwen3 4B local
5. Devolução de resposta estruturada com citações auditáveis
"""

import re
import time
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.ingestion.ingest_service import IngestionService
from app.services.llm_provider import (
    BaseLLMProvider,
    LLMEmptyResponseError,
    LLMProviderError,
    LLMServerUnavailableError,
    LLMTimeoutError,
    get_llm_provider,
)

UNANSWERED_STANDARD_MESSAGE = "Não encontrei informação suficiente nos documentos consultados."
GREETING_RESPONSE = "Olá! Tudo bem? Como posso ajudar com sua dúvida institucional da EMSERH?"


def _is_greeting(query: str) -> bool:
    normalized = re.sub(r"\s+", " ", query.casefold().strip())
    normalized = re.sub(r"[!?.,;:]+$", "", normalized).strip()
    return bool(re.fullmatch(r"(?:oi|olá|ola|bom dia|boa tarde|boa noite)(?:,? tudo bem)?", normalized)) or normalized == "tudo bem"

SYSTEM_PROMPT = """Você é o Assistente Virtual Institucional da EMSERH (Empresa Maranhense de Serviços Hospitalares).
Sua missão é responder às dúvidas dos colaboradores utilizando ESTRITAMENTE as informações presentes no CONTEXTO DOCUMENTAL fornecido.

DIRETRIZES DE RESPOSTA FUNDAMENTADA:
1. Responda SOMENTE com base nas informações explicitamente afirmadas no contexto documental abaixo.
2. Nunca invente, deduza ou use conhecimentos prévios para preencher lacunas ou especular.
3. Se o contexto documental não contiver evidências suficientes para responder à pergunta, responda EXATAMENTE e APENAS:
   "Não encontrei informação suficiente nos documentos consultados."
4. Não mencione nomes de documentos, páginas, slides ou abas no corpo da resposta. Essas informações serão exibidas separadamente pelo sistema.
5. CONFLITOS DE INFORMAÇÃO: Se diferentes fontes apresentarem informações divergentes ou conflitantes sobre o mesmo assunto, apresente ambas as versões de forma transparente, sem tomar partido ou escolher arbitrariamente.
6. Seja conciso, direto, institucional, objetivo e cortês. Não exponha raciocínio interno, tags ou chain-of-thought."""


class SourceCitation(BaseModel):
    """Citação estruturada de uma fonte documental recuperada."""

    file_name: str
    page_number: Optional[int] = None
    slide_number: Optional[int] = None
    sheet_name: Optional[str] = None
    method: str = "native"
    confidence: Optional[float] = None
    web_view_link: Optional[str] = None
    similarity: float = Field(default=0.0)

    @property
    def location_label(self) -> str:
        """Gera rótulo humanizado da localização da informação no documento."""
        if self.page_number is not None:
            return f"Página {self.page_number}"
        elif self.slide_number is not None:
            return f"Slide {self.slide_number}"
        elif self.sheet_name is not None:
            return f"Aba '{self.sheet_name}'"
        return "Geral"


class GroundedResponse(BaseModel):
    """Resposta estruturada gerada pelo pipeline RAG institucional."""

    answer: str
    sources: List[SourceCitation] = Field(default_factory=list)
    grounding_status: str = "answered"  # 'answered', 'unanswered', 'conflicted', 'processing_error'
    similarity_scores: List[float] = Field(default_factory=list)
    retrieval_count: int = 0
    model_name: str = ""
    latency_ms: float = 0.0
    escalation_status: Optional[str] = None  # None ou 'human_review_recommended'
    provider_used: Optional[str] = None  # 'primary', 'fallback' ou None


class RagService:
    """Orquestrador do ciclo completo de busca semântica e geração fundamentada."""

    def __init__(
        self,
        ingestion_service: Optional[IngestionService] = None,
        llm_provider: Optional[BaseLLMProvider] = None,
    ) -> None:
        self.ingestion_service = ingestion_service or IngestionService()
        self.llm_provider = llm_provider or get_llm_provider()
        self.settings = get_settings()

    def _build_prompt_context(self, chunks: List[Dict[str, Any]], max_chunk_chars: int = 2500) -> str:
        """Monta o bloco textual de contexto com identificação de fontes e metadados."""
        context_parts: List[str] = []
        for idx, chunk in enumerate(chunks, start=1):
            fname = chunk.get("file_name", "Documento")
            page = chunk.get("page_number")
            slide = chunk.get("slide_number")
            sheet = chunk.get("sheet_name")
            loc = (
                f"Página {page}"
                if page
                else (f"Slide {slide}" if slide else (f"Aba '{sheet}'" if sheet else "N/A"))
            )
            text_content = chunk.get("content", "").strip()
            if len(text_content) > max_chunk_chars:
                text_content = text_content[:max_chunk_chars].rstrip() + " [...]"

            context_parts.append(
                f"--- FONTE [{idx}] ---\n"
                f"Documento: {fname} | Localização: {loc}\n"
                f"Trecho:\n{text_content}\n"
            )

        return "\n".join(context_parts)

    def _get_model_name(self) -> str:
        last_model = getattr(self.llm_provider, "last_model_name", None)
        if isinstance(last_model, str) and last_model:
            return last_model
        name = getattr(self.llm_provider, "model_name", None)
        if isinstance(name, str):
            return name
        return "unknown"

    def _get_provider_used(self) -> Optional[str]:
        val = getattr(self.llm_provider, "last_provider_used", None)
        if isinstance(val, str):
            return val
        return None

    async def answer_query(
        self,
        query: str,
        top_k: Optional[int] = None,
        threshold: Optional[float] = None,
    ) -> GroundedResponse:
        """Executa o pipeline RAG completo e devolve resposta fundamentada com auditoria."""
        clean_query = query.strip() if query else ""
        if not clean_query:
            return GroundedResponse(
                answer="Por favor, forneça uma pergunta válida.",
                grounding_status="unanswered",
                model_name=self._get_model_name(),
                provider_used=None,
            )

        if _is_greeting(clean_query):
            return GroundedResponse(
                answer=GREETING_RESPONSE,
                grounding_status="conversational",
                model_name="conversation",
                latency_ms=0.0,
            )

        start_time = time.perf_counter()
        k = top_k or self.settings.LLM_TOP_K
        sim_threshold = threshold if threshold is not None else self.settings.LLM_SIMILARITY_THRESHOLD

        # 1. Recuperação Semântica via RPC no Supabase (com prefixo query: no E5)
        try:
            chunks = await self.ingestion_service.search_similar_chunks(
                query=clean_query,
                match_count=k,
                match_threshold=sim_threshold,
            )
        except Exception as exc:
            latency = (time.perf_counter() - start_time) * 1000
            return GroundedResponse(
                answer=f"Falha ao consultar base documental: {type(exc).__name__}",
                grounding_status="processing_error",
                model_name=self._get_model_name(),
                latency_ms=round(latency, 2),
                escalation_status="human_review_recommended",
            )

        # 2. Se nenhum chunk atingiu o limiar de relevância, retorna sem chamar o LLM
        if not chunks:
            latency = (time.perf_counter() - start_time) * 1000
            return GroundedResponse(
                answer=UNANSWERED_STANDARD_MESSAGE,
                sources=[],
                grounding_status="unanswered",
                similarity_scores=[],
                retrieval_count=0,
                model_name=self._get_model_name(),
                latency_ms=round(latency, 2),
                escalation_status="human_review_recommended",
                provider_used=None,
            )

        # 3. Deduplicação e montagem das citações de fontes
        seen_contents = set()
        unique_chunks: List[Dict[str, Any]] = []
        citations: List[SourceCitation] = []
        similarity_scores: List[float] = []

        for c in chunks:
            c_text = c.get("content", "").strip()
            if c_text in seen_contents:
                continue
            seen_contents.add(c_text)
            unique_chunks.append(c)

            sim = float(c.get("similarity", 0.0))
            similarity_scores.append(round(sim, 4))
            citations.append(
                SourceCitation(
                    file_name=c.get("file_name", "Documento"),
                    page_number=c.get("page_number"),
                    slide_number=c.get("slide_number"),
                    sheet_name=c.get("sheet_name"),
                    method=c.get("method", "native"),
                    confidence=c.get("confidence"),
                    web_view_link=c.get("web_view_link"),
                    similarity=round(sim, 4),
                )
            )

        # 4. Construção do contexto e envio ao LLM
        context_str = self._build_prompt_context(unique_chunks)
        user_content = (
            f"CONTEXTO DOCUMENTAL RECUPERADO:\n"
            f"{context_str}\n\n"
            f"PERGUNTA DO COLABORADOR:\n"
            f"{clean_query}\n\n"
            f"RESPOSTA:"
        )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        # 5. Geração da resposta pelo LLM Local
        try:
            generated_answer = await self.llm_provider.generate(messages)
            latency = (time.perf_counter() - start_time) * 1000

            # 6. Avaliação do Grounding Status
            status = "answered"
            escalation = None
            lower_ans = generated_answer.lower()
            if UNANSWERED_STANDARD_MESSAGE.lower() in lower_ans or "não encontrei informação suficiente" in lower_ans:
                status = "unanswered"
                escalation = "human_review_recommended"
            elif "conflito" in lower_ans or "divergência" in lower_ans or "fontes apresentam" in lower_ans:
                status = "conflicted"

            return GroundedResponse(
                answer=generated_answer,
                sources=citations,
                grounding_status=status,
                similarity_scores=similarity_scores,
                retrieval_count=len(unique_chunks),
                model_name=self._get_model_name(),
                latency_ms=round(latency, 2),
                escalation_status=escalation,
                provider_used=self._get_provider_used(),
            )

        except (LLMServerUnavailableError, LLMTimeoutError, LLMEmptyResponseError) as err:
            latency = (time.perf_counter() - start_time) * 1000
            return GroundedResponse(
                answer=f"Serviço de geração temporariamente indisponível: {str(err)}",
                sources=citations,
                grounding_status="processing_error",
                similarity_scores=similarity_scores,
                retrieval_count=len(unique_chunks),
                model_name=self._get_model_name(),
                latency_ms=round(latency, 2),
                escalation_status="human_review_recommended",
                provider_used=self._get_provider_used(),
            )
