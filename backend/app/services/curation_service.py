"""Serviço de negócio para o fluxo de Curadoria Mínima do Chat-bot-DEPGI."""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status

from app.db.supabase_client import SupabaseClient
from app.services.curation_reindexer import CurationReindexerService

logger = logging.getLogger("curation_service")

VALID_CURATION_STATUSES = ("pending", "approved", "rejected", "published")
VALID_ESCALATION_REASONS = (
    "no_evidence",
    "low_confidence",
    "processing_error",
    "conflicting_sources",
    "manual_review",
    "user_reported_incorrect",
)

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_PUBLISHED = "published"


class CurationService:
    """Gerencia a fila de curadoria de perguntas não respondidas ou com necessidade de revisão humana."""

    def __init__(self, supabase: SupabaseClient):
        self.supabase = supabase

    async def create_pending_from_rag(
        self,
        query: str,
        rag_response: Any,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Avalia a resposta RAG e cria automaticamente um item pendente na fila de curadoria se necessário."""
        # Se for GroundedResponse ou BaseModel Pydantic, converte para dict
        if hasattr(rag_response, "model_dump"):
            resp_dict = rag_response.model_dump()
        elif hasattr(rag_response, "dict"):
            resp_dict = rag_response.dict()
        elif isinstance(rag_response, dict):
            resp_dict = rag_response
        else:
            resp_dict = {}

        rag_status = resp_dict.get("status") or resp_dict.get("grounding_status")
        escalation_status = resp_dict.get("escalation_status")
        escalation_reason = resp_dict.get("escalation_reason")

        needs_curation = (
            rag_status in ("unanswered", "processing_error")
            or escalation_status == "human_review_recommended"
            or escalation_reason in ("conflicting_sources", "processing_error", "unanswered", "no_evidence", "low_confidence", "manual_review")
        )

        if not needs_curation:
            return None

        # Mapeamento seguro do motivo de escalonamento
        if escalation_reason in VALID_ESCALATION_REASONS:
            reason = escalation_reason
        elif escalation_reason == "unanswered":
            reason = "no_evidence"
        elif rag_status == "processing_error":
            reason = "processing_error"
        elif rag_status == "unanswered":
            reason = "no_evidence"
        elif escalation_status == "human_review_recommended":
            reason = "manual_review"
        else:
            reason = "no_evidence"

        # Sanitização de fontes recuperadas para persistência
        raw_context = resp_dict.get("sources") or resp_dict.get("consulted_sources") or resp_dict.get("context") or []
        sanitized_context = []
        if isinstance(raw_context, list):
            for ctx in raw_context:
                if hasattr(ctx, "model_dump"):
                    c_dict = ctx.model_dump()
                elif hasattr(ctx, "dict"):
                    c_dict = ctx.dict()
                elif isinstance(ctx, dict):
                    c_dict = ctx
                elif isinstance(ctx, str):
                    c_dict = {"text": ctx[:500]}
                else:
                    c_dict = {"text": str(ctx)[:500]}

                sanitized_context.append({
                    "file_name": c_dict.get("file_name") or c_dict.get("source") or "Documento",
                    "similarity": c_dict.get("similarity"),
                    "page_number": c_dict.get("page_number"),
                    "slide_number": c_dict.get("slide_number"),
                    "sheet_name": c_dict.get("sheet_name"),
                    "evidence_id": c_dict.get("evidence_id"),
                    "chunk_id": c_dict.get("chunk_id"),
                    "source_document_id": c_dict.get("source_document_id"),
                    "support_status": c_dict.get("support_status"),
                    "snippet": (c_dict.get("content") or c_dict.get("text") or "")[:500],
                })

        metadata = {
            "model": resp_dict.get("model_name") or resp_dict.get("model"),
            "rag_status": rag_status,
            "escalation_status": escalation_status,
            "error": resp_dict.get("error"),
            "attribution": resp_dict.get("attribution"),
        }

        item_data = {
            "session_id": session_id,
            "user_id": user_id,
            "user_question": query.strip(),
            "generated_answer": resp_dict.get("answer"),
            "validated_answer": None,
            "status": STATUS_PENDING,
            "escalation_reason": reason,
            "retrieved_sources": sanitized_context,
            "metadata": metadata,
            "reviewer_id": None,
            "reviewer_notes": None,
        }

        try:
            logger.info("Encaminhando pergunta não respondida/escalada para fila de curadoria: query='%s'", query[:60])
            created = await self.supabase.insert_curation_item(item_data)
            return created
        except Exception as e:
            logger.error("Falha ao registrar item na fila de curadoria: %s", e)
            return None

    async def list_items(
        self, status_filter: Optional[str] = None, limit: int = 50, offset: int = 0
    ) -> Dict[str, Any]:
        """Lista registros da fila de curadoria com suporte a filtro e paginação."""
        if status_filter:
            if status_filter not in VALID_CURATION_STATUSES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Status de curadoria inválido '{status_filter}'. Valores válidos: {list(VALID_CURATION_STATUSES)}",
                )

        result = await self.supabase.list_curation_items(status=status_filter, limit=limit, offset=offset)
        return {
            "total": result.get("total", 0),
            "items": result.get("items", []),
            "limit": limit,
            "offset": offset,
        }

    async def get_item(self, item_id: str) -> Dict[str, Any]:
        """Recupera um item específico da fila de curadoria."""
        item = await self.supabase.get_curation_item(item_id)
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Item de curadoria '{item_id}' não encontrado.",
            )
        return item

    async def update_validated_answer(
        self, item_id: str, validated_answer: str, reviewer_id: str, reviewer_notes: Optional[str] = None
    ) -> Dict[str, Any]:
        """Edita a resposta validada de um item em curadoria."""
        item = await self.get_item(item_id)

        if item.get("status") == STATUS_PUBLISHED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Não é possível alterar resposta de item já publicado.",
            )

        if not validated_answer or not validated_answer.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A resposta validada não pode ser vazia.",
            )

        updates: Dict[str, Any] = {
            "validated_answer": validated_answer.strip(),
            "reviewer_id": reviewer_id,
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
        }
        if reviewer_notes is not None:
            updates["reviewer_notes"] = reviewer_notes

        return await self.supabase.update_curation_item(item_id, updates)

    async def approve_item(
        self,
        item_id: str,
        reviewer_id: str,
        validated_answer: Optional[str] = None,
        reviewer_notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Aprova um item de curadoria."""
        item = await self.get_item(item_id)

        if item.get("status") == STATUS_PUBLISHED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Não é possível alterar status de item já publicado.",
            )

        updates: Dict[str, Any] = {
            "status": STATUS_APPROVED,
            "reviewer_id": reviewer_id,
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
        }
        if validated_answer is not None and validated_answer.strip():
            updates["validated_answer"] = validated_answer.strip()
        if reviewer_notes is not None:
            updates["reviewer_notes"] = reviewer_notes

        return await self.supabase.update_curation_item(item_id, updates)

    async def reject_item(
        self, item_id: str, reviewer_id: str, reviewer_notes: Optional[str] = None
    ) -> Dict[str, Any]:
        """Rejeita um item de curadoria com justificativa institucional opcional."""
        item = await self.get_item(item_id)

        if item.get("status") == STATUS_PUBLISHED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Não é possível rejeitar um item já publicado.",
            )

        updates: Dict[str, Any] = {
            "status": STATUS_REJECTED,
            "reviewer_id": reviewer_id,
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
        }
        if reviewer_notes is not None:
            updates["reviewer_notes"] = reviewer_notes

        return await self.supabase.update_curation_item(item_id, updates)

    async def publish_item(self, item_id: str, reviewer_id: str) -> Dict[str, Any]:
        """Publica a curadoria e garante que a resposta validada esteja no índice consultado pelo chat."""
        item = await self.get_item(item_id)
        current_status = item.get("status")

        if current_status == STATUS_PENDING:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Não é possível publicar item com status pendente. É necessário aprová-lo previamente.",
            )

        if current_status == STATUS_REJECTED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Não é possível publicar item rejeitado.",
            )

        if current_status != STATUS_APPROVED and current_status != STATUS_PUBLISHED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Transição inválida para publicação a partir do status '{current_status}'.",
            )

        validated_answer = item.get("validated_answer")
        if not validated_answer or not str(validated_answer).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Não é possível publicar item sem resposta validada preenchida.",
            )

        if current_status == STATUS_PUBLISHED:
            updated = item
        else:
            updates: Dict[str, Any] = {
                "status": STATUS_PUBLISHED,
                "reviewer_id": reviewer_id,
                "published_at": datetime.now(timezone.utc).isoformat(),
            }
            updated = await self.supabase.update_curation_item(item_id, updates)

        reindex_result = await CurationReindexerService(
            supabase_client=self.supabase
        ).reindex_items(dry_run=False, single_item_id=item_id, limit=1)
        if (
            reindex_result.get("error_count", 0) > 0
            or reindex_result.get("total_found", 0) != 1
            or reindex_result.get("indexed_count", 0) + reindex_result.get("skipped_count", 0) != 1
        ):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "A resposta foi publicada, mas não foi possível confirmar sua sincronização "
                    "com o acervo de busca. Corrija a configuração do índice e tente sincronizar novamente."
                ),
            )
        return updated
