"""Módulo gerenciador de extração de conteúdo de documentos baixados temporariamente do Google Drive."""

import argparse
import io
import json
import os
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from app.core.config import get_settings
from app.ingestion.base import SUPPORTED_MIME_TYPES
from app.ingestion.extractors import ExtractionResult, get_extractor_for_mime_type
from app.ingestion.ocr_service import OcrService, TesseractNotInstalledError

# Escopos estritamente de leitura
DRIVE_READONLY_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


class ExtractionBatchReport(BaseModel):
    """Relatório consolidado da extração de documentos em lote."""

    timestamp: str
    execution_time_seconds: float
    total_found: int = 0
    total_processed: int = 0
    total_extracted: int = 0
    total_needs_ocr: int = 0
    total_ocr_empty: int = 0
    total_ocr_applied: int = 0
    total_ignored: int = 0
    total_failed: int = 0
    processed_mime_types: Dict[str, int] = Field(default_factory=dict)
    results: List[ExtractionResult] = Field(default_factory=list)


class ContentExtractionManager:
    """Gerenciador de download temporário e extração de conteúdo textual de documentos."""

    def __init__(
        self,
        credentials_path: Optional[str] = None,
        drive_service: Optional[Any] = None,
        enable_ocr: bool = False,
        ocr_service: Optional[OcrService] = None,
    ) -> None:
        self.credentials_path = credentials_path
        self._drive_service = drive_service
        self.enable_ocr = enable_ocr
        self.ocr_service = ocr_service

    def _get_service(self) -> Any:
        if self._drive_service is not None:
            return self._drive_service

        cred_path = self.credentials_path or get_settings().GOOGLE_SERVICE_ACCOUNT_JSON_PATH

        if not cred_path or not os.path.exists(cred_path):
            host_path = get_settings().GOOGLE_SERVICE_ACCOUNT_HOST_PATH
            if host_path and os.path.exists(host_path):
                cred_path = host_path
            else:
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
            raise RuntimeError("Falha na autenticação da conta de serviço Google Cloud.") from exc

    def download_file_to_temp(self, file_id: str, destination_path: str) -> None:
        """Baixa o arquivo binário do Google Drive para um caminho temporário local."""
        service = self._get_service()
        request = service.files().get_media(fileId=file_id, supportsAllDrives=True)

        with open(destination_path, "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()

    def process_document(
        self,
        file_item: Dict[str, Any],
        enable_ocr: Optional[bool] = None,
    ) -> ExtractionResult:
        """Baixa temporariamente e extrai o conteúdo de um único documento, garantindo remoção do arquivo."""
        file_id = file_item.get("file_id") or file_item.get("id", "")
        name = file_item.get("name", "sem_nome")
        mime_type = file_item.get("mime_type") or file_item.get("mimeType", "")
        modified_time = file_item.get("modified_time") or file_item.get("modifiedTime")
        folder_path = file_item.get("folder_path", "/")
        web_view_link = file_item.get("web_view_link") or file_item.get("webViewLink")
        use_ocr = self.enable_ocr if enable_ocr is None else enable_ocr

        extractor = get_extractor_for_mime_type(mime_type)
        if not extractor or mime_type not in SUPPORTED_MIME_TYPES:
            return ExtractionResult(
                file_id=file_id,
                name=name,
                mime_type=mime_type,
                modified_time=modified_time,
                folder_path=folder_path,
                web_view_link=web_view_link,
                status="ignored",
                error_message="Formato documental não suportado nesta etapa.",
            )

        # Determina a extensão do arquivo a partir do nome ou mime_type
        ext = os.path.splitext(name)[1].lower()
        if not ext:
            mime_to_ext = {
                "application/pdf": ".pdf",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
                "application/vnd.ms-excel.sheet.macroenabled.12": ".xlsm",
                "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
            }
            ext = mime_to_ext.get(mime_type, "")

        # Download para arquivo temporário seguro
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_file_path = os.path.join(tmp_dir, f"{file_id}{ext}")
            try:
                self.download_file_to_temp(file_id, temp_file_path)
            except HttpError as http_err:
                error_code = getattr(http_err.resp, "status", None)
                return ExtractionResult(
                    file_id=file_id,
                    name=name,
                    mime_type=mime_type,
                    modified_time=modified_time,
                    folder_path=folder_path,
                    web_view_link=web_view_link,
                    status="failed",
                    error_message=f"Erro HTTP {error_code} durante o download no Drive.",
                )
            except Exception as exc:
                return ExtractionResult(
                    file_id=file_id,
                    name=name,
                    mime_type=mime_type,
                    modified_time=modified_time,
                    folder_path=folder_path,
                    web_view_link=web_view_link,
                    status="failed",
                    error_message=f"Falha ao baixar arquivo: {type(exc).__name__}",
                )

            # Extração de conteúdo
            try:
                sections, status = extractor.extract(temp_file_path)
                total_chars = sum(len(s.text) for s in sections)
                extractor_name = type(extractor).__name__
                ocr_applied = False
                avg_conf = None

                # Se o arquivo não possui texto nativo e requer OCR
                if status == "needs_ocr" and use_ocr:
                    if self.ocr_service is None:
                        self.ocr_service = OcrService()

                    try:
                        if mime_type == "application/pdf":
                            sections, status, avg_conf = self.ocr_service.process_pdf_scanned(temp_file_path)
                            ocr_applied = True
                            extractor_name = "OcrPdfExtractor"
                        elif mime_type == "application/vnd.openxmlformats-officedocument.presentationml.presentation":
                            sections, status, avg_conf = self.ocr_service.process_pptx_images(temp_file_path)
                            ocr_applied = True
                            extractor_name = "OcrPptxExtractor"

                        total_chars = sum(len(s.text) for s in sections)
                    except TesseractNotInstalledError as t_err:
                        return ExtractionResult(
                            file_id=file_id,
                            name=name,
                            mime_type=mime_type,
                            modified_time=modified_time,
                            folder_path=folder_path,
                            web_view_link=web_view_link,
                            status="failed",
                            extractor=extractor_name,
                            error_message=str(t_err),
                        )

                return ExtractionResult(
                    file_id=file_id,
                    name=name,
                    mime_type=mime_type,
                    modified_time=modified_time,
                    folder_path=folder_path,
                    web_view_link=web_view_link,
                    status=status,
                    total_characters=total_chars,
                    sections_count=len(sections),
                    sections=sections,
                    extractor=extractor_name,
                    ocr_applied=ocr_applied,
                    average_confidence=avg_conf,
                )
            except Exception as exc:
                return ExtractionResult(
                    file_id=file_id,
                    name=name,
                    mime_type=mime_type,
                    modified_time=modified_time,
                    folder_path=folder_path,
                    web_view_link=web_view_link,
                    status="failed",
                    extractor=type(extractor).__name__,
                    error_message=f"Falha ao extrair conteúdo do documento: {type(exc).__name__}: {str(exc)}",
                )
            finally:
                # Garante que o arquivo temporário é removido mesmo antes da saída do contexto
                if os.path.exists(temp_file_path):
                    try:
                        os.remove(temp_file_path)
                    except Exception:
                        pass

    def process_batch(
        self,
        files: List[Dict[str, Any]],
        max_files: Optional[int] = None,
    ) -> ExtractionBatchReport:
        """Processa um lote de arquivos, extraindo conteúdo e gerando estatísticas consolidadas."""
        start_time = time.time()
        timestamp = datetime.now(timezone.utc).isoformat()

        total_found = len(files)
        # Filtra lote limitado a max_files
        batch = files[:max_files] if max_files is not None and max_files > 0 else files

        results: List[ExtractionResult] = []
        mime_counter: Counter = Counter()

        extracted_count = 0
        needs_ocr_count = 0
        ocr_empty_count = 0
        ocr_applied_count = 0
        ignored_count = 0
        failed_count = 0

        for idx, file_item in enumerate(batch, start=1):
            name = file_item.get("name", "sem_nome")
            mime = file_item.get("mime_type") or file_item.get("mimeType", "")
            print(f"[{idx}/{len(batch)}] Processando: {name} (MIME: {mime})...")
            res = self.process_document(file_item)
            results.append(res)
            mime_counter[res.mime_type] += 1
            ocr_flag = f" | OCR: {res.average_confidence}%" if res.ocr_applied else ""
            print(
                f"       -> Status: {res.status} | Extrator: {res.extractor}{ocr_flag} | "
                f"Seções: {res.sections_count} | Caracteres: {res.total_characters}"
            )

            if res.status == "extracted":
                extracted_count += 1
            elif res.status == "needs_ocr":
                needs_ocr_count += 1
            elif res.status == "ocr_empty":
                ocr_empty_count += 1
            elif res.status == "ignored":
                ignored_count += 1
            elif res.status == "failed":
                failed_count += 1

            if res.ocr_applied:
                ocr_applied_count += 1

        execution_time = round(time.time() - start_time, 3)

        return ExtractionBatchReport(
            timestamp=timestamp,
            execution_time_seconds=execution_time,
            total_found=total_found,
            total_processed=len(batch),
            total_extracted=extracted_count,
            total_needs_ocr=needs_ocr_count,
            total_ocr_empty=ocr_empty_count,
            total_ocr_applied=ocr_applied_count,
            total_ignored=ignored_count,
            total_failed=failed_count,
            processed_mime_types=dict(mime_counter),
            results=results,
        )


def run_extraction_cli(argv: Optional[List[str]] = None) -> int:
    """CLI para execução da extração de documentos."""
    parser = argparse.ArgumentParser(
        description="Extração inicial de conteúdo dos formatos suportados no Google Drive."
    )
    parser.add_argument(
        "--max-files",
        type=int,
        default=10,
        help="Limite máximo de arquivos para extração no lote de amostra (padrão: 10).",
    )
    parser.add_argument(
        "--file-ids",
        type=str,
        default=None,
        help="Lista de IDs de arquivos separados por vírgula para processar especificamente.",
    )
    parser.add_argument(
        "--enable-ocr",
        action="store_true",
        default=False,
        help="Habilita OCR local em português (por) para arquivos marcados como needs_ocr.",
    )
    parser.add_argument(
        "--ocr-only",
        action="store_true",
        default=False,
        help="Filtra e executa o processamento apenas para arquivos que necessitam de OCR.",
    )
    parser.add_argument(
        "--inventory-report",
        type=str,
        default="reports/drive_inventory.json",
        help="Caminho do relatório de inventário gerado previamente.",
    )
    parser.add_argument(
        "--output-file",
        type=str,
        default="reports/extraction_sample.json",
        help="Caminho do relatório de extração JSON a ser gerado.",
    )
    parser.add_argument(
        "--credentials-path",
        type=str,
        default=None,
        help="Caminho da credencial da conta de serviço Google Cloud.",
    )

    args = parser.parse_args(argv)

    if not os.path.exists(args.inventory_report):
        print(
            f"ERRO: Relatório de inventário não encontrado em: {args.inventory_report}",
            file=sys.stderr,
        )
        return 1

    try:
        with open(args.inventory_report, "r", encoding="utf-8") as f:
            inv_data = json.load(f)
    except Exception as exc:
        print(f"ERRO ao ler inventário: {exc}", file=sys.stderr)
        return 1

    files_list = inv_data.get("files", [])
    if not files_list:
        print("AVISO: Nenhum arquivo encontrado no relatório de inventário.", file=sys.stderr)
        return 1

    enable_ocr = args.enable_ocr or args.ocr_only

    # Filtra arquivos específicos por ID ou seleciona lote suportado
    if args.file_ids:
        requested_ids = [fid.strip() for fid in args.file_ids.split(",") if fid.strip()]
        files_by_id = {f.get("file_id") or f.get("id"): f for f in files_list}
        target_files = []
        for fid in requested_ids:
            if fid in files_by_id:
                target_files.append(files_by_id[fid])
            else:
                print(f"AVISO: Arquivo com ID {fid} não encontrado no inventário.", file=sys.stderr)
    elif args.ocr_only:
        # Filtra documentos PDF e PPTX suportados
        target_files = [
            f for f in files_list
            if f.get("status") in ("supported", "needs_ocr")
            and f.get("mime_type") in (
                "application/pdf",
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        ][: args.max_files]
    else:
        supported_files = [f for f in files_list if f.get("status") == "supported"]
        target_files = supported_files[: args.max_files]

    print("=" * 70)
    print("INICIANDO EXTRAÇÃO DE CONTEÚDO DOCUMENTAL (DOCX, PDF, XLSX, PPTX)")
    if enable_ocr:
        print("MODO OCR ATIVADO: Idioma Português do Brasil (por)")
    print("=" * 70)
    print(f"- Total de arquivos no inventário: {len(files_list)}")
    print(f"- Lote selecionado para extração: {len(target_files)} arquivos")
    print(f"- Destino do relatório:           {args.output_file}")
    print("-" * 70)

    manager = ContentExtractionManager(
        credentials_path=args.credentials_path,
        enable_ocr=enable_ocr,
    )
    report = manager.process_batch(
        target_files,
        max_files=len(target_files) if args.file_ids else args.max_files,
    )

    # Salva relatório JSON em pasta externa
    os.makedirs(os.path.dirname(os.path.abspath(args.output_file)), exist_ok=True)
    with open(args.output_file, "w", encoding="utf-8") as f:
        json.dump(report.model_dump(), f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 70)
    print("RELATÓRIO DE EXTRAÇÃO CONCLUÍDO")
    print("=" * 70)
    print(f"- Encontrados no inventário: {report.total_found}")
    print(f"- Processados no lote:       {report.total_processed}")
    print(f"- Conteúdo extraído:         {report.total_extracted}")
    print(f"- Marcados como needs_ocr:   {report.total_needs_ocr}")
    print(f"- Marcados como ocr_empty:   {report.total_ocr_empty}")
    print(f"- Processados com OCR:       {report.total_ocr_applied}")
    print(f"- Ignorados:                 {report.total_ignored}")
    print(f"- Falhas:                    {report.total_failed}")
    print(f"- Tempo de execução:         {report.execution_time_seconds}s")
    print(f"- Tipos MIME processados:    {report.processed_mime_types}")
    print(f"- Relatório gravado em:      {args.output_file}")
    print("=" * 70)

    return 0


if __name__ == "__main__":
    sys.exit(run_extraction_cli())
