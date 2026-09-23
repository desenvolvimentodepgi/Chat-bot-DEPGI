"""Testes de timeout externo e controle de tempo limite na rota /api/v1/chat/query."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from app.core.security import create_jwt_token
from app.main import app
from app.services.rag_service import GroundedResponse


@pytest.fixture
def auth_headers():
    token = create_jwt_token(
        user_id="user-timeout-test",
        email="colaborador.timeout@emserh.ma.gov.br",
        role="user",
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def mock_user_profile():
    with patch("app.core.security.SupabaseClient.get_profile", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = {
            "id": "user-timeout-test",
            "email": "colaborador.timeout@emserh.ma.gov.br",
            "nome": "Colaborador Timeout",
            "role": "user",
            "status": "active",
        }
        yield mock_get


def test_chat_query_external_timeout_returns_504(auth_headers, mock_user_profile):
    """Testa se estouro do timeout externo em /api/v1/chat/query retorna HTTP 504 controlado."""
    client = TestClient(app)

    async def slow_rag_query(*args, **kwargs):
        await asyncio.sleep(0.5)
        return GroundedResponse(answer="Resposta lenta", grounding_status="answered")

    with patch("os.getenv", side_effect=lambda k, default=None: "0.1" if k == "CHAT_QUERY_TIMEOUT_SECONDS" else default):
        with patch("app.api.v1.chat.RagService.answer_query", side_effect=slow_rag_query):
            response = client.post(
                "/api/v1/chat/query",
                json={"query": "Pergunta com timeout?"},
                headers=auth_headers,
            )

    assert response.status_code == 504
    data = response.json()
    assert "Tempo limite" in data.get("detail", "")


def test_chat_query_normal_completion_within_timeout(auth_headers, mock_user_profile):
    """Testa se rota /api/v1/chat/query responde normalmente 200 dentro do prazo."""
    client = TestClient(app)

    normal_resp = GroundedResponse(
        answer="Resposta dentro do tempo",
        grounding_status="answered",
        sources=[],
        consulted_sources=[],
        similarity_scores=[],
        model_name="openai/gpt-oss-120b",
        latency_ms=150.0,
    )

    with patch("app.api.v1.chat.RagService.answer_query", new_callable=AsyncMock) as mock_answer:
        mock_answer.return_value = normal_resp
        with patch("app.services.curation_service.CurationService.create_pending_from_rag", new_callable=AsyncMock) as mock_cur:
            mock_cur.return_value = None
            response = client.post(
                "/api/v1/chat/query",
                json={"query": "Pergunta normal?"},
                headers=auth_headers,
            )

    assert response.status_code == 200
    data = response.json()
    assert data["answer"] == "Resposta dentro do tempo"
    assert data["grounding_status"] == "answered"
