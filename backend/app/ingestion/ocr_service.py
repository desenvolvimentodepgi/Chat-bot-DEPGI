"""Módulo de OCR local para extração de texto em documentos digitalizados e imagens.

Utiliza Tesseract OCR com idioma português (por), Pillow para manipulação
de imagens e PyMuPDF para renderização de páginas de documentos PDF.
"""

import io
import os
import tempfile
from typing import Any, List, Optional, Tuple

import pymupdf
import pptx
from PIL import Image
from pptx.enum.shapes import MSO_SHAPE_TYPE
import pytesseract

from app.ingestion.extractors import DocumentSection

DEFAULT_OCR_LANGUAGE = "por"


class TesseractNotInstalledError(RuntimeError):
    """Exceção levantada quando o executável do Tesseract OCR não está disponível no sistema."""
    pass


class OcrService:
    """Serviço de OCR local configurado para português do Brasil (por)."""

    def __init__(self, language: str = DEFAULT_OCR_LANGUAGE) -> None:
        self.language = language

    @staticmethod
    def is_available() -> bool:
        """Verifica se o Tesseract OCR está instalado e acessível no ambiente."""
        try:
            pytesseract.get_tesseract_version()
            return True
        except (pytesseract.TesseractNotFoundError, FileNotFoundError, Exception):
            return False

    def extract_text_from_image(self, image: Image.Image) -> Tuple[str, Optional[float]]:
        """Extrai texto e pontuação média de confiança de uma imagem PIL.

        Retorna:
            (texto_limpo, confianca_media_ou_none)
        """
        try:
            # Executa OCR em português
            text = pytesseract.image_to_string(image, lang=self.language)
            cleaned_text = text.strip()

            # Extrai dados de confiança de palavras
            data = pytesseract.image_to_data(
                image,
                lang=self.language,
                output_type=pytesseract.Output.DICT,
            )
            confidences = [
                float(c)
                for c in data.get("conf", [])
                if c is not None and str(c).strip() != "" and float(c) >= 0
            ]
            avg_confidence = (
                round(sum(confidences) / len(confidences), 2)
                if confidences
                else None
            )

            return cleaned_text, avg_confidence
        except pytesseract.TesseractNotFoundError as exc:
            raise TesseractNotInstalledError(
                "Tesseract OCR não encontrado. Certifique-se de instalar tesseract-ocr e tesseract-ocr-por."
            ) from exc

    def process_pdf_scanned(
        self,
        pdf_path: str,
        dpi: int = 150,
    ) -> Tuple[List[DocumentSection], str, Optional[float]]:
        """Renderiza cada página do PDF como imagem e aplica OCR em português.

        Retorna:
            (sections, status, average_confidence)
            status: 'extracted' se houver texto, 'ocr_empty' se nenhum texto for detectado.
        """
        sections: List[DocumentSection] = []
        all_confidences: List[float] = []
        total_text_len = 0

        with tempfile.TemporaryDirectory() as tmp_dir:
            try:
                doc = pymupdf.open(pdf_path)
                try:
                    for page_idx, page in enumerate(doc, start=1):
                        # Renderiza página com matriz de DPI adequada
                        pix = page.get_pixmap(dpi=dpi)
                        temp_img_path = os.path.join(tmp_dir, f"page_{page_idx}.png")
                        try:
                            pix.save(temp_img_path)
                            with Image.open(temp_img_path) as img:
                                page_text, page_conf = self.extract_text_from_image(img)
                        finally:
                            if os.path.exists(temp_img_path):
                                try:
                                    os.remove(temp_img_path)
                                except Exception:
                                    pass

                        if page_conf is not None:
                            all_confidences.append(page_conf)

                        total_text_len += len(page_text)
                        sections.append(
                            DocumentSection(
                                text=page_text,
                                page_number=page_idx,
                                method="ocr",
                                confidence=page_conf,
                                has_images=True,
                            )
                        )
                finally:
                    doc.close()
            except pytesseract.TesseractNotFoundError as exc:
                raise TesseractNotInstalledError("Tesseract OCR não encontrado.") from exc

        avg_conf = (
            round(sum(all_confidences) / len(all_confidences), 2)
            if all_confidences
            else None
        )
        status = "extracted" if total_text_len > 0 else "ocr_empty"
        return sections, status, avg_conf

    def process_pptx_images(
        self,
        pptx_path: str,
    ) -> Tuple[List[DocumentSection], str, Optional[float]]:
        """Extrai as imagens incorporadas em cada slide do PPTX e aplica OCR em português.

        Retorna:
            (sections, status, average_confidence)
            status: 'extracted' se houver texto, 'ocr_empty' se nenhum texto for detectado.
        """
        sections: List[DocumentSection] = []
        all_confidences: List[float] = []
        total_text_len = 0

        try:
            prs = pptx.Presentation(pptx_path)
        except Exception as exc:
            raise RuntimeError(f"Falha ao carregar apresentação PPTX para OCR: {exc}") from exc

        with tempfile.TemporaryDirectory() as tmp_dir:
            for slide_idx, slide in enumerate(prs.slides, start=1):
                slide_lines: List[str] = []
                slide_confidences: List[float] = []
                has_slide_images = False

                for shape_idx, shape in enumerate(slide.shapes, start=1):
                    # Verifica se o elemento contém imagem
                    shape_any: Any = shape
                    image_blob: Optional[bytes] = None

                    if getattr(shape_any, "shape_type", None) == MSO_SHAPE_TYPE.PICTURE:
                        if hasattr(shape_any, "image"):
                            image_blob = shape_any.image.blob
                    elif hasattr(shape_any, "image"):
                        image_blob = shape_any.image.blob

                    if image_blob:
                        has_slide_images = True
                        temp_img_path = os.path.join(
                            tmp_dir,
                            f"s{slide_idx}_sh{shape_idx}.png",
                        )
                        try:
                            with open(temp_img_path, "wb") as f_img:
                                f_img.write(image_blob)

                            with Image.open(temp_img_path) as img:
                                img_text, img_conf = self.extract_text_from_image(img)

                            if img_text:
                                slide_lines.append(img_text)
                            if img_conf is not None:
                                slide_confidences.append(img_conf)
                                all_confidences.append(img_conf)
                        except pytesseract.TesseractNotFoundError as exc:
                            raise TesseractNotInstalledError("Tesseract OCR não encontrado.") from exc
                        except Exception:
                            # Ignora erros em imagens corrompidas sem abortar o slide
                            pass
                        finally:
                            if os.path.exists(temp_img_path):
                                try:
                                    os.remove(temp_img_path)
                                except Exception:
                                    pass

                slide_text = "\n".join(slide_lines).strip()
                total_text_len += len(slide_text)

                slide_avg_conf = (
                    round(sum(slide_confidences) / len(slide_confidences), 2)
                    if slide_confidences
                    else None
                )

                sections.append(
                    DocumentSection(
                        text=slide_text,
                        slide_number=slide_idx,
                        method="ocr",
                        confidence=slide_avg_conf,
                        has_images=has_slide_images,
                    )
                )

        avg_conf = (
            round(sum(all_confidences) / len(all_confidences), 2)
            if all_confidences
            else None
        )
        status = "extracted" if total_text_len > 0 else "ocr_empty"
        return sections, status, avg_conf
