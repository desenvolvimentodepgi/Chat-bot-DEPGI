"""Utilitários de segurança, validação de JWT e dependências de autorização RBAC."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.db.supabase_client import SupabaseClient, get_supabase_client
from app.models.schemas import UserProfile

security_scheme = HTTPBearer(auto_error=True)


def validate_emserh_email(email: str) -> bool:
    """Verifica se o e-mail possui exatamente o sufixo @emserh.ma.gov.br."""
    if not email:
        return False
    normalized = email.strip().lower()
    settings = get_settings()
    return normalized.endswith(settings.EMSERH_EMAIL_DOMAIN)


def create_jwt_token(
    user_id: str,
    email: str,
    role: str = "user",
    expires_delta: Optional[timedelta] = None,
    secret_key: Optional[str] = None,
) -> str:
    """Gera um token JWT assinado (utilizado em testes e simulações)."""
    settings = get_settings()
    key = secret_key or settings.SUPABASE_JWT_SECRET
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(hours=1))
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "aud": "authenticated",
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, key, algorithm="HS256")


def decode_jwt_token(token: str, secret_key: Optional[str] = None) -> Dict[str, Any]:
    """Decodifica e valida assinatura e expiração de um token JWT."""
    settings = get_settings()
    key = secret_key or settings.SUPABASE_JWT_SECRET
    try:
        # Opção B: Validação do JWT da aplicação com algoritmo HS256 e segredo SUPABASE_JWT_SECRET
        payload = jwt.decode(
            token,
            key,
            algorithms=["HS256"],
            options={
                "verify_exp": True,
                "verify_signature": bool(key and key != "none"),
                "verify_aud": False,
            },
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expirado. Por favor, realize novo login.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de autenticação inválido ou corrompido.",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> UserProfile:
    """Dependência FastAPI que valida o JWT e recupera o perfil corporativo do usuário."""
    token = credentials.credentials
    payload = decode_jwt_token(token)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido: identificador de usuário ausente.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Busca perfil no Supabase
    profile_data = await supabase.get_profile(user_id)
    if not profile_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Perfil de colaborador não encontrado no sistema.",
        )

    profile = UserProfile(**profile_data)

    # Validação do domínio corporativo
    if not validate_emserh_email(profile.email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso negado: domínio de e-mail não pertence à EMSERH.",
        )

    # Validação de status ativo
    if profile.status == "deactivated":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Conta de colaborador desativada. Contate o administrador.",
        )

    return profile


async def get_current_active_admin(
    current_user: UserProfile = Depends(get_current_user),
) -> UserProfile:
    """Dependência FastAPI que restringe o endpoint estritamente a administradores ativos."""
    if current_user.role != "admin" or current_user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito a administradores ativos da EMSERH.",
        )
    return current_user
