"""Testes unitários para extração de conteúdo dos formatos DOCX, PDF, XLSX e PPTX."""

import io
import os
from unittest.mock import MagicMock
import httplib2
import openpyxl
import pptx
import pypdf
from typing import Any
from docx import Document
from googleapiclient.errors import HttpError

from app.ingestion.content_extractor import ContentExtractionManager
from app.ingestion.extractors import (
    DocxExtractor,
    PdfExtractor,
    PptxExtractor,
    XlsxExtractor,
)


def test_docx_extraction(tmp_path):
    """Testa extração de parágrafos e tabelas de arquivos DOCX preservando a ordem."""
    doc_path = tmp_path / "documento_teste.docx"
    doc = Document()
    doc.add_paragraph("Normativa Interna EMSERH Nº 01/2026")
    doc.add_paragraph("Dispõe sobre os procedimentos operacionais padrão.")

    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Item"
    table.cell(0, 1).text = "Descrição"
    table.cell(1, 0).text = "01"
    table.cell(1, 1).text = "Relatório mensal de atividades"
    doc.save(str(doc_path))

    extractor = DocxExtractor()
    sections, status = extractor.extract(str(doc_path))

    assert status == "extracted"
    assert len(sections) == 1
    text = sections[0].text
    assert "Normativa Interna EMSERH" in text
    assert "Dispõe sobre os procedimentos" in text
    assert "Item | Descrição" in text
    assert "01 | Relatório mensal" in text


def test_pdf_with_text_extraction(tmp_path):
    """Testa extração de texto nativo de documento PDF preservando página de origem."""
    pdf_path = tmp_path / "pdf_com_texto.pdf"
    raw_pdf = b"""%PDF-1.4
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R] /Count 1 >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>
endobj
4 0 obj
<< /Length 48 >>
stream
BT
/F1 24 Tf
100 700 Td
(Diretrizes Institucionais EMSERH) Tj
ET
endstream
endobj
5 0 obj
<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>
endobj
xref
0 6
0000000000 65535 f 
0000000009 00000 n 
0000000058 00000 n 
0000000115 00000 n 
0000000244 00000 n 
0000000342 00000 n 
trailer
<< /Size 6 /Root 1 0 R >>
startxref
419
%%EOF"""
    pdf_path.write_bytes(raw_pdf)

    extractor = PdfExtractor()
    sections, status = extractor.extract(str(pdf_path))

    assert status == "extracted"
    assert len(sections) == 1
    assert sections[0].page_number == 1
    assert "Diretrizes Institucionais EMSERH" in sections[0].text


def test_pdf_without_text_extraction_needs_ocr(tmp_path):
    """Testa identificação de PDF sem texto nativo (digitalizado/em branco) como needs_ocr."""
    pdf_path = tmp_path / "pdf_vazio.pdf"
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with open(pdf_path, "wb") as f:
        writer.write(f)

    extractor = PdfExtractor()
    sections, status = extractor.extract(str(pdf_path))

    assert status == "needs_ocr"
    assert len(sections) == 1
    assert sections[0].page_number == 1
    assert sections[0].text == ""


def test_xlsx_multiple_sheets_extraction(tmp_path):
    """Testa extração de planilha Excel com múltiplas abas preservando o nome das abas."""
    xlsx_path = tmp_path / "planilha_metas.xlsx"
    wb = openpyxl.Workbook()

    ws1: Any = wb.active
    assert ws1 is not None
    ws1.title = "Metas 2026"
    ws1.append(["Indicador", "Meta Anual", "Realizado"])
    ws1.append(["Atendimentos", 12000, 12500])

    ws2: Any = wb.create_sheet("Diretoria")
    ws2.append(["Diretor", "Cargo"])
    ws2.append(["Dr. Carlos", "Diretor Presidente"])

    wb.save(str(xlsx_path))
    wb.close()

    extractor = XlsxExtractor()
    sections, status = extractor.extract(str(xlsx_path))

    assert status == "extracted"
    assert len(sections) == 2

    assert sections[0].sheet_name == "Metas 2026"
    assert "Indicador: Atendimentos" in sections[0].text
    assert "Meta Anual: 12000" in sections[0].text

    assert sections[1].sheet_name == "Diretoria"
    assert "Diretor: Dr. Carlos" in sections[1].text


def test_pptx_with_text_extraction(tmp_path):
    """Testa extração de apresentação PowerPoint preservando o número do slide."""
    pptx_path = tmp_path / "apresentacao.pptx"
    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    title_shape: Any = slide.shapes.title
    if title_shape:
        title_shape.text = "Missão e Valores EMSERH"
    ph: Any = slide.placeholders[1]
    ph.text = "Excelência em saúde pública no Maranhão."
    prs.save(str(pptx_path))

    extractor = PptxExtractor()
    sections, status = extractor.extract(str(pptx_path))

    assert status == "extracted"
    assert len(sections) == 1
    assert sections[0].slide_number == 1
    assert "Missão e Valores EMSERH" in sections[0].text
    assert "Excelência em saúde pública" in sections[0].text


def test_download_failure_handling():
    """Testa tratamento gracioso de falha de download no Google Drive sem interromper execução."""
    manager = ContentExtractionManager()

    # Simula erro HTTP 404 durante download
    resp = httplib2.Response({"status": 404})
    err = HttpError(resp, b"File not found on Drive")
    manager.download_file_to_temp = MagicMock(side_effect=err)

    item = {
        "file_id": "id_inexistente",
        "name": "manual.pdf",
        "mime_type": "application/pdf",
        "folder_path": "/Normativas",
    }

    result = manager.process_document(item)

    assert result.status == "failed"
    assert "Erro HTTP 404" in str(result.error_message)
    assert result.file_id == "id_inexistente"


def test_temporary_file_removal_after_extraction(tmp_path):
    """Garante que qualquer arquivo temporário baixado é removido após a extração."""
    manager = ContentExtractionManager()
    created_temp_paths = []

    def mock_download(file_id: str, destination_path: str) -> None:
        created_temp_paths.append(destination_path)
        # Cria um arquivo DOCX válido no destino temporário
        doc = Document()
        doc.add_paragraph("Conteúdo temporário para teste.")
        doc.save(destination_path)

    setattr(manager, "download_file_to_temp", mock_download)

    item = {
        "file_id": "test_temp_id",
        "name": "teste_limpeza.docx",
        "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "folder_path": "/Temp",
    }

    result = manager.process_document(item)

    assert result.status == "extracted"
    assert len(created_temp_paths) == 1
    # Verifica que o arquivo temporário foi completamente excluído do disco
    assert not os.path.exists(created_temp_paths[0])


def test_unsupported_formats_marked_as_ignored():
    """Testa que formatos intencionalmente não implementados (XLSB, BPM, JPEG) são marcados como ignored."""
    manager = ContentExtractionManager()
    manager.download_file_to_temp = MagicMock()

    unsupported_items = [
        {"file_id": "id_xlsb", "name": "dados.xlsb", "mime_type": "application/vnd.ms-excel.sheet.binary.macroenabled.12"},
        {"file_id": "id_bpm", "name": "fluxo.bpm", "mime_type": "application/x-zip"},
        {"file_id": "id_jpg", "name": "foto.jpg", "mime_type": "image/jpeg"},
    ]

    for item in unsupported_items:
        res = manager.process_document(item)
        assert res.status == "ignored"
        assert res.sections_count == 0

    # Garante que download nunca foi chamado para formatos ignorados
    assert manager.download_file_to_temp.call_count == 0


def test_xlsm_extraction(tmp_path):
    """Testa extração de planilha Excel com macros ativadas (.xlsm) sem executar macros."""
    xlsm_path = tmp_path / "planilha_macros.xlsm"
    wb = openpyxl.Workbook()
    ws: Any = wb.active
    assert ws is not None
    ws.title = "Ficha Técnica"
    ws.append(["Parâmetro", "Valor"])
    ws.append(["Meta", 100])
    wb.save(str(xlsm_path))
    wb.close()

    extractor = XlsxExtractor()
    sections, status = extractor.extract(str(xlsm_path))

    assert status == "extracted"
    assert len(sections) == 1
    assert sections[0].sheet_name == "Ficha Técnica"
    assert "Parâmetro: Meta" in sections[0].text
    assert "Valor: 100" in sections[0].text


def test_pptx_needs_ocr_when_only_images(tmp_path):
    """Testa que apresentação com slides contendo apenas imagens é marcada como needs_ocr."""
    pptx_path = tmp_path / "slides_imagem.pptx"
    prs = pptx.Presentation()
    blank_slide_layout = prs.slide_layouts[6]  # layout em branco sem caixas de texto
    prs.slides.add_slide(blank_slide_layout)
    prs.save(str(pptx_path))

    extractor = PptxExtractor()
    sections, status = extractor.extract(str(pptx_path))

    assert status == "needs_ocr"


def test_run_extraction_cli_with_file_ids(tmp_path, monkeypatch):
    """Testa execução da CLI com a flag --file-ids para processar arquivos específicos."""
    import json
    from app.ingestion.content_extractor import run_extraction_cli

    inventory_file = tmp_path / "inventory.json"
    output_file = tmp_path / "sample.json"

    inventory_data = {
        "files": [
            {
                "file_id": "id_1",
                "name": "doc1.docx",
                "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "status": "supported",
            },
            {
                "file_id": "id_2",
                "name": "doc2.pdf",
                "mime_type": "application/pdf",
                "status": "supported",
            },
            {
                "file_id": "id_3",
                "name": "doc3.xlsx",
                "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "status": "supported",
            },
        ]
    }
    inventory_file.write_text(json.dumps(inventory_data), encoding="utf-8")

    mock_manager = MagicMock()
    mock_report = MagicMock()
    mock_report.model_dump.return_value = {"total_processed": 1}
    mock_report.total_found = 3
    mock_report.total_processed = 1
    mock_report.total_extracted = 1
    mock_report.total_needs_ocr = 0
    mock_report.total_ignored = 0
    mock_report.total_failed = 0
    mock_report.execution_time_seconds = 0.5
    mock_report.processed_mime_types = {}
    mock_manager.process_batch.return_value = mock_report

    monkeypatch.setattr(
        "app.ingestion.content_extractor.ContentExtractionManager",
        lambda **kwargs: mock_manager,
    )

    exit_code = run_extraction_cli([
        "--inventory-report", str(inventory_file),
        "--output-file", str(output_file),
        "--file-ids", "id_2",
    ])

    assert exit_code == 0
    assert output_file.exists()
    mock_manager.process_batch.assert_called_once()
    passed_files = mock_manager.process_batch.call_args[0][0]
    assert len(passed_files) == 1
    assert passed_files[0]["file_id"] == "id_2"


