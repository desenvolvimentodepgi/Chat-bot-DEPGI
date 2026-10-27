"""Serviço central de RAG (Retrieval-Augmented Generation) com respostas estritamente fundamentadas.

Fluxo:
1. Geração de embedding com multilingual-e5-small (prefixo 'query: ')
2. Recuperação vetorial via RPC match_documents (pgvector 384)
3. Montagem determinística de contexto com metadados de fontes
4. Geração de resposta fundamentada com Qwen3 4B local
5. Devolução de resposta estruturada com citações auditáveis
"""

import inspect
import logging
import re
import time
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.models.attribution import AnswerDraft, AttributionDiagnostics
from app.services.attribution import GENERATION_CONTRACT, supported_sources, validate_attribution
from app.models.retrieval import (
    EvidenceConflict, QueryType, RetrievalDiagnostics, RetrievalPlan, SourceCitation,
)
from app.services.retrieval import (
    build_retrieval_plan, focus_comparison_evidences, group_evidences,
    normalize_candidates, select_context,
)
from app.services.indicator_inventory import build_indicator_inventory, is_indicator_inventory_query
from app.ingestion.ingest_service import IngestionService
from app.services.llm_provider import (
    BaseLLMProvider,
    LLMProviderError,
    generate_structured_response,
    get_llm_provider,
)

UNANSWERED_STANDARD_MESSAGE = "Não encontrei informação suficiente nos documentos consultados."
logger = logging.getLogger(__name__)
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
3. Se o contexto documental não contiver evidências suficientes para responder à pergunta, retorne claims vazio conforme o contrato JSON.
4. Ao redigir a resposta, mencione o nome do documento e a página, slide ou aba de onde extraiu o dado.
5. CONFLITOS DE INFORMAÇÃO: Se diferentes fontes apresentarem informações divergentes ou conflitantes sobre o mesmo assunto, apresente ambas as versões de forma transparente, indicando a origem de cada uma, sem tomar partido ou escolher arbitrariamente.
6. Seja conciso, direto, institucional, objetivo e cortês. Não exponha raciocínio interno, tags ou chain-of-thought.
7. Quando o contexto disser expressamente que um procedimento padroniza ou rege o tratamento perguntado, inclua seu código e nome na resposta com citação."""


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
    curation_item_id: Optional[str] = None
    curation_reviewer_name: Optional[str] = None
    curation_reviewer_sector: Optional[str] = None
    provider_used: Optional[str] = None  # 'primary', 'fallback' ou None
    query_type: QueryType = "unknown"
    retrieval: RetrievalDiagnostics = Field(default_factory=RetrievalDiagnostics)
    conflicts: List[EvidenceConflict] = Field(default_factory=list)
    consulted_sources: List[SourceCitation] = Field(default_factory=list)
    attribution: AttributionDiagnostics = Field(default_factory=AttributionDiagnostics)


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

    @staticmethod
    def _curation_metadata(chunk: Dict[str, Any]) -> Dict[str, Optional[str]]:
        """Extrai o contrato de curadoria gravado no conteúdo do chunk."""
        text = str(chunk.get("content") or "")
        if chunk.get("method") != "curation" and "[CONTEÚDO CURADO - BASE DE CONHECIMENTO DEPGI/EMSERH]" not in text:
            return {}
        def value(label: str) -> Optional[str]:
            match = re.search(rf"^{re.escape(label)}:\s*(.+)$", text, re.MULTILINE | re.IGNORECASE)
            return match.group(1).strip() if match else None
        audit = re.search(r"^Curador/Revisor:\s*(.+)$", text, re.MULTILINE | re.IGNORECASE)
        audit_text = audit.group(1) if audit else ""
        name = re.search(r"(?:^|\|)\s*Nome=([^|]+)", audit_text, re.IGNORECASE)
        sector = re.search(r"(?:^|\|)\s*Setor=([^|]+)", audit_text, re.IGNORECASE)
        origin = value("Origem") or ""
        item_match = re.search(r"Item:\s*([^|]+)", origin)
        return {
            "curation_item_id": item_match.group(1).strip() if item_match else None,
            "curation_reviewer_name": name.group(1).strip() if name else None,
            "curation_reviewer_sector": sector.group(1).strip() if sector else None,
            "curation_question": value("Dúvida do Colaborador"),
        }

    @staticmethod
    def _curated_matches_query(query: str, metadata: Dict[str, Optional[str]]) -> bool:
        """Evita que uma resposta curada de outra pergunta apareça como fonte."""
        source_question = metadata.get("curation_question") or ""
        if not source_question:
            return False
        stopwords = {"a", "o", "as", "os", "de", "da", "do", "das", "dos", "e", "em", "qual", "que", "é", "ser", "para"}
        q_tokens = {t for t in re.findall(r"[\wÀ-ÿ]+", query.lower()) if t not in stopwords and len(t) > 2}
        s_tokens = {t for t in re.findall(r"[\wÀ-ÿ]+", source_question.lower()) if t not in stopwords and len(t) > 2}
        return bool(q_tokens & s_tokens)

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
        retrieval_plan: Optional[RetrievalPlan] = None,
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
        inventory_reader = getattr(self.ingestion_service, "list_active_sheet_chunks", None)
        if is_indicator_inventory_query(clean_query) and inspect.iscoroutinefunction(inventory_reader):
            try:
                inventory_chunks = await inventory_reader(
                    self.settings.INDICATOR_PANEL_FILE_NAME,
                    self.settings.INDICATOR_PANEL_ACTIVE_SHEET,
                )
                names, sources, attribution, diagnostics = build_indicator_inventory(
                    inventory_chunks, self.settings.INDICATOR_PANEL_EXPECTED_COUNT,
                )
            except ValueError as exc:
                return GroundedResponse(
                    answer=f"Não foi possível publicar o inventário completo: {exc}",
                    grounding_status="processing_error", query_type="inventory",
                    model_name="deterministic_inventory", provider_used=None,
                    escalation_status="human_review_recommended",
                    latency_ms=round((time.perf_counter() - start_time) * 1000, 2),
                )
            except Exception as exc:
                return GroundedResponse(
                    answer=("Não foi possível conferir o inventário completo da aba vigente "
                            f"({type(exc).__name__})."),
                    grounding_status="processing_error", query_type="inventory",
                    model_name="deterministic_inventory", provider_used=None,
                    escalation_status="human_review_recommended",
                    latency_ms=round((time.perf_counter() - start_time) * 1000, 2),
                )
            answer = (f"A aba '{self.settings.INDICATOR_PANEL_ACTIVE_SHEET}' de "
                      f"'{self.settings.INDICATOR_PANEL_FILE_NAME}' contém {len(names)} indicadores:\n\n"
                      + "\n".join(f"{index}. {name}" for index, name in enumerate(names, 1)))
            return GroundedResponse(
                answer=answer, sources=sources, consulted_sources=sources,
                attribution=attribution, grounding_status="answered",
                retrieval_count=len(sources), query_type="inventory", retrieval=diagnostics,
                model_name="deterministic_inventory", provider_used=None,
                latency_ms=round((time.perf_counter() - start_time) * 1000, 2),
            )
        k = top_k or self.settings.LLM_TOP_K
        plan = retrieval_plan or build_retrieval_plan(clean_query, k, top_k)
        diagnostics = RetrievalDiagnostics()
        sim_threshold = threshold if threshold is not None else self.settings.LLM_SIMILARITY_THRESHOLD

        # 1. Recuperação Semântica via RPC no Supabase (com prefixo query: no E5)
        try:
            chunks = await self.ingestion_service.search_similar_chunks(
                query=clean_query,
                match_count=plan.candidate_limit,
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
                query_type=plan.query_type,
                retrieval=diagnostics,
            )

        # Limite defensivo mesmo para adaptadores que retornem mais que o solicitado.
        chunks = chunks[:plan.candidate_limit]
        diagnostics.candidates_found = len(chunks)
        # Respostas curadas só participam quando a pergunta coincide com a dúvida curada.
        filtered_chunks: List[Dict[str, Any]] = []
        for chunk in chunks:
            metadata = self._curation_metadata(chunk)
            if metadata and not self._curated_matches_query(clean_query, metadata):
                continue
            if metadata:
                chunk = {**chunk, "_curation_metadata": metadata}
            filtered_chunks.append(chunk)
        normalized = normalize_candidates(filtered_chunks)
        if plan.query_type == "comparison":
            normalized = focus_comparison_evidences(clean_query, normalized)
        groups, conflicts = group_evidences(normalized)
        diagnostics.normalized_evidences = len(normalized)
        diagnostics.evidence_groups = len(groups)
        diagnostics.omitted_as_duplicate = len(normalized) - len(groups)
        selected, context_str = select_context(groups, conflicts, plan, diagnostics)

        # Sem evidência utilizável, não chama o LLM nem inventa contexto.
        if not selected:
            latency = (time.perf_counter() - start_time) * 1000
            return GroundedResponse(
                answer=("As fontes recuperadas apresentam possíveis divergências. "
                        "Não foi possível incluir todas as variantes para fundamentar uma resposta."
                        if conflicts else UNANSWERED_STANDARD_MESSAGE),
                sources=[],
                grounding_status="conflicted" if conflicts else "unanswered",
                similarity_scores=[],
                retrieval_count=0,
                model_name=self._get_model_name(),
                latency_ms=round(latency, 2),
                escalation_status="human_review_recommended",
                provider_used=None,
                query_type=plan.query_type,
                retrieval=diagnostics,
                conflicts=conflicts,
            )

        consulted_sources = [e.citation() for e in selected]

        # 4. Construção do contexto e envio ao LLM
        instructions = ""
        if plan.query_type in {"inventory", "summary", "comparison"}:
            instructions = ("A recuperação é limitada: descreva apenas as evidências presentes, "
                            "sem afirmar que a lista ou cobertura é completa.\n")
        if conflicts:
            instructions += ("Foram detectadas possíveis divergências entre evidências recuperadas. "
                             "Apresente as variantes presentes com suas fontes; não escolha uma versão "
                             "como definitiva. Não conclua sobre variantes ausentes do contexto.\n")
        user_content = (
            f"{instructions}"
            f"CONTEXTO DOCUMENTAL RECUPERADO:\n"
            f"{context_str}\n\n"
            f"PERGUNTA DO COLABORADOR:\n"
            f"{clean_query}\n\n"
            f"RESPOSTA:"
        )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT + GENERATION_CONTRACT},
            {"role": "user", "content": user_content},
        ]

        # 5. Geração estruturada e verificação pelo provedor configurado.
        stage = "generation"
        try:
            draft = await generate_structured_response(
                self.llm_provider, messages, AnswerDraft, max_tokens=1200,
            )
            stage = "verification"
            attribution = await validate_attribution(draft, clean_query, selected, self.llm_provider)
            citations = supported_sources(attribution, selected)
            # Uma resposta não pode escolher silenciosamente só uma variante conflitante.
            supported_ids = {source.evidence_id for source in citations}
            conflict_keys = {conflict.entity_key for conflict in conflicts}
            required_ids = {e.evidence_id for e in selected if e.entity_key in conflict_keys}
            if attribution.status == "verified" and not required_ids <= supported_ids:
                attribution.status = "rejected"
                attribution.reason = "incomplete_conflict_coverage"
                attribution.claims = []
                citations = []
            verified = attribution.status == "verified"
            generated_answer = ("\n\n".join(claim.text for claim in attribution.claims)
                                if verified else UNANSWERED_STANDARD_MESSAGE)
            reported_conflict = verified and any(word in generated_answer.lower()
                                                 for word in ("conflito", "divergência", "fontes apresentam"))
            if conflicts or reported_conflict:
                status = "conflicted"
                generated_answer = "As fontes recuperadas apresentam possíveis divergências.\n\n" + generated_answer
            else:
                status = "answered" if verified else "unanswered"
            escalation = None if verified else "human_review_recommended"
            latency = (time.perf_counter() - start_time) * 1000

            curated = next((source for source in citations if source.is_curated), None)
            return GroundedResponse(
                answer=generated_answer,
                sources=citations,
                consulted_sources=consulted_sources,
                attribution=attribution,
                grounding_status=status,
                similarity_scores=[round(source.similarity, 4) for source in citations],
                retrieval_count=len(selected),
                query_type=plan.query_type,
                retrieval=diagnostics,
                conflicts=conflicts,
                model_name=self._get_model_name(),
                latency_ms=round(latency, 2),
                escalation_status=escalation,
                curation_item_id=curated.curation_item_id if curated else None,
                curation_reviewer_name=curated.curation_reviewer_name if curated else None,
                curation_reviewer_sector=curated.curation_reviewer_sector if curated else None,
                provider_used=self._get_provider_used(),
            )

        except LLMProviderError as exc:
            logger.warning("Falha RAG: etapa=%s erro=%s", stage, type(exc).__name__)
            latency = (time.perf_counter() - start_time) * 1000
            return GroundedResponse(
                answer="Serviço de geração ou validação temporariamente indisponível.",
                sources=[],
                consulted_sources=consulted_sources,
                attribution=AttributionDiagnostics(status="rejected", reason="provider_unavailable"),
                grounding_status="processing_error",
                similarity_scores=[],
                retrieval_count=len(selected),
                query_type=plan.query_type,
                retrieval=diagnostics,
                conflicts=conflicts,
                model_name=self._get_model_name(),
                latency_ms=round(latency, 2),
                escalation_status="human_review_recommended",
                provider_used=self._get_provider_used(),
            )
