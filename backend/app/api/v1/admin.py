"""Endpoints administrativos (convites, gestão de usuários e auditoria)."""

from typing import List, Optional
from fastapi import APIRouter, Depends, Query, Request, status

from app.core.security import get_current_active_admin
from app.db.supabase_client import SupabaseClient, get_supabase_client
from app.models.schemas import (
    AdminInviteRequest,
    AdminInviteResponse,
    AuditLogEntry,
    ChangeRoleRequest,
    ChangeStatusRequest,
    UserListResponse,
    UserProfile,
)
from app.services.admin_service import AdminService

router = APIRouter(prefix="/admin", tags=["Administração"])


def get_admin_service(supabase: SupabaseClient = Depends(get_supabase_client)) -> AdminService:
    """Fábrica do serviço de administração."""
    return AdminService(supabase)


@router.post("/invites", response_model=AdminInviteResponse, status_code=status.HTTP_201_CREATED)
async def invite_admin(
    request_body: AdminInviteRequest,
    req: Request,
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: AdminService = Depends(get_admin_service),
) -> AdminInviteResponse:
    """Emite convite administrativo temporário com validade máxima de 24 horas. Restrito a administradores."""
    client_ip = req.client.host if req.client else None
    return await service.invite_admin(admin_user, request_body, ip_address=client_ip)


@router.get("/users", response_model=UserListResponse)
async def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    role: Optional[str] = Query(None, pattern="^(user|admin)$"),
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(active|pending|deactivated)$"),
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: AdminService = Depends(get_admin_service),
) -> UserListResponse:
    """Lista colaboradores cadastrados no sistema com paginação e filtros. Restrito a administradores."""
    return await service.list_users(page=page, page_size=page_size, role=role, status=status_filter)


@router.patch("/users/{user_id}/role", response_model=UserProfile)
async def change_user_role(
    user_id: str,
    body: ChangeRoleRequest,
    req: Request,
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: AdminService = Depends(get_admin_service),
) -> UserProfile:
    """Altera o papel de um colaborador. Protegido contra rebaixamento do último administrador ativo."""
    client_ip = req.client.host if req.client else None
    return await service.change_user_role(admin_user, user_id, body.role, ip_address=client_ip)


@router.patch("/users/{user_id}/status", response_model=UserProfile)
async def change_user_status(
    user_id: str,
    body: ChangeStatusRequest,
    req: Request,
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: AdminService = Depends(get_admin_service),
) -> UserProfile:
    """Ativa ou desativa a conta de um colaborador. Protegido contra desativação do último administrador."""
    client_ip = req.client.host if req.client else None
    return await service.change_user_status(admin_user, user_id, body.status, ip_address=client_ip)


@router.get("/audit-logs", response_model=List[AuditLogEntry])
async def list_audit_logs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    admin_user: UserProfile = Depends(get_current_active_admin),
    service: AdminService = Depends(get_admin_service),
) -> List[AuditLogEntry]:
    """Consulta a trilha de auditoria administrativa imutável (append-only). Restrito a administradores."""
    return await service.list_audit_logs(limit=limit, offset=offset)
