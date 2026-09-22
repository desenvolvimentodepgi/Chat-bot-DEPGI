"""Módulo de inventário recursivo somente leitura do Google Drive.

Este módulo realiza a varredura da pasta raiz e subpastas via Google Drive API v3,
coletando metadados de arquivos sem realizar download, gravação no banco ou extração de texto.
"""

import argparse
import json
import os
import sys
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.core.config import get_settings
from app.ingestion.base import (
    FOLDER_MIME_TYPE,
    SHORTCUT_MIME_TYPE,
    SUPPORTED_MIME_TYPES,
    DiscoveredFolderItem,
    DocumentSource,
    FileInventoryItem,
    FolderInventoryItem,
    InventoryReport,
)

# Escopos estritamente de leitura para conformidade com governança e segurança
DRIVE_READONLY_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


class GoogleDriveInventorySource(DocumentSource):
    """Implementação da fonte de inventário para Google Drive."""

    def __init__(
        self,
        credentials_path: Optional[str] = None,
        drive_service: Optional[Any] = None,
    ) -> None:
        """Inicializa o cliente do Google Drive.

        Permite injeção de drive_service mockado para testes unitários isolados.
        """
        self.credentials_path = credentials_path
        self._drive_service = drive_service

    def _get_service(self) -> Any:
        """Constrói ou retorna o serviço autenticado da Google Drive API v3."""
        if self._drive_service is not None:
            return self._drive_service

        cred_path = self.credentials_path or get_settings().GOOGLE_SERVICE_ACCOUNT_JSON_PATH

        if not cred_path or not os.path.exists(cred_path):
            raise FileNotFoundError(
                f"Arquivo de credenciais da conta de serviço não encontrado: {cred_path}"
            )

        try:
            credentials = service_account.Credentials.from_service_account_file(
                cred_path,
                scopes=DRIVE_READONLY_SCOPES,
            )
            self._drive_service = build("drive", "v3", credentials=credentials, cache_discovery=False)
            return self._drive_service
        except Exception as exc:
            # Nunca expõe chaves ou conteúdo interno da credencial
            raise RuntimeError("Falha na autenticação da conta de serviço Google Cloud.") from exc

    def _list_folder_children(
        self,
        service: Any,
        folder_id: str,
    ) -> List[Dict[str, Any]]:
        """Lista todos os itens diretos de uma pasta via paginação."""
        items: List[Dict[str, Any]] = []
        page_token: Optional[str] = None
        query = f"'{folder_id}' in parents and trashed = false"
        fields = (
            "nextPageToken, files(id, name, mimeType, modifiedTime, size, "
            "parents, webViewLink, trashed, shortcutDetails)"
        )

        while True:
            request = service.files().list(
                q=query,
                pageToken=page_token,
                pageSize=100,
                fields=fields,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            response = request.execute()
            files = response.get("files", [])
            items.extend(files)

            page_token = response.get("nextPageToken")
            if not page_token:
                break

        return items

    def scan_inventory(
        self,
        root_folder_id: str,
        max_files: Optional[int] = None,
    ) -> InventoryReport:
        """Executa a travessia recursiva (BFS) da pasta raiz e suas subpastas."""
        start_time = time.time()
        timestamp = datetime.now(timezone.utc).isoformat()

        if not root_folder_id or not root_folder_id.strip():
            raise ValueError(
                "O ID da pasta raiz do Google Drive não foi fornecido ou está vazio."
            )

        raw_ids = [fid.strip() for fid in root_folder_id.split(",") if fid.strip()]
        if not raw_ids:
            raise ValueError(
                "O ID da pasta raiz do Google Drive não foi fornecido ou está vazio."
            )

        for fid in raw_ids:
            if "drive.google.com" in fid:
                raise ValueError(
                    "O identificador da pasta deve ser somente o ID, não o link completo."
                )

        service = self._get_service()

        folders_list: List[FolderInventoryItem] = []
        files_list: List[FileInventoryItem] = []
        errors: List[str] = []
        visited_folder_ids: Set[str] = set()

        supported_count = 0
        ignored_count = 0
        permission_denied_count = 0

        root_id_set = set(raw_ids)
        clean_root_id = ",".join(raw_ids)

        # Fila para travessia BFS: (folder_id, folder_path, folder_name)
        queue: deque = deque()
        for fid in raw_ids:
            visited_folder_ids.add(fid)
            queue.append((fid, "/", fid))

        while queue:
            current_folder_id, current_path, current_name = queue.popleft()

            # Registra pasta visitada (exceto se for raiz inicial, para clareza)
            if current_folder_id not in root_id_set:
                folders_list.append(
                    FolderInventoryItem(
                        folder_id=current_folder_id,
                        name=current_name,
                        parent_id=None,
                        folder_path=current_path,
                    )
                )

            try:
                children = self._list_folder_children(service, current_folder_id)
            except HttpError as http_err:
                error_status = getattr(http_err.resp, "status", None)
                if error_status in (403, 401):
                    permission_denied_count += 1
                    errors.append(f"Permissão negada ao listar pasta ID: {current_folder_id}")
                else:
                    errors.append(f"Erro HTTP {error_status} na pasta ID: {current_folder_id}")
                continue
            except Exception as exc:
                errors.append(f"Falha ao consultar pasta ID {current_folder_id}: {type(exc).__name__}")
                continue

            for item in children:
                mime_type = item.get("mimeType", "")
                item_id = item.get("id", "")
                item_name = item.get("name", "sem_nome")

                # Trata atalhos (shortcuts)
                if mime_type == SHORTCUT_MIME_TYPE:
                    shortcut_details = item.get("shortcutDetails", {})
                    target_id = shortcut_details.get("targetId")
                    target_mime = shortcut_details.get("targetMimeType")
                    if not target_id or not target_mime:
                        ignored_count += 1
                        continue
                    # Se o atalho aponta para pasta não visitada
                    if target_mime == FOLDER_MIME_TYPE and target_id not in visited_folder_ids:
                        sub_path = f"{current_path.rstrip('/')}/{item_name}"
                        visited_folder_ids.add(target_id)
                        queue.append((target_id, sub_path, item_name))
                        continue
                    mime_type = target_mime
                    item_id = target_id

                # Se for subpasta
                if mime_type == FOLDER_MIME_TYPE:
                    if item_id not in visited_folder_ids:
                        visited_folder_ids.add(item_id)
                        sub_path = f"{current_path.rstrip('/')}/{item_name}"
                        queue.append((item_id, sub_path, item_name))
                    continue

                # Trata arquivo
                is_supported = mime_type in SUPPORTED_MIME_TYPES
                status = "supported" if is_supported else "ignored"
                if is_supported:
                    supported_count += 1
                else:
                    ignored_count += 1

                size_val = None
                raw_size = item.get("size")
                if raw_size is not None:
                    try:
                        size_val = int(raw_size)
                    except (ValueError, TypeError):
                        size_val = None

                files_list.append(
                    FileInventoryItem(
                        file_id=item_id,
                        name=item_name,
                        mime_type=mime_type,
                        modified_time=item.get("modifiedTime"),
                        size=size_val,
                        parent_id=current_folder_id,
                        folder_path=current_path,
                        web_view_link=item.get("webViewLink"),
                        status=status,
                    )
                )

                # Verifica limite de arquivos
                if max_files is not None and len(files_list) >= max_files:
                    queue.clear()
                    break

        execution_time = round(time.time() - start_time, 3)

        return InventoryReport(
            timestamp=timestamp,
            execution_time_seconds=execution_time,
            root_folder_id=clean_root_id,
            total_folders=len(folders_list),
            total_files=len(files_list),
            supported_files=supported_count,
            ignored_files=ignored_count,
            permission_denied_files=permission_denied_count,
            error_files=len(errors),
            errors=errors,
            folders=folders_list,
            files=files_list,
        )

    def discover_shared_folders(self) -> List[DiscoveredFolderItem]:
        """Descobre pastas compartilhadas diretamente com a conta de serviço em modo somente leitura."""
        service = self._get_service()
        folders: List[DiscoveredFolderItem] = []
        seen_ids: Set[str] = set()

        fields = (
            "nextPageToken, files(id, name, mimeType, modifiedTime, webViewLink, parents, trashed)"
        )

        def _fetch_folders(query: str) -> None:
            page_token: Optional[str] = None
            while True:
                request = service.files().list(
                    q=query,
                    pageToken=page_token,
                    pageSize=100,
                    fields=fields,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                response = request.execute()
                for item in response.get("files", []):
                    item_id = item.get("id")
                    if not item_id or item_id in seen_ids:
                        continue
                    if item.get("trashed") is True:
                        continue
                    if item.get("mimeType") != FOLDER_MIME_TYPE:
                        continue

                    seen_ids.add(item_id)
                    parents = item.get("parents") or []
                    parent_id = parents[0] if parents else None

                    folders.append(
                        DiscoveredFolderItem(
                            name=item.get("name", "sem_nome"),
                            file_id=item_id,
                            mime_type=item.get("mimeType", FOLDER_MIME_TYPE),
                            modified_time=item.get("modifiedTime"),
                            web_view_link=item.get("webViewLink"),
                            parent_id=parent_id,
                        )
                    )

                page_token = response.get("nextPageToken")
                if not page_token:
                    break

        # 1. Consulta primária com sharedWithMe = true
        primary_query = (
            "trashed = false and sharedWithMe = true and mimeType = 'application/vnd.google-apps.folder'"
        )
        try:
            _fetch_folders(primary_query)
        except HttpError as http_err:
            error_status = getattr(http_err.resp, "status", None)
            raise RuntimeError(
                f"Erro HTTP {error_status} ao consultar pastas na Google Drive API."
            ) from http_err
        except Exception as exc:
            raise RuntimeError(
                f"Falha na comunicação com a Google Drive API: {type(exc).__name__}"
            ) from exc

        # 2. Alternativa segura caso sharedWithMe=true não retorne pastas
        if not folders:
            alt_query = "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
            try:
                _fetch_folders(alt_query)
            except Exception:
                pass

            # Também verifica drives compartilhados caso existam
            try:
                drives_req = service.drives().list(pageSize=100)
                drives_resp = drives_req.execute()
                for d in drives_resp.get("drives", []):
                    d_id = d.get("id")
                    if d_id and d_id not in seen_ids:
                        seen_ids.add(d_id)
                        folders.append(
                            DiscoveredFolderItem(
                                name=d.get("name", "Drive Compartilhado"),
                                file_id=d_id,
                                mime_type=FOLDER_MIME_TYPE,
                                modified_time=None,
                                web_view_link=None,
                                parent_id=None,
                            )
                        )
            except Exception:
                pass

        return folders


def run_inventory_cli(argv: Optional[List[str]] = None) -> int:
    """Ponto de entrada CLI para execução do inventário."""
    parser = argparse.ArgumentParser(
        description="Inventário recursivo e somente leitura do Google Drive."
    )
    parser.add_argument(
        "--discover-shared-folders",
        action="store_true",
        help="Descobre e lista as pastas compartilhadas diretamente com a conta de serviço.",
    )
    parser.add_argument(
        "--max-files",
        type=int,
        default=10,
        help="Limite máximo de arquivos para coletar no inventário (padrão: 10).",
    )
    parser.add_argument(
        "--folder-id",
        type=str,
        default=None,
        help="ID da pasta raiz do Google Drive (se omitido, lê GOOGLE_DRIVE_FOLDER_IDS do ambiente).",
    )
    parser.add_argument(
        "--credentials-path",
        type=str,
        default=None,
        help="Caminho do JSON da conta de serviço (se omitido, lê GOOGLE_SERVICE_ACCOUNT_JSON_PATH).",
    )
    parser.add_argument(
        "--output-file",
        type=str,
        default="reports/drive_inventory.json",
        help="Caminho do relatório JSON a ser gerado fora da imagem (padrão: reports/drive_inventory.json).",
    )
    parser.add_argument(
        "--shared-folders-output",
        type=str,
        default="reports/shared_folders.json",
        help="Caminho do relatório JSON para pastas descobertas (padrão: reports/shared_folders.json).",
    )

    args = parser.parse_args(argv)

    settings = get_settings()

    if args.discover_shared_folders:
        credentials_path = args.credentials_path or settings.GOOGLE_SERVICE_ACCOUNT_JSON_PATH
        print("=" * 70)
        print("DESCOBERTA DE PASTAS COMPARTILHADAS (GOOGLE DRIVE)")
        print("=" * 70)
        source = GoogleDriveInventorySource(credentials_path=credentials_path)
        try:
            discovered = source.discover_shared_folders()
        except Exception as exc:
            print(f"ERRO durante a descoberta de pastas: {exc}", file=sys.stderr)
            return 1

        # Salva o relatório de pastas compartilhadas em JSON fora da imagem
        os.makedirs(os.path.dirname(os.path.abspath(args.shared_folders_output)), exist_ok=True)
        report_data = [folder.model_dump() for folder in discovered]
        with open(args.shared_folders_output, "w", encoding="utf-8") as f:
            json.dump(report_data, f, ensure_ascii=False, indent=2)

        print(f"\nTotal de pastas encontradas: {len(discovered)}\n")
        print("-" * 70)
        for idx, folder in enumerate(discovered, start=1):
            print(f"[{idx}] Nome:        {folder.name}")
            print(f"    ID:          {folder.file_id}")
            print(f"    MIME:        {folder.mime_type}")
            if folder.modified_time:
                print(f"    Modificado:  {folder.modified_time}")
            if folder.web_view_link:
                print(f"    Link:        {folder.web_view_link}")
            if folder.parent_id:
                print(f"    Parent ID:   {folder.parent_id}")
            print("-" * 70)
        print(f"\nRelatório de pastas descobertas salvo em: {args.shared_folders_output}")
        print("=" * 70)
        return 0
    folder_id = args.folder_id if args.folder_id is not None else settings.GOOGLE_DRIVE_FOLDER_IDS

    if not folder_id or not folder_id.strip():
        print(
            "ERRO: A variável GOOGLE_DRIVE_FOLDER_IDS está ausente ou vazia no ambiente.",
            file=sys.stderr,
        )
        print(
            "Por favor, configure o ID da pasta raiz do Google Drive no arquivo .env antes de executar.",
            file=sys.stderr,
        )
        return 1

    credentials_path = args.credentials_path or settings.GOOGLE_SERVICE_ACCOUNT_JSON_PATH

    print("=" * 70)
    print("INICIANDO INVENTÁRIO SOMENTE LEITURA DO GOOGLE DRIVE")
    print("=" * 70)
    print(f"- Limite de arquivos (--max-files): {args.max_files}")
    print(f"- Destino do relatório: {args.output_file}")
    print("-" * 70)

    source = GoogleDriveInventorySource(credentials_path=credentials_path)

    try:
        report = source.scan_inventory(root_folder_id=folder_id, max_files=args.max_files)
    except Exception as exc:
        print(f"ERRO durante o inventário: {exc}", file=sys.stderr)
        return 1

    # Salva relatório em JSON na pasta externa
    os.makedirs(os.path.dirname(os.path.abspath(args.output_file)), exist_ok=True)
    with open(args.output_file, "w", encoding="utf-8") as f:
        json.dump(report.model_dump(), f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 70)
    print("RELATÓRIO DO INVENTÁRIO CONCLUÍDO")
    print("=" * 70)
    print(f"- Pastas encontradas:        {report.total_folders}")
    print(f"- Total de arquivos listados: {report.total_files}")
    print(f"- Arquivos suportados:       {report.supported_files}")
    print(f"- Arquivos ignorados:        {report.ignored_files}")
    print(f"- Arquivos sem permissão:    {report.permission_denied_files}")
    print(f"- Total de erros:            {report.error_files}")
    print(f"- Tempo de execução:         {report.execution_time_seconds}s")
    print(f"- Arquivo salvo em:          {args.output_file}")
    print("=" * 70)

    return 0


if __name__ == "__main__":
    sys.exit(run_inventory_cli())
