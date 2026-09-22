"""Endpoints da esteira de Curadoria Mínima (registro, revisão, edição, aprovação e publicação)."""

from typing import Optional
from fastapi import APIRouter, Depends, Query, status

from app.core.security import get_current_active_admin
from app.db.supabase_client import SupabaseClient, get_supabase_client
from app.models.schemas import (
    CurationApproveRequest,
    CurationEditAnswerRequest,
    CurationItemResponse,
    CurationListResponse,
    CurationRejectRequest,
    UserProfile,
)
from app.services.curation_service import CurationService

router = APIRouter(prefix="/curation", tags=["Curadoria"])


def get_curation_service(supabase: SupabaseClient = Depends(get_supabase_client)) -> CurationService:
    """Fábrica do serviço de curadoria."""
    return CurationService(supabase)


@router.get("", response_model=CurationListResponse)
async def list_curation_items(
    status_filter: Optional[str] = Query(None, alias="status", description="Filtrar por status: pending, approved, rejected, published"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: CurationService = Depends(get_curation_service),
) -> CurationListResponse:
    """Lista itens da fila de curadoria com suporte a filtro por status e paginação. Restrito a administradores."""
    result = await service.list_items(status_filter=status_filter, limit=limit, offset=offset)
    return CurationListResponse(
        total=result["total"],
        items=result["items"],
        limit=result["limit"],
        offset=result["offset"],
    )


@router.get("/{item_id}", response_model=CurationItemResponse)
async def get_curation_item(
    item_id: str,
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: CurationService = Depends(get_curation_service),
) -> CurationItemResponse:
    """Recupera detalhes completos de um item na fila de curadoria. Restrito a administradores."""
    item = await service.get_item(item_id)
    return CurationItemResponse(**item)


@router.patch("/{item_id}/answer", response_model=CurationItemResponse)
async def edit_curation_answer(
    item_id: str,
    body: CurationEditAnswerRequest,
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: CurationService = Depends(get_curation_service),
) -> CurationItemResponse:
    """Edita a resposta validada de um item em curadoria antes ou durante a aprovação. Restrito a administradores."""
    updated = await service.update_validated_answer(
        item_id=item_id,
        validated_answer=body.validated_answer,
        reviewer_id=admin_user.id,
        reviewer_notes=body.reviewer_notes,
    )
    return CurationItemResponse(**updated)


@router.post("/{item_id}/approve", response_model=CurationItemResponse)
async def approve_curation_item(
    item_id: str,
    body: Optional[CurationApproveRequest] = None,
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: CurationService = Depends(get_curation_service),
) -> CurationItemResponse:
    """Aprova um item de curadoria, permitindo definir/atualizar a resposta validada. Restrito a administradores."""
    validated_answer = body.validated_answer if body else None
    reviewer_notes = body.reviewer_notes if body else None
    updated = await service.approve_item(
        item_id=item_id,
        reviewer_id=admin_user.id,
        validated_answer=validated_answer,
        reviewer_notes=reviewer_notes,
    )
    return CurationItemResponse(**updated)


@router.post("/{item_id}/reject", response_model=CurationItemResponse)
async def reject_curation_item(
    item_id: str,
    body: Optional[CurationRejectRequest] = None,
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: CurationService = Depends(get_curation_service),
) -> CurationItemResponse:
    """Rejeita um item de curadoria com justificativa institucional opcional. Restrito a administradores."""
    reviewer_notes = body.reviewer_notes if body else None
    updated = await service.reject_item(
        item_id=item_id,
        reviewer_id=admin_user.id,
        reviewer_notes=reviewer_notes,
    )
    return CurationItemResponse(**updated)


@router.post("/{item_id}/publish", response_model=CurationItemResponse)
async def publish_curation_item(
    item_id: str,
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: CurationService = Depends(get_curation_service),
) -> CurationItemResponse:
    """Publica um item aprovado. Requer resposta validada preenchida (HTTP 400 se vazia ou se pendente). Restrito a administradores."""
    updated = await service.publish_item(item_id=item_id, reviewer_id=admin_user.id)
    return CurationItemResponse(**updated)
