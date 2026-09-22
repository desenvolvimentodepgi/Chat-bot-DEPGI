"""Testes unitários para OCR local em português do Brasil (por)."""

import io
import os
from unittest.mock import MagicMock, patch
import pymupdf
from PIL import Image, ImageDraw
import pptx
from pptx.util import Inches
import pytest
import pytesseract

from app.ingestion.content_extractor import ContentExtractionManager
from app.ingestion.ocr_service import (
    DEFAULT_OCR_LANGUAGE,
    OcrService,
    TesseractNotInstalledError,
)


def create_sample_image(text: str = "EMSERH - Saúde e Qualidade") -> bytes:
    """Cria uma imagem PNG em memória com texto desenhado."""
    img = Image.new("RGB", (300, 100), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((10, 40), text, fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_ocr_image_extraction():
    """Testa extração de texto e confiança a partir de uma imagem PIL."""
    service = OcrService(language="por")
    img = Image.new("RGB", (200, 50), color=(255, 255, 255))

    with patch("pytesseract.image_to_string", return_value="Planejamento e Gestão DEPGI") as mock_str, \
         patch("pytesseract.image_to_data", return_value={"conf": ["95", "90", "-1", "85"]}) as mock_data:
        text, conf = service.extract_text_from_image(img)

        assert text == "Planejamento e Gestão DEPGI"
        assert conf == 90.0  # (95 + 90 + 85) / 3 = 90.0
        mock_str.assert_called_once_with(img, lang="por")
        mock_data.assert_called_once()


def test_ocr_pt_br_language_parameter():
    """Garante que o parâmetro de idioma padrão utilizado é estritamente 'por' (pt-BR)."""
    service = OcrService()
    assert service.language == "por"
    assert DEFAULT_OCR_LANGUAGE == "por"

    img = Image.new("RGB", (100, 50), color=(255, 255, 255))
    with patch("pytesseract.image_to_string", return_value="Texto") as mock_str, \
         patch("pytesseract.image_to_data", return_value={"conf": ["80"]}):
        service.extract_text_from_image(img)
        assert mock_str.call_args[1]["lang"] == "por"


def test_scanned_pdf_ocr(tmp_path):
    """Testa OCR em PDF digitalizado preservando o page_number e método 'ocr'."""
    pdf_path = tmp_path / "scanned_document.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=100)
    img_bytes = create_sample_image("Procedimento Operacional Padrão EMSERH")
    page.insert_image(pymupdf.Rect(0, 0, 300, 100), stream=img_bytes)
    doc.save(str(pdf_path))
    doc.close()

    service = OcrService(language="por")
    with patch.object(service, "extract_text_from_image", return_value=("Procedimento Operacional Padrão", 92.5)):
        sections, status, avg_conf = service.process_pdf_scanned(str(pdf_path))

    assert status == "extracted"
    assert len(sections) == 1
    assert sections[0].page_number == 1
    assert sections[0].method == "ocr"
    assert sections[0].text == "Procedimento Operacional Padrão"
    assert sections[0].confidence == 92.5
    assert avg_conf == 92.5


def test_image_only_pptx_ocr(tmp_path):
    """Testa OCR em apresentação PPTX somente-imagem preservando slide_number e método 'ocr'."""
    pptx_path = tmp_path / "slides_imagem.pptx"
    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    img_bytes = create_sample_image("Missão Institucional EMSERH")
    img_buf = io.BytesIO(img_bytes)
    slide.shapes.add_picture(
        img_buf,
        Inches(0),
        Inches(0),
    )
    prs.save(str(pptx_path))

    service = OcrService(language="por")
    with patch.object(service, "extract_text_from_image", return_value=("Missão Institucional EMSERH", 88.0)):
        sections, status, avg_conf = service.process_pptx_images(str(pptx_path))

    assert status == "extracted"
    assert len(sections) == 1
    assert sections[0].slide_number == 1
    assert sections[0].method == "ocr"
    assert sections[0].text == "Missão Institucional EMSERH"
    assert sections[0].confidence == 88.0
    assert avg_conf == 88.0


def test_ocr_empty_text(tmp_path):
    """Testa marcação de status como 'ocr_empty' quando o OCR não localiza texto na imagem/página."""
    pdf_path = tmp_path / "imagem_sem_texto.pdf"
    doc = pymupdf.open()
    doc.new_page(width=200, height=200)
    doc.save(str(pdf_path))
    doc.close()

    service = OcrService(language="por")
    with patch.object(service, "extract_text_from_image", return_value=("", None)):
        sections, status, avg_conf = service.process_pdf_scanned(str(pdf_path))

    assert status == "ocr_empty"
    assert len(sections) == 1
    assert sections[0].text == ""
    assert avg_conf is None


def test_missing_tesseract_executable_handling():
    """Garante que ausência do executável Tesseract é tratada com erro explícito sem quebrar o fluxo."""
    service = OcrService(language="por")
    img = Image.new("RGB", (50, 50))

    with patch("pytesseract.image_to_string", side_effect=pytesseract.TesseractNotFoundError()):
        with pytest.raises(TesseractNotInstalledError) as exc_info:
            service.extract_text_from_image(img)
        assert "Tesseract OCR não encontrado" in str(exc_info.value)

    # Testa integração via ContentExtractionManager
    manager = ContentExtractionManager(enable_ocr=True, ocr_service=service)
    manager.download_file_to_temp = MagicMock()

    with patch("app.ingestion.extractors.PdfExtractor.extract", return_value=([], "needs_ocr")), \
         patch.object(service, "process_pdf_scanned", side_effect=TesseractNotInstalledError("Tesseract ausente")):
        item = {
            "file_id": "pdf_test_id",
            "name": "manual_escaneado.pdf",
            "mime_type": "application/pdf",
        }
        res = manager.process_document(item)
        assert res.status == "failed"
        assert "Tesseract ausente" in str(res.error_message)


def test_ocr_temporary_file_removal(tmp_path):
    """Garante que todos os arquivos temporários gerados durante o OCR são removidos no bloco finally."""
    service = OcrService(language="por")
    pdf_path = tmp_path / "doc_limpeza.pdf"
    doc = pymupdf.open()
    doc.new_page(width=100, height=100)
    doc.save(str(pdf_path))
    doc.close()

    removed_paths = []
    real_remove = os.remove

    def tracking_remove(path):
        removed_paths.append(str(path))
        return real_remove(path)

    with patch("os.remove", side_effect=tracking_remove):
        with patch.object(service, "extract_text_from_image", return_value=("Texto OK", 95.0)):
            service.process_pdf_scanned(str(pdf_path))

    assert len(removed_paths) >= 1
    assert any("page_1.png" in p for p in removed_paths)
