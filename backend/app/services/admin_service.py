"""Serviço de negócio para operações administrativas, convites e trilha de auditoria."""

from datetime import datetime, timedelta, timezone
import secrets
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status

from app.db.supabase_client import SupabaseClient
from app.models.schemas import (
    AdminInviteRequest,
    AdminInviteResponse,
    AuditLogEntry,
    UserListResponse,
    UserProfile,
)


class AdminService:
    """Lógica de negócio para gestão de administradores e auditoria."""

    def __init__(self, supabase: SupabaseClient):
        self.supabase = supabase

    async def invite_admin(
        self, admin_user: UserProfile, request: AdminInviteRequest, ip_address: Optional[str] = None
    ) -> AdminInviteResponse:
        """Cria um convite de administrador com token criptográfico e validade de 24 horas."""
        token = secrets.token_urlsafe(32)
        token_hash = secrets.token_hex(16)
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()

        try:
            invite_data = await self.supabase.create_admin_invite(
                email=request.email,
                invited_by=admin_user.id,
                token_hash=token_hash,
                expires_at=expires_at,
            )

            # Grava registro na trilha de auditoria imutável
            await self.supabase.insert_audit_log(
                admin_id=admin_user.id,
                action="invite_admin",
                target_user_id=None,
                details={"email": request.email, "expires_at": expires_at, "invite_id": invite_data.get("id")},
                ip_address=ip_address,
            )

            return AdminInviteResponse(
                id=invite_data.get("id", "11111111-1111-1111-1111-111111111111"),
                email=request.email,
                expires_at=expires_at,
                message="Convite emitido com sucesso e válido por 24 horas.",
            )
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    async def list_users(
        self, page: int = 1, page_size: int = 20, role: Optional[str] = None, status: Optional[str] = None
    ) -> UserListResponse:
        """Retorna lista de colaboradores com paginação."""
        res = await self.supabase.list_profiles(page=page, page_size=page_size, role=role, status=status)
        profiles = [UserProfile(**item) for item in res.get("items", [])]
        return UserListResponse(total=res.get("total", len(profiles)), items=profiles)

    async def change_user_role(
        self, admin_user: UserProfile, target_user_id: str, new_role: str, ip_address: Optional[str] = None
    ) -> UserProfile:
        """Promove ou rebaixa o papel de um colaborador com salvaguarda do último admin."""
        target_profile_data = await self.supabase.get_profile(target_user_id)
        if not target_profile_data:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuário alvo não encontrado.")

        target_profile = UserProfile(**target_profile_data)

        # Regra de proteção: se estiver rebaixando um admin, garante que exista outro admin ativo
        if target_profile.role == "admin" and new_role != "admin":
            active_admins = await self.supabase.count_active_admins(exclude_id=target_user_id)
            if active_admins < 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Operação negada: não é permitido rebaixar o único administrador ativo da EMSERH.",
                )

        updated_data = await self.supabase.update_profile(target_user_id, {"role": new_role})

        # Auditoria da alteração de privilégio
        await self.supabase.insert_audit_log(
            admin_id=admin_user.id,
            action="change_role",
            target_user_id=target_user_id,
            details={"previous_role": target_profile.role, "new_role": new_role},
            ip_address=ip_address,
        )

        return UserProfile(**updated_data)

    async def change_user_status(
        self, admin_user: UserProfile, target_user_id: str, new_status: str, ip_address: Optional[str] = None
    ) -> UserProfile:
        """Ativa ou desativa a conta de um colaborador com proteção contra desativação do último admin."""
        target_profile_data = await self.supabase.get_profile(target_user_id)
        if not target_profile_data:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuário alvo não encontrado.")

        target_profile = UserProfile(**target_profile_data)

        # Regra de proteção: se estiver desativando um admin, garante que exista outro admin ativo
        if target_profile.role == "admin" and new_status == "deactivated":
            active_admins = await self.supabase.count_active_admins(exclude_id=target_user_id)
            if active_admins < 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Operação negada: não é permitido desativar o único administrador ativo da EMSERH.",
                )

        updated_data = await self.supabase.update_profile(target_user_id, {"status": new_status})

        # Auditoria da alteração de status
        await self.supabase.insert_audit_log(
            admin_id=admin_user.id,
            action="change_status",
            target_user_id=target_user_id,
            details={"previous_status": target_profile.status, "new_status": new_status},
            ip_address=ip_address,
        )

        return UserProfile(**updated_data)

    async def list_audit_logs(self, limit: int = 50, offset: int = 0) -> List[AuditLogEntry]:
        """Recupera os registros de auditoria administrativa."""
        records = await self.supabase.list_audit_logs(limit=limit, offset=offset)
        return [AuditLogEntry(**r) for r in records]
