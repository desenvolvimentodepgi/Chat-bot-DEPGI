"""Script de Demonstração do Ciclo Completo da Esteira de Curadoria Mínima.

Demonstra:
1. Pergunta de colaborador sem evidência suficiente submetida ao assistente RAG.
2. Geração da resposta institucional padronizada e auto-criação de registro pending na fila de curadoria.
3. Curador/Admin lista a fila e localiza o item pendente.
4. Curador/Admin edita e cadastra a resposta validada institucional.
5. Tentativa de publicação antes de aprovação bloqueada com HTTP 400.
6. Curador/Admin aprova o item.
7. Curador/Admin publica o item homologado.
8. Verificação final de integridade de dados e auditoria (status=published, validated_answer, reviewer_id, timestamps).
"""

import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

# Configura path raiz do backend
backend_path = Path(__file__).resolve().parent.parent / "backend"
if str(backend_path) not in sys.path:
    sys.path.insert(0, str(backend_path))

from fastapi.testclient import TestClient
from app.core.security import create_jwt_token, get_current_active_admin, get_current_user
from app.db.supabase_client import get_supabase_client
from app.main import app
from app.models.schemas import UserProfile
from app.services.rag_service import GroundedResponse


class MockSupabaseCuration:
    """Mock em memória isolado para simulação da persistência Supabase."""

    def __init__(self):
        self.db = {}

    async def insert_curation_item(self, data):
        item_id = data.get("id") or "cur-demo-uuid-2026"
        record = dict(data)
        record["id"] = item_id
        record["created_at"] = "2026-09-18T17:30:00Z"
        record["reviewed_at"] = None
        record["published_at"] = None
        self.db[item_id] = record
        return record

    async def list_curation_items(self, status=None, limit=50, offset=0):
        items = list(self.db.values())
        if status:
            items = [it for it in items if it.get("status") == status]
        return {"total": len(items), "items": items[offset : offset + limit]}

    async def get_curation_item(self, item_id):
        return self.db.get(item_id)

    async def update_curation_item(self, item_id, updates):
        if item_id not in self.db:
            raise ValueError("Item não encontrado")
        self.db[item_id].update(updates)
        return self.db[item_id]

    async def get_profile(self, user_id):
        return {
            "id": user_id,
            "email": "alicio.souza@emserh.ma.gov.br",
            "nome": "Alicio Souza",
            "setor": "DEPGI",
            "cargo": "Administrador",
            "role": "admin",
            "status": "active",
            "created_at": "2026-09-15T12:00:00Z",
            "updated_at": "2026-09-15T12:00:00Z",
        }


def run_demo():
    print("=" * 80)
    print("DEMONSTRAÇÃO DO CICLO DE CURADORIA MÍNIMA - CHAT-BOT-DEPGI")
    print("=" * 80)

    mock_db = MockSupabaseCuration()
    app.dependency_overrides[get_supabase_client] = lambda: mock_db

    admin_profile = UserProfile(
        id="admin-uuid-001",
        email="alicio.souza@emserh.ma.gov.br",
        nome="Alicio Souza",
        setor="DEPGI",
        cargo="Administrador",
        role="admin",
        status="active",
        created_at="2026-09-15T12:00:00Z",
        updated_at="2026-09-15T12:00:00Z",
    )

    user_profile = UserProfile(
        id="colab-uuid-777",
        email="colaborador@emserh.ma.gov.br",
        nome="Colaborador Solicitante",
        setor="Operações",
        cargo="Assistente",
        role="user",
        status="active",
        created_at="2026-09-15T12:00:00Z",
        updated_at="2026-09-15T12:00:00Z",
    )

    client = TestClient(app)

    # --------------------------------------------------------------------------
    # ETAPA 1: Pergunta de colaborador sem evidência suficiente no RAG
    # --------------------------------------------------------------------------
    print("\n[ETAPA 1] Colaborador submete pergunta sem evidência no RAG...")
    question = "Qual o procedimento para solicitação de crachá de visitante na sede da EMSERH?"
    print(f"-> Pergunta: '{question}'")

    fake_unanswered = GroundedResponse(
        answer="Não foram encontradas evidências suficientes nos documentos institucionais para responder a esta dúvida com segurança.",
        grounding_status="unanswered",
        sources=[],
        similarity_scores=[],
        model_name="qwen3-4b",
        latency_ms=115.4,
        escalation_status="human_review_recommended",
    )

    app.dependency_overrides[get_current_user] = lambda: user_profile
    with patch("app.api.v1.chat.RagService.answer_query", new_callable=AsyncMock) as mock_rag:
        mock_rag.return_value = fake_unanswered
        resp_chat = client.post(
            "/api/v1/chat/query",
            json={"query": question, "session_id": "sess-colab-2026"},
        )

    assert resp_chat.status_code == 200
    chat_result = resp_chat.json()
    item_id = chat_result["curation_item_id"]

    print(f"<- Status da resposta: {chat_result['grounding_status']}")
    print(f"<- Resposta institucional gerada: {chat_result['answer']}")
    print(f"<- Item registrado automaticamente na fila de curadoria! ID: {item_id}")

    # --------------------------------------------------------------------------
    # ETAPA 2: Curador/Admin lista a fila de curadoria
    # --------------------------------------------------------------------------
    print("\n[ETAPA 2] Curador/Administrador lista fila de curadoria...")
    app.dependency_overrides[get_current_user] = lambda: admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: admin_profile

    resp_list = client.get("/api/v1/curation?status=pending")
    assert resp_list.status_code == 200
    curation_list = resp_list.json()
    print(f"<- Total de itens pendentes: {curation_list['total']}")
    found_item = next(it for it in curation_list["items"] if it["id"] == item_id)
    print(f"<- Item localizado: ID={found_item['id']} | Status={found_item['status']} | Motivo={found_item['escalation_reason']}")

    # --------------------------------------------------------------------------
    # ETAPA 3: Curador/Admin insere a resposta validada
    # --------------------------------------------------------------------------
    print("\n[ETAPA 3] Curador edita a resposta validada oficial...")
    validated_text = (
        "Para emissão de crachá de visitante na sede da EMSERH, dirija-se à recepção central "
        "com documento oficial com foto e informe o setor de destino e o colaborador responsável."
    )
    resp_edit = client.patch(
        f"/api/v1/curation/{item_id}/answer",
        json={
            "validated_answer": validated_text,
            "reviewer_notes": "Validado com o setor de Patrimônio e Segurança Patrimonial.",
        },
    )
    assert resp_edit.status_code == 200
    edited_item = resp_edit.json()
    print(f"<- Resposta validada inserida: '{edited_item['validated_answer'][:70]}...'")
    print(f"<- Revisor registrado: {edited_item['reviewer_id']}")

    # --------------------------------------------------------------------------
    # ETAPA 4: Tentativa de publicação direta (deve ser bloqueada)
    # --------------------------------------------------------------------------
    print("\n[ETAPA 4] Tentativa de publicar antes de aprovar (teste de barreira de integridade)...")
    resp_pub_blocked = client.post(f"/api/v1/curation/{item_id}/publish")
    print(f"<- Resposta: HTTP {resp_pub_blocked.status_code} - {resp_pub_blocked.json()['detail']}")
    assert resp_pub_blocked.status_code == 400

    # --------------------------------------------------------------------------
    # ETAPA 5: Curador/Admin aprova o item
    # --------------------------------------------------------------------------
    print("\n[ETAPA 5] Curador aprova o item na fila...")
    resp_approve = client.post(
        f"/api/v1/curation/{item_id}/approve",
        json={"reviewer_notes": "Conteúdo homologado formalmente para publicação."},
    )
    assert resp_approve.status_code == 200
    approved_item = resp_approve.json()
    print(f"<- Novo status: {approved_item['status']}")
    print(f"<- Data de homologação: {approved_item['reviewed_at']}")

    # --------------------------------------------------------------------------
    # ETAPA 6: Curador/Admin publica o item homologado
    # --------------------------------------------------------------------------
    print("\n[ETAPA 6] Curador publica o item homologado...")
    resp_publish = client.post(f"/api/v1/curation/{item_id}/publish")
    assert resp_publish.status_code == 200
    published_item = resp_publish.json()
    print(f"<- Novo status: {published_item['status']}")
    print(f"<- Data de publicação: {published_item['published_at']}")

    # --------------------------------------------------------------------------
    # ETAPA 7: Verificação final de conformidade e auditoria
    # --------------------------------------------------------------------------
    print("\n" + "=" * 80)
    print("RESUMO DO REGISTRO DE CURADORIA FINALIZADO:")
    print("=" * 80)
    print(f"ID do Registro     : {published_item['id']}")
    print(f"Pergunta Original  : {published_item['user_question']}")
    print(f"Status Final       : {published_item['status']}")
    print(f"Motivo Escalado    : {published_item['escalation_reason']}")
    print(f"Resposta Validada  : {published_item['validated_answer']}")
    print(f"Revisor (Admin ID) : {published_item['reviewer_id']}")
    print(f"Data de Revisão    : {published_item['reviewed_at']}")
    print(f"Data de Publicação : {published_item['published_at']}")
    print("=" * 80)
    print("CICLO DE CURADORIA VALIDADO COM 100% DE SUCESSO!")
    print("=" * 80)


if __name__ == "__main__":
    run_demo()
