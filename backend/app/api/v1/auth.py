"""Endpoints de autenticação, registro e gestão do perfil próprio."""

from fastapi import APIRouter, Depends, status

from app.core.security import get_current_user
from app.db.supabase_client import SupabaseClient, get_supabase_client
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
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Autenticação"])


def get_auth_service(supabase: SupabaseClient = Depends(get_supabase_client)) -> AuthService:
    """Fábrica do serviço de autenticação."""
    return AuthService(supabase)


@router.post("/signup", response_model=SignupResponse, status_code=status.HTTP_201_CREATED)
async def signup(request: SignupRequest, service: AuthService = Depends(get_auth_service)) -> SignupResponse:
    """Cadastra um novo colaborador com validação estrita de e-mail institucional @emserh.ma.gov.br."""
    return await service.signup(request)


@router.post("/login", response_model=TokenResponse)
async def login(request: LoginRequest, service: AuthService = Depends(get_auth_service)) -> TokenResponse:
    """Autentica o colaborador e retorna o token JWT juntamente com o perfil."""
    return await service.login(request)


@router.post("/recover-password", response_model=MessageResponse)
async def recover_password(
    request: RecoverPasswordRequest, service: AuthService = Depends(get_auth_service)
) -> MessageResponse:
    """Dispara link de recuperação de senha com validade temporária de 24 horas."""
    return await service.recover_password(request)


@router.get("/me", response_model=UserProfile)
async def get_my_profile(current_user: UserProfile = Depends(get_current_user)) -> UserProfile:
    """Retorna os dados cadastrais e o perfil de acesso do colaborador autenticado."""
    return current_user


@router.patch("/me", response_model=UserProfile)
async def update_my_profile(
    request: UpdateProfileRequest,
    current_user: UserProfile = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> UserProfile:
    """Atualiza dados cadastrais pessoais (nome, setor ou cargo). Não permite auto-promoção de role."""
    return await service.update_profile(current_user.id, request)
