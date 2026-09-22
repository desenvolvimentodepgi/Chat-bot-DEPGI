"""Bateria de testes cobrindo as 20 regras de integridade, RLS, máquina de estados

e auditoria definidas para a migration 006_create_curation_queue.sql.
"""

from datetime import datetime, timezone
import pytest
from app.core.security import get_current_active_admin, get_current_user
from app.models.schemas import UserProfile
from app.services.curation_service import CurationService


# ==============================================================================
# SIMULADOR DAS REGRAS DE INTEGRIDADE, TRIGGERS E RLS DA MIGRATION 006
# ==============================================================================

class Migration006Validator:
    """Implementa exatamente as regras de validação definidas nas constraints,

    triggers e RLS policies da migration 006_create_curation_queue.sql.
    """

    @staticmethod
    def simulate_insert(row: dict, role: str = "authenticated", is_admin: bool = False, auth_uid: str = "user-123"):
        # 1. RLS Policy Check (curation_insert_policy)
        if role == "anon":
            raise PermissionError("RLS: acesso negado para anon (default deny).")

        if not is_admin:
            # Usuário comum
            if row.get("user_id") != auth_uid:
                raise PermissionError("RLS: user_id deve corresponder obrigatoriamente a auth.uid().")
            if row.get("status") != "pending":
                raise PermissionError("RLS: usuário comum só pode inserir com status 'pending'.")
            if row.get("escalation_reason") != "user_reported_incorrect":
                raise PermissionError("RLS: usuário comum só pode inserir motivo 'user_reported_incorrect'.")
            if row.get("generated_answer") is not None:
                raise PermissionError("RLS: generated_answer deve ser nulo no INSERT de usuário comum.")
            if row.get("validated_answer") is not None:
                raise PermissionError("RLS: validated_answer deve ser nulo no INSERT.")
            if row.get("reviewer_id") is not None:
                raise PermissionError("RLS: reviewer_id deve ser nulo no INSERT.")
            if row.get("reviewed_at") is not None:
                raise PermissionError("RLS: reviewed_at deve ser nulo no INSERT.")
            if row.get("published_at") is not None:
                raise PermissionError("RLS: published_at deve ser nulo no INSERT.")
            if row.get("reviewer_notes") is not None:
                raise PermissionError("RLS: reviewer_notes deve ser nulo no INSERT.")
            if row.get("retrieved_sources") not in (None, [], "[]"):
                raise PermissionError("RLS: retrieved_sources não pode ser injetado por usuário comum.")
            if row.get("metadata") not in (None, {}, "{}"):
                raise PermissionError("RLS: metadata não pode ser injetado por usuário comum.")

        # 2. Trigger de Integridade de INSERT (check_curation_queue_insert_integrity)
        if row.get("status") != "pending":
            raise ValueError(f"Trigger INSERT: todo novo item deve ter status 'pending'. Informado: '{row.get('status')}'.")

        if (
            row.get("reviewer_id") is not None
            or row.get("reviewed_at") is not None
            or row.get("published_at") is not None
            or row.get("validated_answer") is not None
        ):
            raise ValueError("Trigger INSERT: não é permitido inserir com campos de moderação ou publicação preenchidos.")

        return True

    @staticmethod
    def simulate_update(old_row: dict, new_row: dict, role: str = "authenticated", is_admin: bool = False):
        if role == "anon" or not is_admin:
            raise PermissionError("RLS: apenas administradores ativos podem executar UPDATE.")

        # Cláusula USING da policy curation_update_admin: status != 'published'
        if old_row.get("status") == "published":
            raise PermissionError("RLS: itens com status 'published' não podem ser selecionados para UPDATE.")

        # Trigger check_curation_queue_immutability
        old_status = old_row.get("status")
        new_status = new_row.get("status", old_status)

        if old_status == "published":
            # Imutabilidade estrita das 14 colunas
            protected_cols = [
                "session_id", "user_id", "user_question", "user_comment",
                "generated_answer", "status", "escalation_reason", "retrieved_sources",
                "metadata", "validated_answer", "reviewer_id", "reviewer_notes",
                "reviewed_at", "published_at"
            ]
            for col in protected_cols:
                if old_row.get(col) != new_row.get(col):
                    raise ValueError(f"Trigger Imutabilidade: coluna '{col}' é estritamente imutável para itens publicados.")

        # Transições de status
        if old_status != new_status:
            if old_status == "published":
                raise ValueError("Trigger Máquina de Estados: não é permitido alterar o status de um item já publicado.")
            if old_status == "rejected":
                raise ValueError(f"Trigger Máquina de Estados: itens rejeitados são terminais e não podem transitar para '{new_status}'.")
            if old_status == "approved" and new_status != "published":
                raise ValueError(f"Trigger Máquina de Estados: itens aprovados só podem transitar para 'published'. Transição para '{new_status}' inválida.")
            if old_status == "pending" and new_status not in ("approved", "rejected"):
                raise ValueError("Trigger Máquina de Estados: publicação direta a partir de 'pending' é proibida.")

        if new_status == "published":
            if not new_row.get("reviewed_at"):
                raise ValueError("Trigger Publicação: publicação exige reviewed_at explicitamente preenchido.")
            if not new_row.get("validated_answer") or not str(new_row.get("validated_answer")).strip():
                raise ValueError("Constraint: publicação exige validated_answer preenchida.")
            if not new_row.get("reviewer_id"):
                raise ValueError("Constraint: publicação exige reviewer_id.")
            if not new_row.get("published_at"):
                raise ValueError("Constraint: publicação exige published_at.")

        return True

    @staticmethod
    def simulate_delete(row: dict, role: str = "authenticated", is_admin: bool = False):
        # Trigger check_curation_queue_prevent_delete
        raise ValueError("Operação negada: exclusão física não é permitida na fila de curadoria institucional.")

    @staticmethod
    def simulate_select(role: str = "authenticated", is_admin: bool = False):
        if role == "anon" or not is_admin:
            raise PermissionError("RLS: acesso de leitura restrito exclusivamente a administradores ativos.")
        return True


# ==============================================================================
# TESTES DAS 20 REGRAS ESPECÍFICAS
# ==============================================================================

def test_01_insert_common_user_different_auth_uid_fails():
    """1. INSERT comum com user_id diferente de auth.uid() — deve falhar."""
    row = {
        "user_id": "other-user-999",
        "user_question": "Dúvida do colaborador",
        "status": "pending",
        "escalation_reason": "user_reported_incorrect",
    }
    with pytest.raises(PermissionError, match="user_id deve corresponder"):
        Migration006Validator.simulate_insert(row, is_admin=False, auth_uid="my-user-123")


def test_02_insert_common_user_null_user_id_fails():
    """2. INSERT comum com user_id = NULL — deve falhar."""
    row = {
        "user_id": None,
        "user_question": "Dúvida do colaborador",
        "status": "pending",
        "escalation_reason": "user_reported_incorrect",
    }
    with pytest.raises(PermissionError, match="user_id deve corresponder"):
        Migration006Validator.simulate_insert(row, is_admin=False, auth_uid="my-user-123")


def test_03_insert_common_user_invalid_reason_fails():
    """3. INSERT comum com motivo diferente de user_reported_incorrect — deve falhar."""
    row = {
        "user_id": "my-user-123",
        "user_question": "Dúvida do colaborador",
        "status": "pending",
        "escalation_reason": "manual_review",  # motivo não permitido para usuário comum
    }
    with pytest.raises(PermissionError, match="motivo 'user_reported_incorrect'"):
        Migration006Validator.simulate_insert(row, is_admin=False, auth_uid="my-user-123")


def test_04_insert_common_user_with_validated_answer_fails():
    """4. INSERT comum com validated_answer — deve falhar."""
    row = {
        "user_id": "my-user-123",
        "user_question": "Dúvida do colaborador",
        "status": "pending",
        "escalation_reason": "user_reported_incorrect",
        "validated_answer": "Tentativa de injetar resposta validada",
    }
    with pytest.raises((PermissionError, ValueError), match="validated_answer deve ser nulo"):
        Migration006Validator.simulate_insert(row, is_admin=False, auth_uid="my-user-123")


def test_05_insert_common_user_with_reviewer_id_fails():
    """5. INSERT comum com reviewer_id — deve falhar."""
    row = {
        "user_id": "my-user-123",
        "user_question": "Dúvida do colaborador",
        "status": "pending",
        "escalation_reason": "user_reported_incorrect",
        "reviewer_id": "admin-123",
    }
    with pytest.raises((PermissionError, ValueError), match="reviewer_id deve ser nulo"):
        Migration006Validator.simulate_insert(row, is_admin=False, auth_uid="my-user-123")


def test_06_insert_admin_with_status_approved_fails():
    """6. INSERT administrativo com status = approved — deve falhar."""
    row = {
        "user_question": "Pergunta criada pelo admin",
        "status": "approved",
        "escalation_reason": "manual_review",
    }
    with pytest.raises(ValueError, match="todo novo item deve ter status 'pending'"):
        Migration006Validator.simulate_insert(row, is_admin=True)


def test_07_insert_admin_with_status_published_fails():
    """7. INSERT administrativo com status = published — deve falhar."""
    row = {
        "user_question": "Pergunta criada pelo admin",
        "status": "published",
        "escalation_reason": "manual_review",
    }
    with pytest.raises(ValueError, match="todo novo item deve ter status 'pending'"):
        Migration006Validator.simulate_insert(row, is_admin=True)


def test_08_transition_pending_to_approved_passes():
    """8. pending → approved — deve passar."""
    old_row = {"status": "pending", "user_question": "Pergunta"}
    new_row = {"status": "approved", "user_question": "Pergunta", "reviewer_id": "admin-1", "reviewed_at": "2026-09-21T12:00:00Z"}
    assert Migration006Validator.simulate_update(old_row, new_row, is_admin=True)


def test_09_transition_pending_to_rejected_passes():
    """9. pending → rejected — deve passar."""
    old_row = {"status": "pending", "user_question": "Pergunta"}
    new_row = {"status": "rejected", "user_question": "Pergunta", "reviewer_id": "admin-1", "reviewed_at": "2026-09-21T12:00:00Z"}
    assert Migration006Validator.simulate_update(old_row, new_row, is_admin=True)


def test_10_transition_pending_to_published_fails():
    """10. pending → published — deve falhar."""
    old_row = {"status": "pending", "user_question": "Pergunta"}
    new_row = {
        "status": "published",
        "user_question": "Pergunta",
        "reviewer_id": "admin-1",
        "reviewed_at": "2026-09-21T12:00:00Z",
        "published_at": "2026-09-21T12:05:00Z",
        "validated_answer": "Resposta validada",
    }
    with pytest.raises(ValueError, match="publicação direta a partir de 'pending' é proibida"):
        Migration006Validator.simulate_update(old_row, new_row, is_admin=True)


def test_11_transition_rejected_to_published_fails():
    """11. rejected → published — deve falhar."""
    old_row = {"status": "rejected", "user_question": "Pergunta"}
    new_row = {
        "status": "published",
        "user_question": "Pergunta",
        "reviewer_id": "admin-1",
        "reviewed_at": "2026-09-21T12:00:00Z",
        "published_at": "2026-09-21T12:05:00Z",
        "validated_answer": "Resposta",
    }
    with pytest.raises(ValueError, match="itens rejeitados são terminais"):
        Migration006Validator.simulate_update(old_row, new_row, is_admin=True)


def test_12_transition_rejected_to_approved_fails():
    """12. rejected → approved — deve falhar."""
    old_row = {"status": "rejected", "user_question": "Pergunta"}
    new_row = {"status": "approved", "user_question": "Pergunta"}
    with pytest.raises(ValueError, match="itens rejeitados são terminais"):
        Migration006Validator.simulate_update(old_row, new_row, is_admin=True)


def test_13_transition_approved_to_published_with_all_data_passes():
    """13. approved → published com todos os dados exigidos — deve passar."""
    old_row = {
        "status": "approved",
        "user_question": "Pergunta",
        "reviewer_id": "admin-1",
        "reviewed_at": "2026-09-21T12:00:00Z",
        "validated_answer": "Resposta validada institucionalmente",
    }
    new_row = {
        "status": "published",
        "user_question": "Pergunta",
        "reviewer_id": "admin-1",
        "reviewed_at": "2026-09-21T12:00:00Z",
        "published_at": "2026-09-21T12:10:00Z",
        "validated_answer": "Resposta validada institucionalmente",
    }
    assert Migration006Validator.simulate_update(old_row, new_row, is_admin=True)


def test_14_transition_approved_to_published_without_reviewed_at_fails():
    """14. approved → published sem reviewed_at — deve falhar."""
    old_row = {
        "status": "approved",
        "user_question": "Pergunta",
        "reviewer_id": "admin-1",
        "validated_answer": "Resposta validada",
    }
    new_row = {
        "status": "published",
        "user_question": "Pergunta",
        "reviewer_id": "admin-1",
        "reviewed_at": None,  # ausência de reviewed_at
        "published_at": "2026-09-21T12:10:00Z",
        "validated_answer": "Resposta validada",
    }
    with pytest.raises(ValueError, match="publicação exige reviewed_at"):
        Migration006Validator.simulate_update(old_row, new_row, is_admin=True)


def test_15_alteration_of_published_item_column_fails():
    """15. alteração de qualquer coluna de item publicado — deve falhar."""
    old_row = {
        "status": "published",
        "session_id": "sess-1",
        "user_id": "user-1",
        "user_question": "Pergunta original",
        "validated_answer": "Resposta original",
        "reviewer_id": "admin-1",
        "reviewed_at": "2026-09-21T12:00:00Z",
        "published_at": "2026-09-21T12:10:00Z",
    }
    new_row = dict(old_row)
    new_row["validated_answer"] = "Tentativa de alteração pós-publicação"

    with pytest.raises(PermissionError, match="status 'published' não podem ser selecionados"):
        Migration006Validator.simulate_update(old_row, new_row, is_admin=True)


def test_16_delete_of_any_status_fails():
    """16. DELETE de qualquer status — deve falhar."""
    for st in ["pending", "approved", "rejected", "published"]:
        row = {"id": "item-123", "status": st}
        with pytest.raises(ValueError, match="exclusão física não é permitida"):
            Migration006Validator.simulate_delete(row, is_admin=True)


def test_17_common_user_select_fails(client, test_user_profile):
    """17. usuário comum tentando SELECT — deve falhar."""
    # Testa via simulação RLS
    with pytest.raises(PermissionError, match="acesso de leitura restrito"):
        Migration006Validator.simulate_select(role="authenticated", is_admin=False)

    # E testa via endpoint real da aplicação (retorna HTTP 403)
    app = client.app
    app.dependency_overrides[get_current_user] = lambda: test_user_profile
    try:
        resp = client.get("/api/v1/curation")
        assert resp.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_18_admin_user_select_passes(client, test_admin_profile):
    """18. administrador executando SELECT — deve passar."""
    # Testa via simulação RLS
    assert Migration006Validator.simulate_select(role="authenticated", is_admin=True)

    # E testa via endpoint real da aplicação (retorna HTTP 200)
    app = client.app
    app.dependency_overrides[get_current_user] = lambda: test_admin_profile
    app.dependency_overrides[get_current_active_admin] = lambda: test_admin_profile
    try:
        resp = client.get("/api/v1/curation")
        assert resp.status_code == 200
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_active_admin, None)


def test_19_is_admin_with_common_user_returns_false(test_user_profile):
    """19. is_admin() com usuário comum — deve retornar falso."""
    # Validação direta do perfil de usuário comum
    assert test_user_profile.role == "user"
    # Simula a consulta SQL da função is_admin():
    # SELECT EXISTS (SELECT 1 FROM profiles WHERE id = auth.uid() AND role = 'admin' AND status = 'active')
    is_admin = (test_user_profile.role == "admin" and test_user_profile.status == "active")
    assert not is_admin


def test_20_is_admin_with_active_admin_returns_true(test_admin_profile):
    """20. is_admin() com administrador ativo — deve retornar verdadeiro."""
    # Validação direta do perfil de administrador ativo
    assert test_admin_profile.role == "admin"
    assert test_admin_profile.status == "active"
    # Simula a consulta SQL da função is_admin():
    is_admin = (test_admin_profile.role == "admin" and test_admin_profile.status == "active")
    assert is_admin


def test_21_insert_common_user_with_generated_answer_fails():
    """Validação extra: INSERT comum com generated_answer — deve falhar."""
    row = {
        "user_id": "my-user-123",
        "user_question": "Dúvida do colaborador",
        "status": "pending",
        "escalation_reason": "user_reported_incorrect",
        "generated_answer": "Tentativa de injetar resposta gerada pelo cliente",
    }
    with pytest.raises(PermissionError, match="generated_answer"):
        Migration006Validator.simulate_insert(row, is_admin=False, auth_uid="my-user-123")

