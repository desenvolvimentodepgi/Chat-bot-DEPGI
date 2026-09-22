"""Módulo com abstrações e implementações de extração de conteúdo para DOCX, PDF, XLSX e PPTX."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

import docx
import openpyxl
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
import pypdf
import re


class DocumentSection(BaseModel):
    """Representa um trecho ou seção lógica extraída de um documento com sua localização de origem."""

    text: str
    page_number: Optional[int] = None      # 1-indexado para PDF
    slide_number: Optional[int] = None     # 1-indexado para PPTX
    sheet_name: Optional[str] = None       # Nome da aba para XLSX
    is_tabular: bool = False               # Indicador se o conteúdo é tabular (linha a linha)
    has_images: bool = False               # Indicador de imagens para detecção de needs_ocr
    method: str = "native"                 # "native" ou "ocr"
    confidence: Optional[float] = None     # Média de confiança do OCR (0-100)


class ExtractionResult(BaseModel):
    """Resultado estruturado da extração de um documento."""

    file_id: str
    name: str
    mime_type: str
    modified_time: Optional[str] = None
    folder_path: str = "/"
    web_view_link: Optional[str] = None
    status: str = "extracted"              # "extracted", "needs_ocr", "ocr_empty", "ignored", "failed"
    total_characters: int = 0
    sections_count: int = 0
    sections: List[DocumentSection] = Field(default_factory=list)
    extractor: Optional[str] = None
    ocr_applied: bool = False
    average_confidence: Optional[float] = None
    error_message: Optional[str] = None


class BaseExtractor(ABC):
    """Interface abstrata para extração de conteúdo de documentos."""

    @abstractmethod
    def extract(self, file_path: str) -> Tuple[List[DocumentSection], str]:
        """Extrai o texto e seções do arquivo local.

        Retorna:
            (sections, status) onde status é 'extracted' ou 'needs_ocr'.
        """
        pass


class PdfExtractor(BaseExtractor):
    """Extrator de conteúdo textual para arquivos PDF nativos."""

    def extract(self, file_path: str) -> Tuple[List[DocumentSection], str]:
        sections: List[DocumentSection] = []
        total_text_len = 0
        reader = pypdf.PdfReader(file_path)
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception:
                pass

        for page_idx, page in enumerate(reader.pages, start=1):
            page_text = page.extract_text() or ""
            cleaned_text = page_text.strip()
            total_text_len += len(cleaned_text)

            has_images = False
            try:
                has_images = len(page.images) > 0
            except Exception:
                has_images = False

            sections.append(
                DocumentSection(
                    text=cleaned_text,
                    page_number=page_idx,
                    has_images=has_images,
                )
            )

        status = "extracted" if total_text_len > 0 else "needs_ocr"
        return sections, status


class DocxExtractor(BaseExtractor):
    """Extrator de conteúdo textual e tabelas para arquivos Word (DOCX)."""

    def extract(self, file_path: str) -> Tuple[List[DocumentSection], str]:
        sections: List[DocumentSection] = []
        doc = docx.Document(file_path)
        content_lines: List[str] = []

        # Preserva a ordem do conteúdo no corpo do documento
        for child in doc.element.body:
            tag = child.tag.split("}")[-1]
            if tag == "p":
                # Parágrafo
                p_text = child.text or ""
                # Concatena runs caso o XML contenha múltiplos nós
                full_p_text = "".join(node.text for node in child.iter() if node.tag.endswith("t") and node.text)
                text = full_p_text.strip() or p_text.strip()
                if text:
                    content_lines.append(text)
            elif tag == "tbl":
                # Tabela
                for row_elem in child.iterchildren():
                    if row_elem.tag.endswith("tr"):
                        row_cells = []
                        for cell_elem in row_elem.iterchildren():
                            if cell_elem.tag.endswith("tc"):
                                cell_text = "".join(
                                    node.text for node in cell_elem.iter() if node.tag.endswith("t") and node.text
                                ).strip()
                                row_cells.append(cell_text)
                        if any(row_cells):
                            content_lines.append(" | ".join(row_cells))

        full_text = "\n".join(content_lines).strip()
        if full_text:
            sections.append(DocumentSection(text=full_text))
            status = "extracted"
        else:
            status = "needs_ocr"

        return sections, status


class XlsxExtractor(BaseExtractor):
    """Extrator de planilhas Excel (XLSX / XLSM) preservando nome das abas e células."""

    def extract(self, file_path: str) -> Tuple[List[DocumentSection], str]:
        sections: List[DocumentSection] = []
        # data_only=True garante leitura de valores calculados sem execução de macros VBA
        wb = openpyxl.load_workbook(file_path, data_only=True, read_only=True)
        total_text_len = 0

        try:
            for sheet_name in wb.sheetnames:
                sheet = wb[sheet_name]
                if not hasattr(sheet, "iter_rows"):
                    continue
                
                # First pass: find header row
                max_cells = 0
                header_row_idx = 0
                all_rows = list(sheet.iter_rows(values_only=True))
                
                for idx, row in enumerate(all_rows):
                    if not row:
                        continue
                    non_empty_count = sum(1 for val in row if val is not None and str(val).strip())
                    if non_empty_count > max_cells:
                        max_cells = non_empty_count
                        header_row_idx = idx
                        
                if max_cells == 0:
                    continue
                    
                headers: List[str] = []
                for i, val in enumerate(all_rows[header_row_idx]):
                    clean_val = str(val).strip() if val is not None and str(val).strip() else f"COL_{i+1}"
                    headers.append(clean_val)
                    
                # Second pass: extract data
                sheet_records: List[str] = []
                current_record_lines: List[str] = []
                current_indicator: Optional[str] = None
                
                last_seen_context: Dict[int, str] = {}
                
                # Identify which column is INDICADOR
                indicador_col_idx = -1
                for i, h in enumerate(headers):
                    if "INDICADOR" in h.upper():
                        indicador_col_idx = i
                        break
                
                for idx, row in enumerate(all_rows):
                    if idx == header_row_idx:
                        continue
                        
                    # Check if row is completely empty
                    if not row or not any(val is not None and str(val).strip() for val in row):
                        continue
                        
                    # Data row
                    record_lines = []
                    row_indicator = ""
                    
                    for i, val in enumerate(row):
                        clean_val = str(val).strip() if val is not None else ""
                        header_name = headers[i] if i < len(headers) else f"COL_{i+1}"
                        
                        # Forward-fill empty values using previous rows
                        if not clean_val and i in last_seen_context:
                            clean_val = last_seen_context[i]
                        elif clean_val:
                            # We only forward-fill if it's likely a context column
                            if not re.search(r"(\d{4}-\d{2}-\d{2}|PER[IÍ]ODO|M[EÊ]S|JAN|FEV|MAR|ABR|MAI|JUN|JUL|AGO|SET|OUT|NOV|DEZ)", header_name, re.IGNORECASE):
                                last_seen_context[i] = clean_val
                                
                        if i == indicador_col_idx:
                            row_indicator = clean_val
                                
                        if clean_val:
                            record_lines.append(f"{header_name}: {clean_val}")
                            
                    if record_lines:
                        # Se mudou o indicador e já temos linhas acumuladas, fechamos o registro atual
                        if row_indicator != current_indicator and current_record_lines:
                            sheet_records.append("\n".join(current_record_lines))
                            current_record_lines = []
                            
                        current_indicator = row_indicator
                        
                        if current_record_lines:
                            current_record_lines.append("") # Linha em branco separando META e REAL do mesmo indicador
                        current_record_lines.extend(record_lines)
                        
                # Flush the last record
                if current_record_lines:
                    sheet_records.append("\n".join(current_record_lines))
                    
                if sheet_records:
                    sheet_text = "\n\n---\n\n".join(sheet_records)
                    total_text_len += len(sheet_text)
                    sections.append(
                        DocumentSection(
                            text=sheet_text,
                            sheet_name=sheet_name,
                            is_tabular=True,
                        )
                    )
        finally:
            wb.close()

        status = "extracted" if total_text_len > 0 else "needs_ocr"
        return sections, status


class PptxExtractor(BaseExtractor):
    """Extrator de apresentações PowerPoint (PPTX) preservando números de slide e detectando imagens."""

    def extract(self, file_path: str) -> Tuple[List[DocumentSection], str]:
        sections: List[DocumentSection] = []
        prs = Presentation(file_path)
        total_text_len = 0
        has_any_images = False

        for slide_idx, slide in enumerate(prs.slides, start=1):
            slide_lines: List[str] = []
            slide_has_images = False

            for shape_item in slide.shapes:
                shape: Any = shape_item
                # Detecta imagem incorporada
                if getattr(shape, "shape_type", None) == MSO_SHAPE_TYPE.PICTURE:
                    slide_has_images = True
                    has_any_images = True

                # Extrai texto de caixas de texto e formas
                if getattr(shape, "has_text_frame", False):
                    text = str(getattr(shape, "text", "")).strip()
                    if text:
                        slide_lines.append(text)

                # Extrai texto de tabelas no slide
                if getattr(shape, "has_table", False):
                    table = getattr(shape, "table", None)
                    if table:
                        for row in table.rows:
                            row_cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                            if row_cells:
                                slide_lines.append(" | ".join(row_cells))

            slide_text = "\n".join(slide_lines).strip()
            total_text_len += len(slide_text)

            if slide_text or slide_has_images:
                sections.append(
                    DocumentSection(
                        text=slide_text,
                        slide_number=slide_idx,
                        has_images=slide_has_images,
                    )
                )

        if total_text_len > 0:
            status = "extracted"
        elif has_any_images:
            status = "needs_ocr"
        else:
            status = "needs_ocr"

        return sections, status


# Mapeamento oficial de MIME types suportados para seus respectivos extratores
EXTRACTOR_REGISTRY: Dict[str, BaseExtractor] = {
    # PDF
    "application/pdf": PdfExtractor(),
    # DOCX / DOC
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": DocxExtractor(),
    "application/msword": DocxExtractor(),
    # XLSX / XLS / XLSM
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": XlsxExtractor(),
    "application/vnd.ms-excel": XlsxExtractor(),
    "application/vnd.ms-excel.sheet.macroenabled.12": XlsxExtractor(),
    # PPTX / PPT
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": PptxExtractor(),
    "application/vnd.ms-powerpoint": PptxExtractor(),
}


def get_extractor_for_mime_type(mime_type: str) -> Optional[BaseExtractor]:
    """Retorna a instância do extrator apropriado para o MIME type ou None se não suportado."""
    return EXTRACTOR_REGISTRY.get(mime_type)
