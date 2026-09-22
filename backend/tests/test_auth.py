"""Testes automatizados para fluxos de autenticação, validação de domínio e perfil próprio."""

import pytest
from app.core.security import get_current_user
from app.main import app
from app.models.schemas import UserProfile


def test_signup_with_valid_emserh_domain(client):
    """Garante que e-mails corporativos @emserh.ma.gov.br são aceitos no cadastro com validade de 1 hora."""
    payload = {
        "email": "novo.colaborador@emserh.ma.gov.br",
        "password": "SenhaForte123!",
        "nome": "Novo Colaborador",
        "setor": "DEPGI",
        "cargo": "Especialista em Gestão",
    }
    response = client.post("/api/v1/auth/signup", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "novo.colaborador@emserh.ma.gov.br"
    assert data["status"] == "pending"
    assert "1 hora" in data["message"]


@pytest.mark.parametrize(
    "invalid_email",
    [
        "usuario@gmail.com",
        "usuario@hotmail.com",
        "usuario@yahoo.com.br",
        "usuario@emserh.com.br",
        "usuario@ma.gov.br",
        "usuario@outro-orgao.gov.br",
    ],
)
def test_signup_with_invalid_domain_rejected(client, invalid_email):
    """Garante que qualquer e-mail que não pertença a @emserh.ma.gov.br é rejeitado no cadastro."""
    payload = {
        "email": invalid_email,
        "password": "SenhaForte123!",
        "nome": "Usuário Inválido",
        "setor": "RH",
        "cargo": "Assistente",
    }
    response = client.post("/api/v1/auth/signup", json=payload)
    assert response.status_code == 422 or response.status_code == 400


def test_login_flow(client, test_user_profile):
    """Valida o fluxo de login gerando token de acesso e retornando o perfil do colaborador."""
    payload = {
        "email": "servidor.teste@emserh.ma.gov.br",
        "password": "SenhaForte123!",
    }
    response = client.post("/api/v1/auth/login", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "servidor.teste@emserh.ma.gov.br"


def test_recover_password_valid_domain(client):
    """Valida a solicitação de redefinição de senha com link de 1 hora."""
    payload = {"email": "colaborador@emserh.ma.gov.br"}
    response = client.post("/api/v1/auth/recover-password", json=payload)
    assert response.status_code == 200
    assert "1 hora" in response.json()["message"]


def test_recover_password_invalid_domain(client):
    """Valida que solicitações de recuperação para domínios externos são bloqueadas."""
    payload = {"email": "externo@gmail.com"}
    response = client.post("/api/v1/auth/recover-password", json=payload)
    assert response.status_code == 422 or response.status_code == 400


def test_get_me_unauthenticated_returns_401(client):
    """Garante que requisições não autenticadas ao /me retornam HTTP 401."""
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401 or response.status_code == 403


def test_get_me_authenticated(client, test_user_profile):
    """Garante que colaborador autenticado consulta seu próprio perfil com sucesso."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        response = client.get("/api/v1/auth/me")
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == test_user_profile.email
        assert data["nome"] == test_user_profile.nome
        assert data["role"] == "user"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_update_me_cannot_escalate_role(client, test_user_profile):
    """Garante que atualização de perfil não permite que o usuário comum altere seu próprio papel para admin."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        payload = {
            "nome": "Nome Atualizado",
            "setor": "Novo Setor",
            "role": "admin",  # Tentativa de auto-promoção
        }
        response = client.patch("/api/v1/auth/me", json=payload)
        assert response.status_code == 200
        data = response.json()
        # O papel deve continuar sendo 'user'
        assert data["role"] == "user"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_regression_login_then_get_me(client):
    """Teste de regressão: valida que o token retornado pelo login é 100% aceito pelo /auth/me (Opção B)."""
    payload = {
        "email": "servidor.teste@emserh.ma.gov.br",
        "password": "SenhaForte123!",
    }
    # 1. Executa login
    login_response = client.post("/api/v1/auth/login", json=payload)
    assert login_response.status_code == 200
    token_data = login_response.json()
    assert "access_token" in token_data
    access_token = token_data["access_token"]

    # 2. Envia exatamente esse token no header Authorization para /auth/me
    headers = {"Authorization": f"Bearer {access_token}"}
    me_response = client.get("/api/v1/auth/me", headers=headers)
    assert me_response.status_code == 200
    me_data = me_response.json()
    assert me_data["email"] == "servidor.teste@emserh.ma.gov.br"
    assert me_data["role"] == "user"
    assert me_data["status"] == "active"

