"""Bateria de testes unitários e de integração para a esteira de Curadoria Mínima.

Valida:
1. Criação automática de itens pendentes para respostas não respondidas, escaladas ou com erro.
2. Não criação de pendência para respostas respondidas e fundamentadas com segurança.
3. Restrição RBAC estrita (usuários comuns recebem HTTP 403, apenas administradores têm acesso).
4. Listagem, paginação e filtros de status na fila de curadoria.
5. Edição de resposta validada.
6. Aprovação e rejeição de itens com registro de auditoria (reviewer_id, timestamps).
7. Regras rígidas de publicação (bloqueio de publicação a partir de pending/rejected ou sem resposta validada).
8. Integração do chat com auto-curadoria.
"""

from unittest.mock import AsyncMock, patch
import pytest

from app.core.security import get_current_active_admin, get_current_user
from app.main import app
from app.services.rag_service import GroundedResponse, SourceCitation
from app.services.curation_service import CurationService


@pytest.fixture
def curation_service(mock_supabase_for_tests):
    return CurationService(mock_supabase_for_tests)


# ==============================================================================
# 1. TESTES UNITÁRIOS DO SERVIÇO DE CURADORIA (LÓGICA E REGRAS DE TRANSIÇÃO)
# ==============================================================================

@pytest.mark.anyio
async def test_auto_curation_on_unanswered(curation_service):
    """Pergunta não respondida gera pendência com motivo no_evidence."""
    rag_response = {
        "grounding_status": "unanswered",
        "answer": "Não foram encontradas evidências suficientes nos documentos institucionais.",
        "sources": [],
    }
    item = await curation_service.create_pending_from_rag(
        query="Qual o prazo de reembolso de despesas de viagem?",
        rag_response=rag_response,
        session_id="sess-001",
        user_id="user-123",
    )
    assert item is not None
    assert item["status"] == "pending"
    assert item["escalation_reason"] == "no_evidence"
    assert item["user_question"] == "Qual o prazo de reembolso de despesas de viagem?"
    assert item["validated_answer"] is None


@pytest.mark.anyio
async def test_auto_curation_on_human_review_recommended(curation_service):
    """Pergunta com recomendação de revisão humana gera pendência manual_review."""
    rag_response = {
        "grounding_status": "answered",
        "escalation_status": "human_review_recommended",
        "answer": "Resposta parcial com ambiguidade normativa.",
        "sources": [{"file_name": "norma.pdf", "similarity": 0.65}],
    }
    item = await curation_service.create_pending_from_rag(
        query="Como funciona a licença para capacitação?",
        rag_response=rag_response,
    )
    assert item is not None
    assert item["status"] == "pending"
    assert item["escalation_reason"] == "manual_review"


@pytest.mark.anyio
async def test_auto_curation_on_processing_error(curation_service):
    """Erro no pipeline RAG gera pendência com motivo processing_error."""
    rag_response = {
        "grounding_status": "processing_error",
        "error": "Timeout no Supabase RPC",
        "answer": "Falha operacional.",
    }
    item = await curation_service.create_pending_from_rag(
        query="Qual a tabela salarial dos médicos?",
        rag_response=rag_response,
    )
    assert item is not None
    assert item["status"] == "pending"
    assert item["escalation_reason"] == "processing_error"


@pytest.mark.anyio
async def test_auto_curation_on_conflicting_sources(curation_service):
    """Conflito de fontes identificado gera pendência conflicting_sources."""
    rag_response = {
        "grounding_status": "unanswered",
        "escalation_reason": "conflicting_sources",
        "answer": "Conflito identificado entre portarias.",
    }
    item = await curation_service.create_pending_from_rag(
        query="Qual o teto remuneratório atual?",
        rag_response=rag_response,
    )
    assert item is not None
    assert item["escalation_reason"] == "conflicting_sources"


@pytest.mark.anyio
async def test_no_curation_on_safe_grounded_answer(curation_service):
    """Respostas fundamentadas com segurança NÃO devem criar itens na esteira de curadoria."""
    rag_response = {
        "grounding_status": "answered",
        "answer": "O horário de funcionamento é das 08h às 18h conforme Portaria 12.",
        "sources": [{"file_name": "portaria_12.pdf", "similarity": 0.88}],
        "escalation_status": None,
    }
    item = await curation_service.create_pending_from_rag(
        query="Qual o horário de expediente?",
        rag_response=rag_response,
    )
    assert item is None


# ==============================================================================
# 2. TESTES DE AUTORIZAÇÃO E SEGURANÇA RBAC (USUÁRIO COMUM vs ADMINISTRADOR)
# ==============================================================================

def test_user_cannot_access_curation_list(client, test_user_profile):
    """Colaborador comum (user) recebe HTTP 403 ao tentar listar itens de curadoria."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        resp = client.get("/api/v1/curation")
        assert resp.status_code == 403
        assert "Acesso restrito a administradores" in resp.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_user_cannot_edit_curation_answer(client, test_user_profile):
    """Colaborador comum recebe HTTP 403 ao tentar editar resposta validada."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        resp = client.patch(
            "/api/v1/curation/dummy-id/answer",
            json={"validated_answer": "Tentativa de alteração não autorizada"},
        )
        assert resp.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_user_cannot_approve_or_publish_curation(client, test_user_profile):
    """Colaborador comum recebe HTTP 403 ao tentar aprovar ou publicar item."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        resp_approve = client.post("/api/v1/curation/dummy-id/approve")
        assert resp_approve.status_code == 403

        resp_publish = client.post("/api/v1/curation/dummy-id/publish")
        assert resp_publish.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ==============================================================================
# 3. TESTES DOS ENDPOINTS ADMINISTRATIVOS (FLUXO COMPLETO DE CURADORIA)
# ==============================================================================

def test_admin_curation_lifecycle_success(client, test_admin_profile, mock_supabase_for_tests):
    """Fluxo completo com sucesso:
    1. Item pendente criado.
    2. Administrador lista itens.
    3. Administrador consulta item.
    4. Administrador edita a resposta validada.
    5. Administrador aprova o item.
    6. Administrador publica o item.
    """
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        # Cria item inicial pendente diretamente no mock
        import anyio
        service = CurationService(mock_supabase_for_tests)
        created = anyio.run(
            service.create_pending_from_rag,
            "Onde encontro o formulário de diárias?",
            {"grounding_status": "unanswered", "answer": "Sem evidência"},
        )
        assert created is not None
        item_id = created["id"]

        # 1. Listagem
        resp_list = client.get("/api/v1/curation?status=pending")
        assert resp_list.status_code == 200
        data_list = resp_list.json()
        assert data_list["total"] >= 1
        assert any(it["id"] == item_id for it in data_list["items"])

        # 2. Obter item
        resp_get = client.get(f"/api/v1/curation/{item_id}")
        assert resp_get.status_code == 200
        assert resp_get.json()["user_question"] == "Onde encontro o formulário de diárias?"

        # 3. Edição da resposta validada
        resp_edit = client.patch(
            f"/api/v1/curation/{item_id}/answer",
            json={
                "validated_answer": "O formulário de diárias está disponível na Intranet EMSERH, aba Documentos DEPGI.",
                "reviewer_notes": "Validado com a coordenação de RH.",
            },
        )
        assert resp_edit.status_code == 200
        edit_data = resp_edit.json()
        assert "Intranet EMSERH" in edit_data["validated_answer"]
        assert edit_data["reviewer_id"] == test_admin_profile.id

        # 4. Aprovação
        resp_approve = client.post(
            f"/api/v1/curation/{item_id}/approve",
            json={"reviewer_notes": "Aprovado para publicação imediata."},
        )
        assert resp_approve.status_code == 200
        approve_data = resp_approve.json()
        assert approve_data["status"] == "approved"
        assert approve_data["reviewed_at"] is not None

        # 5. Publicação
        resp_publish = client.post(f"/api/v1/curation/{item_id}/publish")
        assert resp_publish.status_code == 200
        publish_data = resp_publish.json()
        assert publish_data["status"] == "published"
        assert publish_data["published_at"] is not None
        assert publish_data["validated_answer"] is not None
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_publish_blocked_if_status_is_pending(client, test_admin_profile, mock_supabase_for_tests):
    """Tentativa de publicar diretamente um item pendente sem aprovação prévia resulta em HTTP 400."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        import anyio
        service = CurationService(mock_supabase_for_tests)
        created = anyio.run(
            service.create_pending_from_rag,
            "Dúvida pendente teste",
            {"grounding_status": "unanswered"},
        )
        assert created is not None
        item_id = created["id"]

        # Tenta publicar diretamente sem aprovar
        resp = client.post(f"/api/v1/curation/{item_id}/publish")
        assert resp.status_code == 400
        assert "status pendente" in resp.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_publish_blocked_if_validated_answer_is_empty(client, test_admin_profile, mock_supabase_for_tests):
    """Tentativa de publicar um item aprovado mas com resposta validada vazia resulta em HTTP 400."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        import anyio
        service = CurationService(mock_supabase_for_tests)
        created = anyio.run(
            service.create_pending_from_rag,
            "Outra dúvida sem resposta validada",
            {"grounding_status": "unanswered"},
        )
        assert created is not None
        item_id = created["id"]

        # Aprova sem fornecer resposta validada
        resp_approve = client.post(f"/api/v1/curation/{item_id}/approve")
        assert resp_approve.status_code == 200

        # Tenta publicar
        resp_publish = client.post(f"/api/v1/curation/{item_id}/publish")
        assert resp_publish.status_code == 400
        assert "resposta validada preenchida" in resp_publish.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_rejection_lifecycle(client, test_admin_profile, mock_supabase_for_tests):
    """Valida rejeição motivada de uma dúvida e bloqueio de publicação de item rejeitado."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        import anyio
        service = CurationService(mock_supabase_for_tests)
        created = anyio.run(
            service.create_pending_from_rag,
            "Pergunta inadequada fora de escopo institucional",
            {"grounding_status": "unanswered"},
        )
        assert created is not None
        item_id = created["id"]

        # Rejeição
        resp_reject = client.post(
            f"/api/v1/curation/{item_id}/reject",
            json={"reason": "Fora do escopo institucional da DEPGI."},
        )
        assert resp_reject.status_code == 200
        assert resp_reject.json()["status"] == "rejected"

        # Bloqueio ao tentar publicar
        resp_publish = client.post(f"/api/v1/curation/{item_id}/publish")
        assert resp_publish.status_code == 400
        assert "rejeitado" in resp_publish.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_curation_list_filters_and_invalid_status(client, test_admin_profile):
    """Valida validação de parâmetro de filtro na listagem."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        resp = client.get("/api/v1/curation?status=invalid_status_xyz")
        assert resp.status_code == 400
        assert "Status de curadoria inválido" in resp.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_get_nonexistent_curation_item(client, test_admin_profile):
    """Consulta de identificador inexistente retorna HTTP 404."""
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        resp = client.get("/api/v1/curation/00000000-0000-0000-0000-000000000000")
        assert resp.status_code == 404
        assert "não encontrado" in resp.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


# ==============================================================================
# 4. TESTE DE INTEGRAÇÃO: CHAT COM AUTO-CURADORIA
# ==============================================================================

def test_chat_query_unanswered_creates_curation_item(client, test_user_profile, test_admin_profile):
    """Ao perguntar algo não fundamentado via endpoint de chat, cria automaticamente item na curadoria."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile

    fake_unanswered_response = GroundedResponse(
        answer="Não foi possível responder com base nas fontes documentais.",
        grounding_status="unanswered",
        sources=[],
        similarity_scores=[],
        model_name="qwen3-4b",
        latency_ms=120.5,
        escalation_status="human_review_recommended",
    )

    with patch("app.api.v1.chat.RagService.answer_query", new_callable=AsyncMock) as mock_answer:
        mock_answer.return_value = fake_unanswered_response
        try:
            resp = client.post(
                "/api/v1/chat/query",
                json={"query": "Qual a senha do wifi de visitantes?", "session_id": "sess-test"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["grounding_status"] == "unanswered"
            assert data["curation_item_id"] is not None
            curation_id = data["curation_item_id"]

            # Administrador pode agora encontrar esse item na fila
            app.dependency_overrides[get_current_user] = lambda: test_admin_profile
            app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile

            admin_resp = client.get(f"/api/v1/curation/{curation_id}")
            assert admin_resp.status_code == 200
            curation_item = admin_resp.json()
            assert curation_item["status"] == "pending"
            assert curation_item["user_question"] == "Qual a senha do wifi de visitantes?"
        finally:
            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_current_active_admin, None)


def test_chat_query_grounded_does_not_create_curation_item(client, test_user_profile):
    """Ao perguntar algo com resposta fundamentada, o chat responde sem encaminhar para curadoria."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile

    fake_grounded_response = GroundedResponse(
        answer="O expediente é das 08h às 18h.",
        grounding_status="answered",
        sources=[
            SourceCitation(
                file_name="regimento.pdf",
                page_number=3,
                similarity=0.91,
                method="native",
            )
        ],
        similarity_scores=[0.91],
        model_name="qwen3-4b",
        latency_ms=85.0,
    )

    with patch("app.api.v1.chat.RagService.answer_query", new_callable=AsyncMock) as mock_answer:
        mock_answer.return_value = fake_grounded_response
        try:
            resp = client.post(
                "/api/v1/chat/query",
                json={"query": "Qual o horário de expediente?"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["grounding_status"] == "answered"
            assert data["curation_item_id"] is None
        finally:
            app.dependency_overrides.pop(get_current_user, None)


def test_chat_flag_response_success(client, test_user_profile):
    """Usuário comum autenticado pode sinalizar uma resposta como incorreta."""
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        resp = client.post(
            "/api/v1/chat/flag",
            json={
                "user_question": "Qual o horário do ambulatório?",
                "generated_answer": "O ambulatório funciona 24h.",
                "session_id": "sess-flag-001",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["status"] == "pending"
        assert data["escalation_reason"] == "user_reported_incorrect"
        assert "sucesso" in data["message"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
