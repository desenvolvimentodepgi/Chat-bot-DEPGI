"""Testes unitários para utilitários de segurança e validação de tokens JWT."""

from datetime import timedelta
import pytest
from fastapi import HTTPException

from app.core.security import (
    create_jwt_token,
    decode_jwt_token,
    validate_emserh_email,
)


def test_validate_emserh_email():
    """Valida a função de checagem do domínio institucional."""
    assert validate_emserh_email("alicio.souza@emserh.ma.gov.br") is True
    assert validate_emserh_email("MARIA.SILVA@EMSERH.MA.GOV.BR") is True
    assert validate_emserh_email("  servidor@emserh.ma.gov.br  ") is True

    assert validate_emserh_email("usuario@gmail.com") is False
    assert validate_emserh_email("usuario@emserh.com.br") is False
    assert validate_emserh_email("usuario@ma.gov.br") is False
    assert validate_emserh_email("") is False
    assert validate_emserh_email(None) is False


def test_jwt_create_and_decode_valid():
    """Valida ciclo completo de criação e decodificação de JWT."""
    token = create_jwt_token(
        user_id="user-12345",
        email="colaborador@emserh.ma.gov.br",
        role="user",
        expires_delta=timedelta(minutes=30),
    )
    payload = decode_jwt_token(token)
    assert payload["sub"] == "user-12345"
    assert payload["email"] == "colaborador@emserh.ma.gov.br"
    assert payload["role"] == "user"


def test_jwt_expired_raises_401():
    """Valida que token expirado dispara erro HTTP 401."""
    expired_token = create_jwt_token(
        user_id="user-12345",
        email="colaborador@emserh.ma.gov.br",
        expires_delta=timedelta(seconds=-10),  # Já expirado
    )
    with pytest.raises(HTTPException) as exc_info:
        decode_jwt_token(expired_token)
    assert exc_info.value.status_code == 401
    assert "expirado" in exc_info.value.detail.lower()


def test_jwt_invalid_signature_raises_401():
    """Valida que token assinado com chave incorreta é rejeitado com HTTP 401."""
    tampered_token = create_jwt_token(
        user_id="user-12345",
        email="colaborador@emserh.ma.gov.br",
        secret_key="chave-errada-diferente-com-mais-de-32-caracteres",
    )
    with pytest.raises(HTTPException) as exc_info:
        decode_jwt_token(tampered_token, secret_key="chave-correta-padrao-com-32-caracteres!")
    assert exc_info.value.status_code == 401


def test_settings_fails_when_jwt_secret_missing(monkeypatch):
    """Valida que a inicialização de Settings falha obrigatoriamente se SUPABASE_JWT_SECRET estiver ausente."""
    from pydantic import ValidationError
    from app.core.config import Settings

    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    error_str = str(exc_info.value)
    assert "SUPABASE_JWT_SECRET" in error_str


@pytest.mark.parametrize("empty_val", ["", "   ", " \t \n "])
def test_settings_fails_when_jwt_secret_empty(monkeypatch, empty_val):
    """Valida que a inicialização de Settings falha se SUPABASE_JWT_SECRET for vazio ou composto apenas por espaços."""
    from pydantic import ValidationError
    from app.core.config import Settings

    monkeypatch.setenv("SUPABASE_JWT_SECRET", empty_val)
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    error_str = str(exc_info.value)
    assert "SUPABASE_JWT_SECRET" in error_str
    assert "não pode ser vazio" in error_str.lower()


def test_settings_does_not_expose_secret_in_errors(monkeypatch):
    """Valida que a configuração oculta os valores de entrada em mensagens de erro de validação (hide_input_in_errors)."""
    from app.core.config import Settings

    assert Settings.model_config.get("hide_input_in_errors") is True

