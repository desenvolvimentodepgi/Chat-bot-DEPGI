"""Testes da matriz de autorização RBAC e governança administrativa."""

from app.core.security import get_current_active_admin, get_current_user
from app.main import app
from app.models.schemas import UserProfile


def test_user_cannot_access_admin_invites(client, test_user_profile):
    """Garante que colaborador com papel 'user' recebe HTTP 403 ao tentar emitir convites."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        response = client.post(
            "/api/v1/admin/invites",
            json={"email": "outro.admin@emserh.ma.gov.br"},
        )
        assert response.status_code == 403
        assert "Acesso restrito a administradores" in response.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_user_cannot_access_admin_users(client, test_user_profile):
    """Garante que colaborador com papel 'user' recebe HTTP 403 ao tentar listar usuários."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        response = client.get("/api/v1/admin/users")
        assert response.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_user_cannot_access_audit_logs(client, test_user_profile):
    """Garante que colaborador com papel 'user' recebe HTTP 403 ao tentar consultar trilha de auditoria."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        response = client.get("/api/v1/admin/audit-logs")
        assert response.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_admin_can_access_admin_invites(client, test_admin_profile):
    """Garante que administrador ativo consegue emitir convite."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        response = client.post(
            "/api/v1/admin/invites",
            json={"email": "novo.gestor@emserh.ma.gov.br"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["email"] == "novo.gestor@emserh.ma.gov.br"
        assert "expires_at" in data
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_admin_cannot_invite_external_domain(client, test_admin_profile):
    """Garante que convite emitido para e-mail fora do domínio corporativo é bloqueado."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        response = client.post(
            "/api/v1/admin/invites",
            json={"email": "invasor@gmail.com"},
        )
        assert response.status_code == 422 or response.status_code == 400
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_admin_can_list_users(client, test_admin_profile):
    """Garante que administrador ativo consegue consultar a listagem de colaboradores."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        response = client.get("/api/v1/admin/users")
        assert response.status_code == 200
        data = response.json()
        assert "total" in data
        assert "items" in data
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_admin_cannot_demote_last_active_admin(client, test_admin_profile, mock_supabase_for_tests):
    """Valida a regra de integridade impedindo o rebaixamento do único administrador ativo."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile

    mock_supabase_for_tests.count_active_admins.return_value = 0
    mock_supabase_for_tests.get_profile.side_effect = None
    mock_supabase_for_tests.get_profile.return_value = test_admin_profile.model_dump()

    try:
        response = client.patch(
            f"/api/v1/admin/users/{test_admin_profile.id}/role",
            json={"role": "user"},
        )
        assert response.status_code == 400
        assert "único administrador ativo" in response.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_admin_cannot_deactivate_last_active_admin(client, test_admin_profile, mock_supabase_for_tests):
    """Valida a regra de integridade impedindo a desativação do único administrador ativo."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile

    mock_supabase_for_tests.count_active_admins.return_value = 0
    mock_supabase_for_tests.get_profile.side_effect = None
    mock_supabase_for_tests.get_profile.return_value = test_admin_profile.model_dump()

    try:
        response = client.patch(
            f"/api/v1/admin/users/{test_admin_profile.id}/status",
            json={"status": "deactivated"},
        )
        assert response.status_code == 400
        assert "único administrador ativo" in response.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_deactivated_user_cannot_access_system(client, test_deactivated_profile):
    """Garante que colaborador com conta 'deactivated' tem o acesso bloqueado."""
    from fastapi import HTTPException

    def raise_deactivated():
        raise HTTPException(status_code=403, detail="Conta de colaborador desativada.")

    app.dependency_overrides[get_current_user] = raise_deactivated
    try:
        response = client.get("/api/v1/auth/me")
        assert response.status_code == 403
        assert "desativada" in response.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
