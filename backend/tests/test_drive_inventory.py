"""Testes unitários para o módulo de inventário do Google Drive."""

from unittest.mock import MagicMock
import httplib2
import pytest
from googleapiclient.errors import HttpError

from app.ingestion.base import DiscoveredFolderItem, FOLDER_MIME_TYPE
from app.ingestion.drive_inventory import GoogleDriveInventorySource, run_inventory_cli


def _create_mock_drive_service(pages_by_query_or_parent):
    """Cria um mock da Google Drive API v3 simulando files().list()."""
    mock_service = MagicMock()

    def list_side_effect(q, pageToken=None, **kwargs):
        mock_req = MagicMock()
        # Encontra as páginas correspondentes à query ou chave
        for key, pages in pages_by_query_or_parent.items():
            if key in q:
                if pageToken:
                    idx = int(pageToken)
                else:
                    idx = 0

                page_data = pages[idx]
                next_token = str(idx + 1) if (idx + 1) < len(pages) else None
                response = {
                    "files": page_data,
                    "nextPageToken": next_token,
                }
                mock_req.execute.return_value = response
                return mock_req

        mock_req.execute.return_value = {"files": [], "nextPageToken": None}
        return mock_req

    mock_service.files.return_value.list.side_effect = list_side_effect
    return mock_service


def test_pagination():
    """Testa se a paginação da Google Drive API é percorrida por completo."""
    page_1 = [
        {"id": f"file_{i}", "name": f"doc_{i}.pdf", "mimeType": "application/pdf"}
        for i in range(1, 6)
    ]
    page_2 = [
        {"id": f"file_{i}", "name": f"doc_{i}.pdf", "mimeType": "application/pdf"}
        for i in range(6, 11)
    ]

    mock_service = _create_mock_drive_service({"root_folder_id": [page_1, page_2]})

    source = GoogleDriveInventorySource(drive_service=mock_service)
    report = source.scan_inventory(root_folder_id="root_folder_id", max_files=20)

    assert report.total_files == 10
    assert report.supported_files == 10
    assert report.total_folders == 0
    assert len(report.files) == 10
    assert report.files[0].file_id == "file_1"
    assert report.files[9].file_id == "file_10"


def test_recursive_traversal():
    """Testa a travessia recursiva em árvore (pasta raiz, subpastas e arquivos)."""
    root_items = [
        {"id": "sub_1", "name": "Diretoria", "mimeType": FOLDER_MIME_TYPE},
        {"id": "sub_2", "name": "Normativas", "mimeType": FOLDER_MIME_TYPE},
        {"id": "doc_root", "name": "manual.pdf", "mimeType": "application/pdf"},
    ]
    sub_1_items = [
        {"id": "doc_sub1", "name": "ata.docx", "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    ]
    sub_2_items = [
        {"id": "sub_deep", "name": "2026", "mimeType": FOLDER_MIME_TYPE},
    ]
    sub_deep_items = [
        {"id": "doc_deep", "name": "resolucao_2026.pdf", "mimeType": "application/pdf"}
    ]

    pages_map = {
        "root_id": [root_items],
        "sub_1": [sub_1_items],
        "sub_2": [sub_2_items],
        "sub_deep": [sub_deep_items],
    }

    mock_service = _create_mock_drive_service(pages_map)

    source = GoogleDriveInventorySource(drive_service=mock_service)
    report = source.scan_inventory(root_folder_id="root_id", max_files=50)

    assert report.total_folders == 3  # sub_1, sub_2, sub_deep
    assert report.total_files == 3    # doc_root, doc_sub1, doc_deep
    folder_paths = {f.folder_path for f in report.folders}
    assert "/Diretoria" in folder_paths
    assert "/Normativas" in folder_paths
    assert "/Normativas/2026" in folder_paths


def test_filter_trashed_items():
    """Testa que a query de busca exige explicitamente 'trashed = false'."""
    mock_service = MagicMock()
    mock_req = MagicMock()
    mock_req.execute.return_value = {"files": [], "nextPageToken": None}
    mock_service.files.return_value.list.return_value = mock_req

    source = GoogleDriveInventorySource(drive_service=mock_service)
    source.scan_inventory(root_folder_id="valid_folder_id", max_files=10)

    # Verifica os argumentos passados para files().list()
    called_kwargs = mock_service.files.return_value.list.call_args.kwargs
    assert "trashed = false" in called_kwargs["q"]
    assert "'valid_folder_id' in parents" in called_kwargs["q"]


def test_file_limit_max_files():
    """Testa se a execução respeita estritamente o limite de max_files e para."""
    twenty_files = [
        {"id": f"file_{i}", "name": f"doc_{i}.pdf", "mimeType": "application/pdf"}
        for i in range(1, 21)
    ]
    mock_service = _create_mock_drive_service({"root_id": [twenty_files]})

    source = GoogleDriveInventorySource(drive_service=mock_service)
    report = source.scan_inventory(root_folder_id="root_id", max_files=10)

    assert report.total_files == 10
    assert len(report.files) == 10


def test_missing_credential():
    """Testa erro ao tentar inicializar com credencial inexistente."""
    source = GoogleDriveInventorySource(credentials_path="/caminho/falso/nao_existe.json")

    with pytest.raises(FileNotFoundError) as exc_info:
        source.scan_inventory(root_folder_id="root_id")

    assert "Arquivo de credenciais da conta de serviço não encontrado" in str(exc_info.value)


def test_missing_root_folder():
    """Testa validação quando o ID da pasta raiz está ausente, vazio ou é uma URL."""
    mock_service = MagicMock()
    source = GoogleDriveInventorySource(drive_service=mock_service)

    with pytest.raises(ValueError) as exc_info:
        source.scan_inventory(root_folder_id="")
    assert "não foi fornecido ou está vazio" in str(exc_info.value)

    with pytest.raises(ValueError) as exc_info_url:
        source.scan_inventory(root_folder_id="https://drive.google.com/drive/folders/12345ABC")
    assert "somente o ID, não o link completo" in str(exc_info_url.value)


def test_api_error_handling():
    """Testa tratamento gracioso de erros da API (como 403 Forbidden por falta de permissão)."""
    mock_service = MagicMock()
    mock_req = MagicMock()

    resp = httplib2.Response({"status": 403})
    mock_req.execute.side_effect = HttpError(resp, b"The caller does not have permission")
    mock_service.files.return_value.list.return_value = mock_req

    source = GoogleDriveInventorySource(drive_service=mock_service)
    report = source.scan_inventory(root_folder_id="protected_folder")

    assert report.total_files == 0
    assert report.permission_denied_files == 1
    assert len(report.errors) == 1
    assert "Permissão negada" in report.errors[0]


def test_unsupported_mime_types_marked_as_ignored():
    """Testa se arquivos não suportados são catalogados com status ignored."""
    files = [
        {"id": "doc1", "name": "manual.pdf", "mimeType": "application/pdf"},
        {"id": "vid1", "name": "video.mp4", "mimeType": "video/mp4"},
        {"id": "exe1", "name": "setup.exe", "mimeType": "application/x-msdownload"},
    ]
    mock_service = _create_mock_drive_service({"root_id": [files]})

    source = GoogleDriveInventorySource(drive_service=mock_service)
    report = source.scan_inventory(root_folder_id="root_id", max_files=10)

    assert report.total_files == 3
    assert report.supported_files == 1
    assert report.ignored_files == 2

    status_by_id = {f.file_id: f.status for f in report.files}
    assert status_by_id["doc1"] == "supported"
    assert status_by_id["vid1"] == "ignored"
    assert status_by_id["exe1"] == "ignored"


def test_macro_enabled_excel_xlsm_supported():
    """Testa se planilhas Excel habilitadas para macro (.xlsm) são marcadas como supported."""
    files = [
        {
            "id": "xlsm1",
            "name": "Anexo I - Ficha Técnica Meta DEPGI.xlsm",
            "mimeType": "application/vnd.ms-excel.sheet.macroenabled.12",
        },
        {
            "id": "xlsx1",
            "name": "Planilha Normal.xlsx",
            "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        },
    ]
    mock_service = _create_mock_drive_service({"root_id": [files]})

    source = GoogleDriveInventorySource(drive_service=mock_service)
    report = source.scan_inventory(root_folder_id="root_id", max_files=10)

    assert report.total_files == 2
    assert report.supported_files == 2
    assert report.ignored_files == 0
    assert report.files[0].status == "supported"
    assert report.files[1].status == "supported"



def test_cli_missing_folder_id(capsys, monkeypatch):
    """Testa se o CLI reporta erro quando GOOGLE_DRIVE_FOLDER_IDS não está configurado."""
    monkeypatch.setattr("app.ingestion.drive_inventory.get_settings", lambda: MagicMock(GOOGLE_DRIVE_FOLDER_IDS=""))
    exit_code = run_inventory_cli([])
    assert exit_code == 1

    captured = capsys.readouterr()
    assert "ERRO: A variável GOOGLE_DRIVE_FOLDER_IDS está ausente ou vazia" in captured.err


def test_discover_filter_only_folders():
    """Testa se a descoberta filtra somente pastas, ignorando arquivos."""
    items = [
        {"id": "f_1", "name": "Pasta 1", "mimeType": FOLDER_MIME_TYPE, "trashed": False},
        {"id": "doc_1", "name": "Manual.pdf", "mimeType": "application/pdf", "trashed": False},
        {"id": "f_2", "name": "Pasta 2", "mimeType": FOLDER_MIME_TYPE, "trashed": False},
        {"id": "img_1", "name": "foto.png", "mimeType": "image/png", "trashed": False},
    ]
    mock_service = MagicMock()
    mock_req = MagicMock()
    mock_req.execute.return_value = {"files": items, "nextPageToken": None}
    mock_service.files.return_value.list.return_value = mock_req

    source = GoogleDriveInventorySource(drive_service=mock_service)
    folders = source.discover_shared_folders()

    assert len(folders) == 2
    assert [f.file_id for f in folders] == ["f_1", "f_2"]
    assert [f.name for f in folders] == ["Pasta 1", "Pasta 2"]


def test_discover_exclude_trashed_items():
    """Testa se itens marcados como lixeira são excluídos e query inclui trashed = false."""
    items = [
        {"id": "f_active", "name": "Ativa", "mimeType": FOLDER_MIME_TYPE, "trashed": False},
        {"id": "f_trashed", "name": "Lixeira", "mimeType": FOLDER_MIME_TYPE, "trashed": True},
    ]
    mock_service = MagicMock()
    mock_req = MagicMock()
    mock_req.execute.return_value = {"files": items, "nextPageToken": None}
    mock_service.files.return_value.list.return_value = mock_req

    source = GoogleDriveInventorySource(drive_service=mock_service)
    folders = source.discover_shared_folders()

    assert len(folders) == 1
    assert folders[0].file_id == "f_active"
    called_q = mock_service.files.return_value.list.call_args.kwargs["q"]
    assert "trashed = false" in called_q


def test_discover_pagination():
    """Testa a paginação durante a descoberta de pastas compartilhadas."""
    page_1 = [
        {"id": "f_1", "name": "Pasta 1", "mimeType": FOLDER_MIME_TYPE},
        {"id": "f_2", "name": "Pasta 2", "mimeType": FOLDER_MIME_TYPE},
    ]
    page_2 = [
        {"id": "f_3", "name": "Pasta 3", "mimeType": FOLDER_MIME_TYPE},
        {"id": "f_4", "name": "Pasta 4", "mimeType": FOLDER_MIME_TYPE},
        {"id": "f_5", "name": "Pasta 5", "mimeType": FOLDER_MIME_TYPE},
    ]

    mock_service = MagicMock()

    def list_side_effect(q, pageToken=None, **kwargs):
        mock_req = MagicMock()
        if not pageToken:
            mock_req.execute.return_value = {"files": page_1, "nextPageToken": "token_page2"}
        else:
            mock_req.execute.return_value = {"files": page_2, "nextPageToken": None}
        return mock_req

    mock_service.files.return_value.list.side_effect = list_side_effect

    source = GoogleDriveInventorySource(drive_service=mock_service)
    folders = source.discover_shared_folders()

    assert len(folders) == 5
    assert [f.file_id for f in folders] == ["f_1", "f_2", "f_3", "f_4", "f_5"]


def test_discover_empty_return():
    """Testa comportamento quando nenhuma pasta compartilhada é encontrada."""
    mock_service = MagicMock()
    mock_req = MagicMock()
    mock_req.execute.return_value = {"files": [], "nextPageToken": None}
    mock_service.files.return_value.list.return_value = mock_req
    mock_service.drives.return_value.list.return_value.execute.return_value = {"drives": []}

    source = GoogleDriveInventorySource(drive_service=mock_service)
    folders = source.discover_shared_folders()

    assert folders == []


def test_discover_api_error():
    """Testa tratamento de erro da API durante a descoberta."""
    mock_service = MagicMock()
    mock_req = MagicMock()
    resp = httplib2.Response({"status": 500})
    mock_req.execute.side_effect = HttpError(resp, b"Internal Server Error")
    mock_service.files.return_value.list.return_value = mock_req

    source = GoogleDriveInventorySource(drive_service=mock_service)
    with pytest.raises(RuntimeError) as exc_info:
        source.discover_shared_folders()

    assert "Erro HTTP 500" in str(exc_info.value)


def test_discover_missing_credential():
    """Testa erro ao tentar descobrir pastas sem arquivo de credencial válido."""
    source = GoogleDriveInventorySource(credentials_path="/path/inexistente/creds.json")
    with pytest.raises(FileNotFoundError) as exc_info:
        source.discover_shared_folders()

    assert "Arquivo de credenciais da conta de serviço não encontrado" in str(exc_info.value)


def test_cli_discover_shared_folders(capsys, monkeypatch):
    """Testa execução do CLI com flag --discover-shared-folders."""
    mock_source = MagicMock()
    mock_source.discover_shared_folders.return_value = [
        DiscoveredFolderItem(
            name="Diretoria",
            file_id="id_123",
            mime_type=FOLDER_MIME_TYPE,
            modified_time="2026-09-16",
            web_view_link="https://drive.google.com/...",
            parent_id=None,
        )
    ]
    monkeypatch.setattr("app.ingestion.drive_inventory.GoogleDriveInventorySource", lambda **kwargs: mock_source)

    exit_code = run_inventory_cli(["--discover-shared-folders"])
    assert exit_code == 0

    captured = capsys.readouterr()
    assert "DESCOBERTA DE PASTAS COMPARTILHADAS" in captured.out
    assert "Total de pastas encontradas: 1" in captured.out
    assert "ID:          id_123" in captured.out


def test_scan_inventory_multiple_root_ids():
    """Testa varredura com múltiplos IDs de pastas raízes separados por vírgula."""
    items_root_1 = [{"id": "doc_1", "name": "doc1.pdf", "mimeType": "application/pdf"}]
    items_root_2 = [{"id": "doc_2", "name": "doc2.pdf", "mimeType": "application/pdf"}]
    pages_map = {
        "id_root1": [items_root_1],
        "id_root2": [items_root_2],
    }
    mock_service = _create_mock_drive_service(pages_map)
    source = GoogleDriveInventorySource(drive_service=mock_service)
    report = source.scan_inventory(root_folder_id="id_root1, id_root2", max_files=10)

    assert report.total_files == 2
    assert [f.file_id for f in report.files] == ["doc_1", "doc_2"]


