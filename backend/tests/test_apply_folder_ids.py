"""Testes unitários para extração de IDs de pastas e aplicação segura no .env."""

import json
import pytest

from app.ingestion.apply_folder_ids import (
    apply_folder_ids_to_env,
    extract_folder_ids_from_report,
)


def test_extract_folder_ids(tmp_path):
    """Testa a extração correta de file_id a partir do relatório JSON."""
    report_file = tmp_path / "shared_folders.json"
    data = [
        {"name": "Pasta 1", "file_id": "id_aaa", "mime_type": "application/vnd.google-apps.folder"},
        {"name": "Pasta 2", "file_id": "id_bbb", "mime_type": "application/vnd.google-apps.folder"},
        {"name": "Pasta 3", "file_id": "id_ccc", "mime_type": "application/vnd.google-apps.folder"},
    ]
    report_file.write_text(json.dumps(data), encoding="utf-8")

    ids = extract_folder_ids_from_report(str(report_file))
    assert ids == ["id_aaa", "id_bbb", "id_ccc"]


def test_remove_duplicates(tmp_path):
    """Testa a remoção de IDs duplicados preservando a ordem da primeira ocorrência."""
    report_file = tmp_path / "shared_folders.json"
    data = [
        {"name": "Pasta 1", "file_id": "id_aaa"},
        {"name": "Pasta 1 Repetida", "file_id": "id_aaa"},
        {"name": "Pasta 2", "file_id": "id_bbb"},
        {"name": "Pasta 2 Repetida", "file_id": "id_bbb"},
        {"name": "Pasta 3", "file_id": "id_ccc"},
    ]
    report_file.write_text(json.dumps(data), encoding="utf-8")

    ids = extract_folder_ids_from_report(str(report_file))
    assert ids == ["id_aaa", "id_bbb", "id_ccc"]


def test_preserve_other_env_lines_and_update_only_target(tmp_path):
    """Testa se todas as demais linhas do .env são preservadas e somente GOOGLE_DRIVE_FOLDER_IDS é atualizada."""
    env_file = tmp_path / ".env"
    initial_content = (
        "# Arquivo de configuração de teste\n"
        "APP_NAME=bot-teste\n"
        "LOG_LEVEL=DEBUG\n"
        "\n"
        "# Supabase\n"
        "SUPABASE_URL=https://exemplo.supabase.co\n"
        "GOOGLE_DRIVE_FOLDER_IDS=\n"
        "RESEND_FROM_EMAIL=contato@emserh.ma.gov.br\n"
    )
    env_file.write_text(initial_content, encoding="utf-8")

    test_ids = ["id_1", "id_2", "id_3", "id_4", "id_5"]
    success, msg = apply_folder_ids_to_env(str(env_file), test_ids, backup=True)

    assert success is True
    assert "atualizada com 5 IDs" in msg

    updated_lines = env_file.read_text(encoding="utf-8").splitlines()
    assert "# Arquivo de configuração de teste" in updated_lines
    assert "APP_NAME=bot-teste" in updated_lines
    assert "LOG_LEVEL=DEBUG" in updated_lines
    assert "SUPABASE_URL=https://exemplo.supabase.co" in updated_lines
    assert "GOOGLE_DRIVE_FOLDER_IDS=id_1,id_2,id_3,id_4,id_5" in updated_lines
    assert "RESEND_FROM_EMAIL=contato@emserh.ma.gov.br" in updated_lines

    # Verifica se o backup foi criado com o conteúdo original
    backup_file = tmp_path / ".env.bak"
    assert backup_file.exists()
    assert backup_file.read_text(encoding="utf-8") == initial_content


def test_prevent_alteration_when_report_empty(tmp_path):
    """Testa impedimento de alteração no .env quando o relatório JSON está vazio."""
    report_file = tmp_path / "shared_folders.json"
    report_file.write_text("[]", encoding="utf-8")

    env_file = tmp_path / ".env"
    env_file.write_text("GOOGLE_DRIVE_FOLDER_IDS=\n", encoding="utf-8")

    with pytest.raises(ValueError) as exc_info:
        extract_folder_ids_from_report(str(report_file))

    assert "Nenhuma pasta encontrada no relatório" in str(exc_info.value)
    # Garante que o .env permaneceu inalterado
    assert env_file.read_text(encoding="utf-8") == "GOOGLE_DRIVE_FOLDER_IDS=\n"


def test_handle_invalid_json(tmp_path):
    """Testa tratamento de erro quando o relatório JSON está corrompido ou malformado."""
    report_file = tmp_path / "corrupted.json"
    report_file.write_text("{conteudo_invalido_sem_fechamento", encoding="utf-8")

    with pytest.raises(ValueError) as exc_info:
        extract_folder_ids_from_report(str(report_file))

    assert "JSON inválido ou corrompido" in str(exc_info.value)


def test_missing_report_file():
    """Testa tratamento de erro ao tentar ler relatório inexistente."""
    with pytest.raises(FileNotFoundError):
        extract_folder_ids_from_report("/caminho/falso/nao_existe.json")
