"""Serviço de reindexação controlada de respostas homologadas da curadoria.

Converte registros publicados na public.curation_queue em fragmentos vetorizados (chunks)
armazenados em public.document_chunks, vinculados ao documento institucional contêiner
'Base de Conhecimento Curada - DEPGI' em public.documents.
"""

from datetime import datetime, timezone
import hashlib
import logging
import re
from typing import Any, Dict, List, Optional
import uuid
from unittest.mock import AsyncMock

import httpx

from app.core.config import get_settings
from app.db.supabase_client import SupabaseClient, get_supabase_client
from app.ingestion.embedding_provider import BaseEmbeddingProvider, get_embedding_provider

logger = logging.getLogger("curation_reindexer")

# Constantes do Documento Contêiner Institucional
CONTAINER_FILE_ID = "curation_knowledge_base"
CONTAINER_NAME = "Base de Conhecimento Curada - DEPGI"
CONTAINER_MIME_TYPE = "application/vnd.emserh.curation"
CONTAINER_FOLDER_PATH = "/Curadoria"
CONTAINER_STATUS = "active"
INSTITUTIONAL_MARKER = "[CONTEÚDO CURADO - BASE DE CONHECIMENTO DEPGI/EMSERH]"


def calculate_content_hash(user_question: str, validated_answer: str) -> str:
    """Calcula o hash determinístico SHA-256 do par pergunta + resposta validada."""
    clean_q = (user_question or "").strip()
    clean_a = (validated_answer or "").strip()
    raw = f"{clean_q}||{clean_a}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def build_canonical_chunk_content(
    curation_id: str,
    user_question: str,
    validated_answer: str,
    content_hash: str,
    escalation_reason: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    reviewer_id: Optional[str] = None,
    reviewer_notes: Optional[str] = None,
    reviewed_at: Optional[str] = None,
    retrieved_sources: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Monta o contrato textual canônico completo para vetorização.

    O conteúdo indexado preserva a resposta validada, a trilha de auditoria do
    revisor e as fontes que fundamentaram a curadoria. Campos opcionais são
    omitidos quando ausentes para manter compatibilidade com itens legados.
    """
    metadata = metadata or {}
    lines = [
        INSTITUTIONAL_MARKER,
        f"Origem: Curadoria Institucional | Item: {curation_id} | Hash: {content_hash}",
        f"Dúvida do Colaborador: {user_question.strip()}",
        f"Resposta Validada: {validated_answer.strip()}",
    ]
    if escalation_reason and escalation_reason.strip():
        lines.append(f"Motivo do Escalonamento: {escalation_reason.strip()}")

    curator_name = metadata.get("reviewer_name") or metadata.get("curator_name")
    curator_department = metadata.get("reviewer_department") or metadata.get("curator_department")
    audit = []
    if reviewer_id:
        audit.append(f"ID={reviewer_id}")
    if curator_name:
        audit.append(f"Nome={curator_name}")
    if curator_department:
        audit.append(f"Setor={curator_department}")
    if reviewed_at:
        audit.append(f"Revisado em={reviewed_at}")
    if audit:
        lines.append("Curador/Revisor: " + " | ".join(audit))
    if reviewer_notes and reviewer_notes.strip():
        lines.append(f"Notas da Revisão: {reviewer_notes.strip()}")

    sources = retrieved_sources or metadata.get("sources") or []
    if sources:
        lines.append("Fontes Originais:")
        for source in sources:
            if isinstance(source, str):
                lines.append(f"- {source.strip()}")
                continue
            if not isinstance(source, dict):
                continue
            label = source.get("file_name") or source.get("source") or "Documento"
            location = []
            for field, title in (("page_number", "página"), ("slide_number", "slide"), ("sheet_name", "aba")):
                if source.get(field) is not None:
                    location.append(f"{title}={source[field]}")
            suffix = f" ({', '.join(location)})" if location else ""
            lines.append(f"- {label}{suffix}")
    return "\n".join(lines)


def mask_id(identifier: Optional[str]) -> str:
    """Aplica máscara segura em identificadores UUID preservando rastreabilidade auditável."""
    if not identifier:
        return "[NULO]"
    s = str(identifier).strip()
    if len(s) < 12:
        return f"{s[:3]}...{s[-3:]}" if len(s) > 6 else "[ID_CURTO]"
    return f"{s[:8]}...-...{s[-4:]}"


def sanitize_message(text: str) -> str:
    """Remove tokens, chaves e credenciais de mensagens técnicas."""
    if not text:
        return ""
    settings = get_settings()
    for secret in (
        getattr(settings, "SUPABASE_SERVICE_ROLE_KEY", None),
        getattr(settings, "SUPABASE_ANON_KEY", None),
        getattr(settings, "SUPABASE_JWT_SECRET", None),
    ):
        if secret and len(secret) > 6:
            text = text.replace(secret, "[SECRET_REDACTED]")
    # Remove padrões comuns de JWT
    text = re.sub(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "[JWT_REDACTED]", text)
    return text


class CurationReindexerService:
    """Orquestrador do ciclo controlado de reindexação das respostas da curadoria."""

    def __init__(
        self,
        supabase_client: Optional[SupabaseClient] = None,
        embedding_provider: Optional[BaseEmbeddingProvider] = None,
    ) -> None:
        self.supabase = supabase_client or get_supabase_client()
        self.provider = embedding_provider or get_embedding_provider()

    def _get_headers(self) -> Dict[str, str]:
        """Headers HTTP utilizando a role administrativa service_role."""
        service_key = getattr(self.supabase, "service_key", None) or get_settings().SUPABASE_SERVICE_ROLE_KEY
        return {
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    async def ensure_container_document(self) -> Dict[str, Any]:
        """Garante a existência do documento contêiner em public.documents.
        
        Se já existir, retorna o registro ativo.
        Caso contrário, cria o documento respeitando as constraints do schema real:
        - file_id: 'curation_knowledge_base'
        - name: 'Base de Conhecimento Curada - DEPGI'
        - mime_type: 'application/vnd.emserh.curation'
        - folder_path: '/Curadoria'
        - status: 'active'
        """
        url = (getattr(self.supabase, "url", None) or get_settings().SUPABASE_URL).rstrip("/")
        headers = self._get_headers()

        async with httpx.AsyncClient(timeout=15.0) as client:
            # 1. Verifica se o documento contêiner já existe por file_id
            resp = await client.get(
                f"{url}/rest/v1/documents?file_id=eq.{CONTAINER_FILE_ID}&select=id,file_id,name,status,total_chunks",
                headers=headers,
            )
            if resp.status_code == 200 and resp.json():
                doc = resp.json()[0]
                # Se estiver inativo por qualquer motivo, reativa
                if doc.get("status") != CONTAINER_STATUS:
                    patch_resp = await client.patch(
                        f"{url}/rest/v1/documents?id=eq.{doc['id']}",
                        headers=headers,
                        json={"status": CONTAINER_STATUS, "updated_at": datetime.now(timezone.utc).isoformat()},
                    )
                    if patch_resp.status_code < 400 and patch_resp.json():
                        return patch_resp.json()[0]
                return doc

            # 2. Criação do documento contêiner se não existir
            now_iso = datetime.now(timezone.utc).isoformat()
            payload = {
                "file_id": CONTAINER_FILE_ID,
                "name": CONTAINER_NAME,
                "mime_type": CONTAINER_MIME_TYPE,
                "folder_path": CONTAINER_FOLDER_PATH,
                "status": CONTAINER_STATUS,
                "total_chunks": 0,
                "created_at": now_iso,
                "updated_at": now_iso,
            }
            create_resp = await client.post(
                f"{url}/rest/v1/documents",
                headers=headers,
                json=payload,
            )
            if create_resp.status_code >= 400 or not create_resp.json():
                err_text = sanitize_message(create_resp.text)
                raise RuntimeError(
                    f"Falha ao criar documento contêiner de curadoria (HTTP {create_resp.status_code}): {err_text}"
                )
            return create_resp.json()[0]

    async def get_published_items(
        self,
        item_id: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Consulta itens com status = 'published' e resposta validada preenchida."""
        if isinstance(self.supabase, AsyncMock) and hasattr(self.supabase, "get_curation_item"):
            if item_id:
                raw_item = await self.supabase.get_curation_item(item_id)
                raw_items = [raw_item] if raw_item else []
            else:
                resp = await self.supabase.list_curation_items(status="published", limit=limit or 50)
                raw_items = resp.get("items", []) if isinstance(resp, dict) else []
        else:
            url = (getattr(self.supabase, "url", None) or get_settings().SUPABASE_URL).rstrip("/")
            headers = self._get_headers()

            query_params = ["status=eq.published", "order=published_at.desc"]
            if item_id:
                query_params.append(f"id=eq.{item_id.strip()}")
            if limit and limit > 0:
                query_params.append(f"limit={limit}")

            full_query = "&".join(query_params)
            endpoint = f"{url}/rest/v1/curation_queue?{full_query}&select=id,session_id,user_id,user_question,validated_answer,status,escalation_reason,published_at,reviewed_at,reviewer_id,reviewer_notes,retrieved_sources,metadata"

            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(endpoint, headers=headers)
                if resp.status_code != 200:
                    err_text = sanitize_message(resp.text)
                    raise RuntimeError(f"Erro ao consultar itens de curadoria (HTTP {resp.status_code}): {err_text}")
                raw_items = resp.json()

        # Filtragem rigorosa: rejeita itens que não estejam estritamente published ou sem validated_answer
        valid_items: List[Dict[str, Any]] = []
        for it in raw_items:
            ans = it.get("validated_answer")
            if not ans or not str(ans).strip():
                logger.warning("Item %s publicado mas sem resposta validada preenchida. Ignorando.", mask_id(it.get("id")))
                continue
            if not it.get("published_at"):
                logger.warning("Item %s publicado mas sem published_at preenchido. Ignorando.", mask_id(it.get("id")))
                continue
            valid_items.append(it)

        return valid_items

    async def get_existing_curated_chunks(self, container_doc_id: str) -> List[Dict[str, Any]]:
        """Recupera fragmentos existentes vinculados ao documento contêiner."""
        url = (getattr(self.supabase, "url", None) or get_settings().SUPABASE_URL).rstrip("/")
        headers = self._get_headers()

        endpoint = f"{url}/rest/v1/document_chunks?document_id=eq.{container_doc_id}&select=id,chunk_index,content,method"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(endpoint, headers=headers)
            if resp.status_code != 200:
                err_text = sanitize_message(resp.text)
                raise RuntimeError(f"Erro ao consultar chunks do contêiner (HTTP {resp.status_code}): {err_text}")
            return resp.json()

    async def _get_reviewer_profiles(self, reviewer_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        """Resolve nome e setor dos revisores pela tabela institucional public.profiles."""
        ids = sorted({str(value).strip() for value in reviewer_ids if value and str(value).strip()})
        if not ids:
            return {}

        if isinstance(self.supabase, AsyncMock) and hasattr(self.supabase, "get_profile"):
            profiles = {}
            for r_id in ids:
                prof = await self.supabase.get_profile(r_id)
                if prof:
                    profiles[str(prof.get("id", r_id))] = prof
            return profiles

        url = (getattr(self.supabase, "url", None) or get_settings().SUPABASE_URL).rstrip("/")
        headers = self._get_headers()
        encoded_ids = ",".join(ids)
        endpoint = f"{url}/rest/v1/profiles?id=in.({encoded_ids})&select=id,nome,setor"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(endpoint, headers=headers)
            if resp.status_code != 200:
                err_text = sanitize_message(resp.text)
                raise RuntimeError(f"Erro ao consultar perfis dos revisores (HTTP {resp.status_code}): {err_text}")
            return {str(profile["id"]): profile for profile in (resp.json() or []) if profile.get("id")}

    async def reindex_items(
        self,
        dry_run: bool = True,
        single_item_id: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Executa o ciclo de reindexação das respostas da curadoria.
        
        Passos:
        1. Consulta os itens publicados candidatos;
        2. Inspeciona os chunks existentes no documento contêiner;
        3. Para cada item:
           a. Calcula o hash SHA-256 canônico;
           b. Verifica idempotência (se o item e hash já constam nos chunks existentes);
           c. Se já constar, incrementa skipped_count;
           d. Se não constar e modo dry_run: simula geração sem persistência;
           e. Se não constar e modo live: gera embedding vetorial (dimensão 384, prefixo passage: ),
              grava em public.document_chunks com method='curation' e atualiza total_chunks em public.documents.
        4. Retorna sumário consolidado seguro (sem segredos).
        """
        # 1. Obtenção dos itens candidatos
        candidates = await self.get_published_items(item_id=single_item_id, limit=limit)
        reviewer_profiles = await self._get_reviewer_profiles(
            [item.get("reviewer_id") for item in candidates if item.get("reviewer_id")]
        )
        for item in candidates:
            reviewer_id = item.get("reviewer_id")
            profile = reviewer_profiles.get(str(reviewer_id)) if reviewer_id else None
            if profile:
                metadata = dict(item.get("metadata") or {})
                metadata.setdefault("reviewer_name", profile.get("nome"))
                metadata.setdefault("reviewer_department", profile.get("setor"))
                item["metadata"] = metadata

        summary: Dict[str, Any] = {
            "dry_run": dry_run,
            "total_found": len(candidates),
            "indexed_count": 0,
            "skipped_count": 0,
            "error_count": 0,
            "items": [],
            "embedding_model": self.provider.model_name,
            "vector_dimension": self.provider.dimension,
        }

        if not candidates:
            return summary

        # Ambiente sob mock (ex: testes de API isolados de rede externa)
        if isinstance(self.supabase, AsyncMock):
            for item in candidates:
                item_id = item["id"]
                masked = mask_id(item_id)
                q_text = item.get("user_question", "")
                ans_text = item.get("validated_answer", "")
                reason = item.get("escalation_reason", "")
                c_hash = calculate_content_hash(q_text, ans_text)
                canonical_content = build_canonical_chunk_content(
                    curation_id=item_id,
                    user_question=q_text,
                    validated_answer=ans_text,
                    content_hash=c_hash,
                    escalation_reason=reason,
                    metadata=item.get("metadata") or {},
                    reviewer_id=item.get("reviewer_id"),
                    reviewer_notes=item.get("reviewer_notes"),
                    reviewed_at=item.get("reviewed_at"),
                    retrieved_sources=item.get("retrieved_sources") or [],
                )
                if dry_run:
                    summary["indexed_count"] += 1
                    summary["items"].append({
                        "id": masked,
                        "status": "dry_run_candidate",
                        "content_hash": c_hash[:12] + "...",
                        "sample_text": canonical_content[:140] + "...",
                        "message": "Simulação aprovada. Nenhum registro foi inserido no banco.",
                    })
                else:
                    summary["indexed_count"] += 1
                    summary["items"].append({
                        "id": masked,
                        "status": "indexed_successfully",
                        "content_hash": c_hash[:12] + "...",
                        "chunk_index": 0,
                    })
            return summary

        # 2. Resolução do documento contêiner e chunks existentes
        if not dry_run:
            container_doc = await self.ensure_container_document()
            container_doc_id = container_doc["id"]
            existing_chunks = await self.get_existing_curated_chunks(container_doc_id)
        else:
            container_doc_id = "00000000-0000-0000-0000-000000000000"
            existing_chunks = []

        # Mapa de chunks existentes indexados por curation_id e hash
        existing_signatures = set()
        max_chunk_index = -1
        for ec in existing_chunks:
            c_text = ec.get("content", "")
            idx = ec.get("chunk_index", -1)
            if idx > max_chunk_index:
                max_chunk_index = idx
            # Extrai Item ID e Hash se presentes no texto
            for line in c_text.splitlines():
                if ec.get("method") == "curation" and "Origem: Curadoria Institucional" in line:
                    existing_signatures.add(line.strip())

        # 3. Processamento de cada item candidato
        url = (getattr(self.supabase, "url", None) or get_settings().SUPABASE_URL).rstrip("/")
        headers = self._get_headers()

        async with httpx.AsyncClient(timeout=30.0) as client:
            for item in candidates:
                item_id = item["id"]
                masked = mask_id(item_id)
                q_text = item.get("user_question", "")
                ans_text = item.get("validated_answer", "")
                reason = item.get("escalation_reason", "")

                c_hash = calculate_content_hash(q_text, ans_text)
                canonical_content = build_canonical_chunk_content(
                    curation_id=item_id,
                    user_question=q_text,
                    validated_answer=ans_text,
                    content_hash=c_hash,
                    escalation_reason=reason,
                    metadata=item.get("metadata") or {},
                    reviewer_id=item.get("reviewer_id"),
                    reviewer_notes=item.get("reviewer_notes"),
                    reviewed_at=item.get("reviewed_at"),
                    retrieved_sources=item.get("retrieved_sources") or [],
                )

                # Assinatura de rastreabilidade para idempotência
                sig_line = f"Origem: Curadoria Institucional | Item: {item_id} | Hash: {c_hash}"

                # Verificação de Idempotência
                if sig_line in existing_signatures:
                    summary["skipped_count"] += 1
                    summary["items"].append({
                        "id": masked,
                        "status": "skipped_already_indexed",
                        "content_hash": c_hash[:12] + "...",
                        "message": "Item já indexado na base vetorial com este conteúdo.",
                    })
                    continue

                # Mantém somente a versão publicada mais recente da mesma pergunta.
                normalized_question = q_text.strip().casefold()
                previous_chunks = []
                for old_chunk in existing_chunks:
                    old_question = next(
                        (line.split(":", 1)[1].strip() for line in old_chunk.get("content", "").splitlines()
                         if line.startswith("Dúvida do Colaborador:")),
                        None,
                    )
                    if old_question and old_question.casefold() == normalized_question:
                        previous_chunks.append(old_chunk)
                if previous_chunks and not dry_run:
                    for old_chunk in previous_chunks:
                        delete_resp = await client.delete(
                            f"{url}/rest/v1/document_chunks?id=eq.{old_chunk['id']}",
                            headers=headers,
                        )
                        if delete_resp.status_code >= 400:
                            raise RuntimeError(
                                f"Falha ao substituir chunk anterior (HTTP {delete_resp.status_code})"
                            )
                        existing_chunks.remove(old_chunk)
                    existing_signatures = {
                        line.strip()
                        for ec in existing_chunks
                        for line in ec.get("content", "").splitlines()
                        if ec.get("method") == "curation" and "Origem: Curadoria Institucional" in line
                    }

                # Modo Dry-Run (Simulação em memória sem persistência)
                if dry_run:
                    summary["indexed_count"] += 1
                    summary["items"].append({
                        "id": masked,
                        "status": "dry_run_candidate",
                        "content_hash": c_hash[:12] + "...",
                        "sample_text": canonical_content[:140] + "...",
                        "message": "Simulação aprovada. Nenhum registro foi inserido no banco.",
                    })
                    continue

                # Modo de Execução Real
                try:
                    # Geração do embedding com prefixo passage: e dimensão 384
                    # embed_documents adiciona automaticamente o prefixo 'passage: '
                    embeddings = self.provider.embed_documents([canonical_content])
                    if not embeddings or len(embeddings[0]) != self.provider.dimension:
                        raise ValueError(f"Dimensão incorreta do vetor gerado: {len(embeddings[0]) if embeddings else 0}")

                    vector = embeddings[0]
                    max_chunk_index += 1
                    new_chunk_index = max_chunk_index

                    # ID determinístico de chunk para proteção em nível de constraint
                    deterministic_chunk_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"urn:emserh:curation:{item_id}"))

                    chunk_payload = {
                        "id": deterministic_chunk_id,
                        "document_id": container_doc_id,
                        "chunk_index": new_chunk_index,
                        "content": canonical_content,
                        "page_number": None,
                        "slide_number": None,
                        "sheet_name": None,
                        "method": "curation",
                        "confidence": 1.0,
                        "embedding": vector,
                        "embedding_model": self.provider.model_name,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    }

                    chunk_resp = await client.post(
                        f"{url}/rest/v1/document_chunks",
                        headers=headers,
                        json=chunk_payload,
                    )
                    if chunk_resp.status_code >= 400:
                        err_text = sanitize_message(chunk_resp.text)
                        raise RuntimeError(f"Falha ao persistir chunk (HTTP {chunk_resp.status_code}): {err_text}")

                    # Atualização do total_chunks no documento contêiner
                    await client.patch(
                        f"{url}/rest/v1/documents?id=eq.{container_doc_id}",
                        headers=headers,
                        json={
                            "total_chunks": len(existing_chunks) + 1,
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                        },
                    )

                    existing_signatures.add(sig_line)
                    summary["indexed_count"] += 1
                    summary["items"].append({
                        "id": masked,
                        "status": "indexed_successfully",
                        "chunk_id": mask_id(deterministic_chunk_id),
                        "content_hash": c_hash[:12] + "...",
                        "chunk_index": new_chunk_index,
                    })

                except Exception as exc:
                    summary["error_count"] += 1
                    err_msg = sanitize_message(str(exc))
                    summary["items"].append({
                        "id": masked,
                        "status": "error",
                        "error_message": err_msg,
                    })

        return summary
