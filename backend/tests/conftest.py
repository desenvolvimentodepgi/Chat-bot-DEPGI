"""Fixtures compartilhadas para testes automatizados com pytest."""

import uuid
from unittest.mock import AsyncMock
import pytest
from fastapi.testclient import TestClient

from app.core.security import create_jwt_token
from app.db.supabase_client import SupabaseClient, get_supabase_client
from app.main import app
from app.models.schemas import UserProfile


@pytest.fixture(autouse=True)
def mock_supabase_for_tests():
    """Garante que a suíte de testes unitários execute isolada de rede externa, gerando UUIDs dinâmicos."""
    mock_client = AsyncMock(spec=SupabaseClient)
    mock_client.url = "https://mock.supabase.co"
    mock_client.anon_key = "mock-anon-key"
    mock_client.service_key = "mock-service-key"
    mock_client.is_configured = True

    async def mock_sign_up(email, password, metadata):
        return {
            "id": str(uuid.uuid4()),
            "email": email,
            "user_metadata": metadata,
            "status": "pending",
        }

    async def mock_sign_in(email, password):
        user_id = str(uuid.uuid4())
        return {
            "access_token": "valid-test-access-token",
            "expires_in": 3600,
            "user": {"id": user_id, "email": email},
        }

    async def mock_recover(email):
        return {"message": "ok"}

    async def mock_get_profile(user_id):
        return {
            "id": user_id,
            "email": "servidor.teste@emserh.ma.gov.br",
            "nome": "Servidor Teste",
            "setor": "DEPGI",
            "cargo": "Analista",
            "role": "user",
            "status": "active",
            "created_at": "2026-09-15T12:00:00Z",
            "updated_at": "2026-09-15T12:00:00Z",
        }

    async def mock_update_profile(user_id, updates):
        profile = await mock_get_profile(user_id)
        profile.update(updates)
        return profile

    async def mock_create_admin_invite(email, invited_by, token_hash, expires_at):
        return {
            "id": str(uuid.uuid4()),
            "email": email,
            "invited_by": invited_by,
            "token_hash": token_hash,
            "status": "pending",
            "expires_at": expires_at,
        }

    async def mock_list_profiles(page=1, page_size=20, role=None, status=None):
        return {"total": 1, "items": [await mock_get_profile(str(uuid.uuid4()))]}

    async def mock_insert_audit_log(admin_id, action, target_user_id, details, ip_address):
        return {"id": str(uuid.uuid4()), "action": action, "created_at": "2026-09-16T00:00:00Z"}

    curation_items_db = {}

    async def mock_insert_curation_item(item_data):
        item_id = item_data.get("id") or str(uuid.uuid4())
        record = {
            "id": item_id,
            "session_id": item_data.get("session_id"),
            "user_id": item_data.get("user_id"),
            "user_question": item_data.get("user_question") or item_data.get("user_query", ""),
            "generated_answer": item_data.get("generated_answer"),
            "validated_answer": item_data.get("validated_answer"),
            "status": item_data.get("status", "pending"),
            "escalation_reason": item_data.get("escalation_reason", "no_evidence"),
            "retrieved_sources": item_data.get("retrieved_sources") or item_data.get("rag_context", []),
            "metadata": item_data.get("metadata", {}),
            "reviewer_id": item_data.get("reviewer_id"),
            "reviewer_notes": item_data.get("reviewer_notes"),
            "created_at": item_data.get("created_at", "2026-09-18T12:00:00Z"),
            "reviewed_at": item_data.get("reviewed_at"),
            "published_at": item_data.get("published_at"),
            "updated_at": item_data.get("updated_at", "2026-09-18T12:00:00Z"),
        }
        curation_items_db[item_id] = record
        return record

    async def mock_list_curation_items(status=None, limit=50, offset=0):
        items = list(curation_items_db.values())
        if status:
            items = [it for it in items if it.get("status") == status]
        total = len(items)
        paginated = items[offset : offset + limit]
        return {"total": total, "items": paginated}

    async def mock_get_curation_item(item_id):
        return curation_items_db.get(item_id)

    async def mock_update_curation_item(item_id, updates):
        if item_id not in curation_items_db:
            raise ValueError("Item de curadoria não encontrado")
        item = curation_items_db[item_id]
        item.update(updates)
        item["updated_at"] = "2026-09-18T13:00:00Z"
        return item

    mock_client.sign_up.side_effect = mock_sign_up
    mock_client.sign_in.side_effect = mock_sign_in
    mock_client.recover_password.side_effect = mock_recover
    mock_client.get_profile.side_effect = mock_get_profile
    mock_client.update_profile.side_effect = mock_update_profile
    mock_client.create_admin_invite.side_effect = mock_create_admin_invite
    mock_client.list_profiles.side_effect = mock_list_profiles
    mock_client.insert_audit_log.side_effect = mock_insert_audit_log
    mock_client.count_active_admins.return_value = 2
    mock_client.insert_curation_item.side_effect = mock_insert_curation_item
    mock_client.list_curation_items.side_effect = mock_list_curation_items
    mock_client.get_curation_item.side_effect = mock_get_curation_item
    mock_client.update_curation_item.side_effect = mock_update_curation_item

    app.dependency_overrides[get_supabase_client] = lambda: mock_client
    yield mock_client
    app.dependency_overrides.pop(get_supabase_client, None)


@pytest.fixture
def client():
    """Retorna um TestClient para executar requisições HTTP contra a API."""
    return TestClient(app)


@pytest.fixture
def test_user_profile() -> UserProfile:
    """Perfil de usuário comum ativo para testes de autorização."""
    return UserProfile(
        id=str(uuid.uuid4()),
        email="servidor.teste@emserh.ma.gov.br",
        nome="Servidor Teste",
        setor="DEPGI",
        cargo="Analista",
        role="user",
        status="active",
        created_at="2026-09-15T12:00:00Z",
        updated_at="2026-09-15T12:00:00Z",
    )


@pytest.fixture
def test_admin_profile() -> UserProfile:
    """Perfil de administrador institucional ativo para testes de autorização."""
    return UserProfile(
        id=str(uuid.uuid4()),
        email="alicio.souza@emserh.ma.gov.br",
        nome="Alicio Souza",
        setor="DEPGI",
        cargo="Administrador",
        role="admin",
        status="active",
        created_at="2026-09-15T12:00:00Z",
        updated_at="2026-09-15T12:00:00Z",
    )


@pytest.fixture
def test_deactivated_profile() -> UserProfile:
    """Perfil de colaborador desativado para testes de bloqueio."""
    return UserProfile(
        id=str(uuid.uuid4()),
        email="inativo@emserh.ma.gov.br",
        nome="Colaborador Inativo",
        setor="RH",
        cargo="Assistente",
        role="user",
        status="deactivated",
        created_at="2026-09-15T12:00:00Z",
        updated_at="2026-09-15T12:00:00Z",
    )


@pytest.fixture
def user_jwt_token(test_user_profile) -> str:
    """Token JWT válido para usuário comum."""
    return create_jwt_token(user_id=test_user_profile.id, email=test_user_profile.email, role="user")


@pytest.fixture
def admin_jwt_token(test_admin_profile) -> str:
    """Token JWT válido para administrador."""
    return create_jwt_token(user_id=test_admin_profile.id, email=test_admin_profile.email, role="admin")
