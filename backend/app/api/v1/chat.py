"""Endpoints de interação de chat com o assistente RAG institucional da EMSERH."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import get_current_user
from app.db.supabase_client import SupabaseClient, get_supabase_client
from app.models.schemas import (
    ChatFlagRequest,
    ChatFlagResponse,
    ChatQueryRequest,
    ChatQueryResponse,
    UserProfile,
)
from app.services.curation_service import CurationService
from app.services.rag_service import RagService

router = APIRouter(prefix="/chat", tags=["Chat"])


def get_curation_service(supabase: SupabaseClient = Depends(get_supabase_client)) -> CurationService:
    return CurationService(supabase)


def get_rag_service() -> RagService:
    return RagService()


@router.post("/query", response_model=ChatQueryResponse)
async def query_assistant(
    body: ChatQueryRequest,
    current_user: UserProfile = Depends(get_current_user),
    rag_service: RagService = Depends(get_rag_service),
    curation_service: CurationService = Depends(get_curation_service),
) -> ChatQueryResponse:
    """Submete uma pergunta institucional ao assistente RAG.
    
    Se a resposta for não fundamentada (unanswered, erro, escalada), cria automaticamente
    um registro de pendência na esteira de curadoria.
    """
    rag_resp = await rag_service.answer_query(query=body.query)

    # Avaliação e auto-curadoria
    curation_item = await curation_service.create_pending_from_rag(
        query=body.query,
        rag_response=rag_resp,
        session_id=body.session_id,
        user_id=current_user.id,
    )

    sources_data = []
    if rag_resp.sources:
        for s in rag_resp.sources:
            if hasattr(s, "model_dump"):
                sources_data.append(s.model_dump())
            elif hasattr(s, "dict"):
                sources_data.append(s.dict())
            elif isinstance(s, dict):
                sources_data.append(s)

    return ChatQueryResponse(
        query=body.query,
        answer=rag_resp.answer,
        grounding_status=rag_resp.grounding_status,
        sources=sources_data,
        similarity_scores=rag_resp.similarity_scores,
        model_name=rag_resp.model_name,
        latency_ms=rag_resp.latency_ms,
        escalation_status=rag_resp.escalation_status,
        curation_item_id=curation_item.get("id") if curation_item else None,
    )


@router.post("/flag", response_model=ChatFlagResponse, status_code=status.HTTP_201_CREATED)
async def flag_incorrect_response(
    body: ChatFlagRequest,
    current_user: UserProfile = Depends(get_current_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> ChatFlagResponse:
    """Registra uma sinalização voluntária de resposta incorreta pelo colaborador.
    
    Em estrita observância à Migration 006 e RLS, o item é inserido com motivo
    'user_reported_incorrect', status 'pending', user_id do colaborador autenticado
    e sem possibilidade de injeção indevida de metadados, fontes ou respostas validadas.
    """
    item_data = {
        "session_id": body.session_id,
        "user_id": current_user.id,
        "user_question": body.user_question.strip(),
        "generated_answer": body.generated_answer.strip() if body.generated_answer else None,
        "status": "pending",
        "escalation_reason": "user_reported_incorrect",
        "retrieved_sources": [],
        "metadata": {},
        "validated_answer": None,
        "reviewer_id": None,
        "reviewer_notes": None,
    }
    try:
        created = await supabase.insert_curation_item(item_data)
        item_id = created.get("id") if isinstance(created, dict) else None
        return ChatFlagResponse(
            id=item_id,
            status="pending",
            escalation_reason="user_reported_incorrect",
            message="Resposta sinalizada com sucesso para a equipe de curadoria institucional.",
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Falha ao registrar sinalização de curadoria: {str(e)}",
        )
