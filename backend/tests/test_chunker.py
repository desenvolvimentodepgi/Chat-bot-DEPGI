"""Testes unitários para o particionamento determinístico de documentos (chunking)."""

import pytest

from app.ingestion.chunker import DocumentChunker, estimate_tokens
from app.ingestion.extractors import DocumentSection, ExtractionResult


def test_estimate_tokens():
    """Testa a função de estimativa determinística de tokens."""
    assert estimate_tokens("") == 0
    assert estimate_tokens("   ") == 0
    # 10 palavras -> ~13 tokens
    text = "uma duas tres quatro cinco seis sete oito nove dez"
    tokens = estimate_tokens(text)
    assert tokens >= 10
    assert tokens <= 15


def test_chunker_single_short_section():
    """Testa que seção menor que target_chunk_size resulta em exatamente 1 chunk."""
    chunker = DocumentChunker(target_chunk_size=500, chunk_overlap=50)
    section = DocumentSection(
        text="Normativa Institucional EMSERH para gestão de riscos operacionais.",
        page_number=3,
        method="native",
        confidence=None,
    )
    result = ExtractionResult(
        file_id="fid_123",
        name="normativa.pdf",
        mime_type="application/pdf",
        folder_path="/Diretrizes",
        web_view_link="https://drive.google.com/fid_123",
        sections=[section],
    )

    chunks = chunker.chunk_document(result)

    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.chunk_index == 0
    assert chunk.content == "Normativa Institucional EMSERH para gestão de riscos operacionais."
    assert chunk.page_number == 3
    assert chunk.slide_number is None
    assert chunk.sheet_name is None
    assert chunk.method == "native"
    assert chunk.file_id == "fid_123"
    assert chunk.file_name == "normativa.pdf"
    assert chunk.folder_path == "/Diretrizes"
    assert chunk.web_view_link == "https://drive.google.com/fid_123"


def test_chunker_large_text_with_overlap():
    """Testa que texto grande é fragmentado em múltiplos chunks preservando overlap."""
    # Chunk pequeno para forçar divisão rápida
    chunker = DocumentChunker(target_chunk_size=50, chunk_overlap=15)

    words = [f"palavra_{i}" for i in range(150)]
    long_text = " ".join(words)

    section = DocumentSection(
        text=long_text,
        slide_number=2,
        method="ocr",
        confidence=92.0,
    )
    result = ExtractionResult(
        file_id="fid_pptx",
        name="apresentacao.pptx",
        mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        folder_path="/",
        sections=[section],
    )

    chunks = chunker.chunk_document(result)

    assert len(chunks) > 1
    # Verifica índices contínuos
    for idx, c in enumerate(chunks):
        assert c.chunk_index == idx
        assert c.slide_number == 2
        assert c.method == "ocr"
        assert c.confidence == 92.0
        assert c.file_id == "fid_pptx"

    # Confirma que há overlap entre o chunk 0 e o chunk 1
    chunk_0_words = set(chunks[0].content.split())
    chunk_1_words = set(chunks[1].content.split())
    overlap = chunk_0_words.intersection(chunk_1_words)
    assert len(overlap) > 0


def test_chunker_skips_empty_sections():
    """Testa que seções vazias ou com apenas espaços em branco são ignoradas."""
    chunker = DocumentChunker()
    empty_sec_1 = DocumentSection(text="")
    empty_sec_2 = DocumentSection(text="   \n\t  ")
    valid_sec = DocumentSection(
        text="Procedimento Operacional Padrão DEPGI para compras e contratos públicos.",
        sheet_name="Planilha1",
    )

    result = ExtractionResult(
        file_id="fid_xlsx",
        name="planilha.xlsx",
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        sections=[empty_sec_1, empty_sec_2, valid_sec],
    )

    chunks = chunker.chunk_document(result)

    assert len(chunks) == 1
    assert chunks[0].sheet_name == "Planilha1"
    assert chunks[0].chunk_index == 0


def test_chunker_invalid_overlap_raises():
    """Testa que overlap maior ou igual ao tamanho do chunk levanta ValueError."""
    with pytest.raises(ValueError, match="chunk_overlap deve ser menor"):
        DocumentChunker(target_chunk_size=100, chunk_overlap=100)
    with pytest.raises(ValueError, match="chunk_overlap deve ser menor"):
        DocumentChunker(target_chunk_size=100, chunk_overlap=120)
