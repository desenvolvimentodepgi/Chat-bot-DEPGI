"""Módulo de fragmentação determinística de documentos (chunking) para pipeline RAG.

Implementa divisão com overlap configurável (500-800 tokens, overlap 50-100 tokens)
e preservação integral de metadados de rastreabilidade (página, slide, aba, links, método e confiança).
"""

import math
import re
from typing import List, Optional
from pydantic import BaseModel, Field

from app.ingestion.extractors import DocumentSection, ExtractionResult


class DocumentChunk(BaseModel):
    """Representa um fragmento documental com metadados de rastreabilidade e vetorização."""

    chunk_index: int
    content: str
    token_count: int
    page_number: Optional[int] = None
    slide_number: Optional[int] = None
    sheet_name: Optional[str] = None
    method: str = "native"
    confidence: Optional[float] = None
    file_id: str
    file_name: str
    folder_path: str = "/"
    web_view_link: Optional[str] = None


def estimate_tokens(text: str) -> int:
    """Estimativa determinística de tokens para texto em português.
    
    Aproximação: 1 palavra ~ 1.3 tokens no vocabulário multilingual (XLM-RoBERTa/E5).
    """
    if not text or not text.strip():
        return 0
    words = text.split()
    return max(1, math.ceil(len(words) * 1.3))


class DocumentChunker:
    """Gerenciador determinístico de particionamento textual com overlap."""

    def __init__(
        self,
        target_chunk_size: int = 600,
        chunk_overlap: int = 80,
        min_chunk_length: int = 20,
    ) -> None:
        """Inicializa o chunker com limites de tamanho e sobreposição em tokens."""
        if chunk_overlap >= target_chunk_size:
            raise ValueError("chunk_overlap deve ser menor que target_chunk_size.")
        self.target_chunk_size = target_chunk_size
        self.chunk_overlap = chunk_overlap
        self.min_chunk_length = min_chunk_length

    def chunk_section(
        self,
        section: DocumentSection,
        file_id: str,
        file_name: str,
        folder_path: str,
        web_view_link: Optional[str],
        start_chunk_index: int = 0,
    ) -> List[DocumentChunk]:
        """Divide uma seção em um ou mais chunks preservando os metadados da seção."""
        clean_text = section.text.strip()
        if not clean_text or len(clean_text) < self.min_chunk_length:
            return []

        # Redireciona para o particionamento tabular especializado
        if getattr(section, "is_tabular", False):
            return self._chunk_tabular(
                section, file_id, file_name, folder_path, web_view_link, start_chunk_index
            )

        section_tokens = estimate_tokens(clean_text)

        # Se o conteúdo da seção já couber no tamanho alvo, emite chunk único
        if section_tokens <= self.target_chunk_size:
            chunk = DocumentChunk(
                chunk_index=start_chunk_index,
                content=clean_text,
                token_count=section_tokens,
                page_number=section.page_number,
                slide_number=section.slide_number,
                sheet_name=section.sheet_name,
                method=section.method,
                confidence=section.confidence,
                file_id=file_id,
                file_name=file_name,
                folder_path=folder_path,
                web_view_link=web_view_link,
            )
            return [chunk]

        # Divisão por parágrafos preservando quebras naturais
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", clean_text) if p.strip()]
        if not paragraphs:
            paragraphs = [clean_text]

        # Fragmentação com janela deslizante de palavras
        words: List[str] = []
        for p in paragraphs:
            words.extend(p.split())

        # Converte tokens em palavras estimadas: 1 token ~ 0.77 palavras
        target_words = max(10, int(self.target_chunk_size / 1.3))
        overlap_words = max(2, int(self.chunk_overlap / 1.3))
        step_words = max(1, target_words - overlap_words)

        chunks: List[DocumentChunk] = []
        curr_chunk_idx = start_chunk_index
        word_start = 0

        while word_start < len(words):
            word_end = min(len(words), word_start + target_words)
            chunk_words = words[word_start:word_end]
            chunk_text = " ".join(chunk_words).strip()

            if chunk_text and len(chunk_text) >= self.min_chunk_length:
                chunks.append(
                    DocumentChunk(
                        chunk_index=curr_chunk_idx,
                        content=chunk_text,
                        token_count=estimate_tokens(chunk_text),
                        page_number=section.page_number,
                        slide_number=section.slide_number,
                        sheet_name=section.sheet_name,
                        method=section.method,
                        confidence=section.confidence,
                        file_id=file_id,
                        file_name=file_name,
                        folder_path=folder_path,
                        web_view_link=web_view_link,
                    )
                )
                curr_chunk_idx += 1

            if word_end >= len(words):
                break
            word_start += step_words

        return chunks

    def _chunk_tabular(
        self,
        section: DocumentSection,
        file_id: str,
        file_name: str,
        folder_path: str,
        web_view_link: Optional[str],
        start_chunk_index: int = 0,
    ) -> List[DocumentChunk]:
        """Estratégia de particionamento especializada para tabelas e planilhas com semântica."""
        # Cada registro (linha original do Excel) já vem serializado pela XlsxExtractor,
        # separado por \n\n---\n\n
        records = section.text.split("\n\n---\n\n")
        if not records:
            return []

        chunks: List[DocumentChunk] = []
        curr_chunk_idx = start_chunk_index
        
        prefix = f"Arquivo: {file_name}\n"
        if section.sheet_name:
            prefix += f"Aba: {section.sheet_name}\n"
        prefix += "Registros:\n\n"
        
        for record in records:
            clean_record = record.strip()
            if not clean_record:
                continue
                
            # Garante que NUNCA agrupe indicadores distintos no mesmo chunk. 
            # Um registro lógico do extractor (que já agrupou META+REAL) = um chunk isolado.
            chunk_text = prefix + clean_record
            
            chunks.append(
                DocumentChunk(
                    chunk_index=curr_chunk_idx,
                    content=chunk_text,
                    token_count=estimate_tokens(chunk_text),
                    page_number=section.page_number,
                    slide_number=section.slide_number,
                    sheet_name=section.sheet_name,
                    method=section.method,
                    confidence=section.confidence,
                    file_id=file_id,
                    file_name=file_name,
                    folder_path=folder_path,
                    web_view_link=web_view_link,
                )
            )
            curr_chunk_idx += 1
            
        return chunks

    def chunk_document(self, result: ExtractionResult) -> List[DocumentChunk]:
        """Processa todas as seções de um ExtractionResult gerando chunks determinísticos.
        
        Seções com texto vazio são ignoradas com segurança.
        """
        all_chunks: List[DocumentChunk] = []
        current_index = 0

        for section in result.sections:
            section_chunks = self.chunk_section(
                section=section,
                file_id=result.file_id,
                file_name=result.name,
                folder_path=result.folder_path,
                web_view_link=result.web_view_link,
                start_chunk_index=current_index,
            )
            all_chunks.extend(section_chunks)
            current_index += len(section_chunks)

        return all_chunks
