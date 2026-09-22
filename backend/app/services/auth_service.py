"""Serviço de negócio para operações de autenticação e perfis."""

from typing import Optional
from fastapi import HTTPException, status

from app.core.security import create_jwt_token
from app.db.supabase_client import SupabaseClient
from app.models.schemas import (
    LoginRequest,
    MessageResponse,
    RecoverPasswordRequest,
    SignupRequest,
    SignupResponse,
    TokenResponse,
    UpdateProfileRequest,
    UserProfile,
)


class AuthService:
    """Lógica de negócio de autenticação integrada com Supabase Auth."""

    def __init__(self, supabase: SupabaseClient):
        self.supabase = supabase

    async def signup(self, request: SignupRequest) -> SignupResponse:
        """Executa o cadastro corporativo real e envia confirmação de 1 hora."""
        metadata = {
            "nome": request.nome,
            "setor": request.setor,
            "cargo": request.cargo,
        }
        try:
            res = await self.supabase.sign_up(request.email, request.password, metadata)
            user_id = res.get("id") or (res.get("user") or {}).get("id")
            if not user_id:
                raise ValueError("Identificador único do usuário não retornado pelo serviço de autenticação.")
            return SignupResponse(
                id=str(user_id),
                email=request.email,
                status="pending",
                message="Cadastro recebido com sucesso. Verifique seu e-mail institucional para confirmar a conta em até 1 hora.",
            )
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    async def login(self, request: LoginRequest) -> TokenResponse:
        """Realiza autenticação real e retorna token de acesso acompanhado do perfil."""
        try:
            auth_res = await self.supabase.sign_in(request.email, request.password)
            user_id = (auth_res.get("user") or {}).get("id") or auth_res.get("id")
            if not user_id:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Credenciais incorretas ou conta de e-mail ainda não confirmada.",
                )

            profile_data = await self.supabase.get_profile(str(user_id))
            if not profile_data:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Perfil corporativo não encontrado para este colaborador.",
                )

            profile = UserProfile(**profile_data)
            if profile.status == "deactivated":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Acesso negado: conta corporativa desativada.",
                )

            # Opção B: Emissão de JWT próprio assinado pela aplicação com HS256
            access_token = create_jwt_token(
                user_id=profile.id,
                email=profile.email,
                role=profile.role,
            )

            return TokenResponse(
                access_token=access_token,
                token_type="bearer",
                expires_in=3600,
                user=profile,
            )
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Credenciais incorretas ou conta de e-mail ainda não confirmada.",
            )

    async def recover_password(self, request: RecoverPasswordRequest) -> MessageResponse:
        """Solicita redefinição de senha com link temporário."""
        try:
            await self.supabase.recover_password(request.email)
        except Exception:
            pass  # Não expõe se o e-mail existe ou não (prevenção de enumeração)

        return MessageResponse(
            message="Se o e-mail estiver cadastrado na base da EMSERH, um link de recuperação válido por 1 hora foi enviado."
        )

    async def update_profile(self, user_id: str, request: UpdateProfileRequest) -> UserProfile:
        """Atualiza dados cadastrais pessoais (nome, setor, cargo)."""
        updates = request.model_dump(exclude_unset=True)
        if not updates:
            profile_data = await self.supabase.get_profile(user_id)
            if not profile_data:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Perfil não encontrado.")
            return UserProfile(**profile_data)

        # Garante que role e status não possam ser alterados por este método
        for restricted_field in ["role", "status", "id", "email"]:
            updates.pop(restricted_field, None)

        try:
            updated_data = await self.supabase.update_profile(user_id, updates)
            return UserProfile(**updated_data)
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
