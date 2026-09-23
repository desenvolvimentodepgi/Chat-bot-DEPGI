"""Testes unitários e de integração funcional para o RagService e respostas fundamentadas."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from tests.attribution_fakes import protocol_response

from app.services.llm_provider import (
    BaseLLMProvider,
    LLMEmptyResponseError,
    LLMServerUnavailableError,
    LLMTimeoutError,
)
from app.services.rag_service import (
    GroundedResponse,
    RagService,
    SourceCitation,
    UNANSWERED_STANDARD_MESSAGE,
)


class MockLLMProvider(BaseLLMProvider):
    """Provedor mock configurável para testes do RagService."""

    def __init__(self, response_text: str = "Resposta fundamentada com base nos documentos."):
        self.response_text = response_text
        self.model_name = "mock-qwen3-4b"
        self.last_messages = []

    async def generate(self, messages, temperature=None, max_tokens=None):
        if not messages[0]["content"].startswith("Você verifica suporte documental"):
            self.last_messages = messages
        return protocol_response(messages, self.response_text)


@pytest.fixture
def mock_ingestion_service():
    """Serviço de ingestão mockado retornando chunks com metadados."""
    service = MagicMock()
    return service


@pytest.mark.anyio
async def test_rag_query_with_evidence_answered(mock_ingestion_service):
    """Testa resposta fundamentada quando há chunks relevantes recuperados."""
    sample_chunks = [
        {
            "id": "chunk_1",
            "content": "A missão da EMSERH é prestar serviços de saúde com qualidade.",
            "file_name": "MAN-0001-Manual do SGQ_Rev04.pdf",
            "page_number": 4,
            "slide_number": None,
            "sheet_name": None,
            "method": "native",
            "confidence": None,
            "web_view_link": "https://drive.google.com/pdf_sgq",
            "similarity": 0.91,
        }
    ]
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=sample_chunks)
    llm = MockLLMProvider("Segundo o Manual do SGQ_Rev04.pdf (Página 4), a missão é prestar serviços com qualidade.")

    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=llm)
    res = await rag.answer_query("Qual a missão da EMSERH?", top_k=3, threshold=0.5)

    assert res.grounding_status == "answered"
    assert res.retrieval_count == 1
    assert len(res.sources) == 1
    assert res.sources[0].file_name == "MAN-0001-Manual do SGQ_Rev04.pdf"
    assert res.sources[0].page_number == 4
    assert res.sources[0].web_view_link == "https://drive.google.com/pdf_sgq"
    assert res.sources[0].similarity == 0.91
    assert "Manual do SGQ_Rev04.pdf" in res.answer


@pytest.mark.anyio
async def test_rag_query_no_evidence_returns_unanswered(mock_ingestion_service):
    """Testa que perguntas sem evidência suficiente retornam mensagem padrão sem chamar LLM."""
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=[])
    llm = MockLLMProvider("Nunca deve ser chamado")

    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=llm)
    res = await rag.answer_query("Qual o cardápio do refeitório de Balsas?", top_k=3, threshold=0.6)

    assert res.grounding_status == "unanswered"
    assert res.answer == UNANSWERED_STANDARD_MESSAGE
    assert res.retrieval_count == 0
    assert len(res.sources) == 0
    assert len(llm.last_messages) == 0  # LLM não deve ser invocado


@pytest.mark.anyio
async def test_rag_query_preserves_ocr_metadata(mock_ingestion_service):
    """Testa preservação de metadados de slide, método 'ocr' e confiança."""
    ocr_chunk = [
        {
            "id": "chunk_ocr_1",
            "content": "Missão, Visão e Valores DEPGI. Promover gestão integrada. Valores: integridade.",
            "file_name": "Missão, visão e valores.pptx",
            "page_number": None,
            "slide_number": 1,
            "sheet_name": None,
            "method": "ocr",
            "confidence": 93.22,
            "web_view_link": "https://drive.google.com/pptx_link",
            "similarity": 0.89,
        }
    ]
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=ocr_chunk)
    llm = MockLLMProvider("Conforme o slide 1 do arquivo Missão, visão e valores.pptx, os valores incluem integridade.")

    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=llm)
    res = await rag.answer_query("Quais os valores da DEPGI?")

    assert res.grounding_status == "answered"
    assert len(res.sources) == 1
    src = res.sources[0]
    assert src.slide_number == 1
    assert src.method == "ocr"
    assert src.confidence == 93.22
    assert src.location_label == "Slide 1"


@pytest.mark.anyio
async def test_rag_query_preserves_xlsx_sheet_metadata(mock_ingestion_service):
    """Testa preservação de metadados de aba em arquivos de planilha Excel."""
    xlsx_chunk = [
        {
            "id": "chunk_xlsx_1",
            "content": "Painel de Indicadores da Diretoria. Meta anual: 95%.",
            "file_name": "Anexo II – Painel de Indicadores da Diretoria.xlsx",
            "page_number": None,
            "slide_number": None,
            "sheet_name": "Resumo Executivo",
            "method": "native",
            "confidence": None,
            "web_view_link": "https://drive.google.com/xlsx_link",
            "similarity": 0.86,
        }
    ]
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=xlsx_chunk)
    llm = MockLLMProvider("A meta anual é de 95%, conforme aba 'Resumo Executivo'.")

    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=llm)
    res = await rag.answer_query("Qual a meta anual de indicadores?")

    assert res.grounding_status == "answered"
    src = res.sources[0]
    assert src.sheet_name == "Resumo Executivo"
    assert src.location_label == "Aba 'Resumo Executivo'"


@pytest.mark.anyio
async def test_rag_deduplicates_chunks(mock_ingestion_service):
    """Testa descarte de chunks com conteúdo duplicado."""
    duplicate_chunks = [
        {
            "id": "c1",
            "content": "Texto repetido da norma.",
            "file_name": "Doc1.pdf",
            "page_number": 1,
            "similarity": 0.85,
        },
        {
            "id": "c2",
            "content": "Texto repetido da norma.",
            "file_name": "Doc1.pdf",
            "page_number": 1,
            "similarity": 0.85,
        },
    ]
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=duplicate_chunks)
    llm = MockLLMProvider("Resposta sobre norma.")

    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=llm)
    res = await rag.answer_query("Consulta norma")

    assert res.retrieval_count == 1
    assert len(res.sources) == 1


@pytest.mark.anyio
async def test_rag_conflicted_documents_detection(mock_ingestion_service):
    """Testa classificação de status 'conflicted' quando há divergência entre fontes."""
    chunks = [
        {"id": "c1", "entity_key": "entrega", "content": "Prazo de entrega: 15 dias.", "file_name": "Norma_A.pdf", "similarity": 0.82},
        {"id": "c2", "entity_key": "entrega", "content": "Prazo de entrega: 30 dias.", "file_name": "Norma_B.pdf", "similarity": 0.80},
    ]
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=chunks)
    # LLM identifica e expressa o conflito conforme instruído no prompt
    llm = MockLLMProvider("Há uma divergência entre os documentos: a Norma_A prevê 15 dias, enquanto a Norma_B estipula 30 dias.")

    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=llm)
    res = await rag.answer_query("Qual o prazo de entrega?")

    assert res.grounding_status == "conflicted"
    assert len(res.sources) == 2


@pytest.mark.anyio
async def test_rag_handles_llm_server_unavailable(mock_ingestion_service):
    """Testa resposta estruturada segura quando o servidor LLM está fora do ar."""
    chunks = [{"id": "c1", "content": "Conteúdo", "file_name": "Doc.pdf", "similarity": 0.88}]
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=chunks)

    llm = MagicMock()
    llm.generate = AsyncMock(side_effect=LLMServerUnavailableError("Conexão recusada"))

    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=llm)
    res = await rag.answer_query("Pergunta qualquer")

    assert res.grounding_status == "processing_error"
    assert res.escalation_status == "human_review_recommended"
    assert "indisponível" in res.answer


@pytest.mark.anyio
async def test_rag_limits_context_to_top_k(mock_ingestion_service):
    """Garante que apenas top_k chunks são solicitados e enviados ao prompt."""
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=[
        {"id": f"c_{i}", "content": f"Trecho {i}", "file_name": f"Doc_{i}.pdf", "similarity": 0.80}
        for i in range(3)
    ])
    llm = MockLLMProvider("Resposta baseada nos 3 trechos.")

    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=llm)
    await rag.answer_query("Pergunta", top_k=3)

    # Confirma que match_count=3 foi passado ao ingestion service
    mock_ingestion_service.search_similar_chunks.assert_called_once_with(
        query="Pergunta",
        match_count=3,
        match_threshold=0.4,
    )
    # Confirma que prompt do usuário contém no máximo 3 seções de fontes
    user_prompt = llm.last_messages[1]["content"]
    assert "--- FONTE [1] ---" in user_prompt
    assert "--- FONTE [2] ---" in user_prompt
    assert "--- FONTE [3] ---" in user_prompt
    assert "--- FONTE [4] ---" not in user_prompt


@pytest.mark.anyio
async def test_rag_excludes_unrelated_curated_chunk(mock_ingestion_service):
    curated = {
        "id": "curated-1",
        "method": "curation",
        "content": "[CONTEÚDO CURADO - BASE DE CONHECIMENTO DEPGI/EMSERH]\nOrigem: Curadoria Institucional | Item: curated-1 | Hash: h\nDúvida do Colaborador: Qual a cor da Sala?\nResposta Validada: A cor da Sala é AZUL\nCurador/Revisor: ID=u1 | Nome=Maria Silva | Setor=DEPGI",
        "file_name": "Base de Conhecimento Curada - DEPGI",
        "similarity": 0.88,
    }
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=[curated])
    llm = MockLLMProvider("Resposta documental")
    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=llm)
    res = await rag.answer_query("Qual a visão da DEPGI?")
    assert res.grounding_status == "unanswered"
    assert res.sources == []
    assert not llm.last_messages


@pytest.mark.anyio
async def test_rag_preserves_curated_reviewer_contract(mock_ingestion_service):
    curated = {
        "id": "curated-1",
        "method": "curation",
        "content": "[CONTEÚDO CURADO - BASE DE CONHECIMENTO DEPGI/EMSERH]\nOrigem: Curadoria Institucional | Item: curated-1 | Hash: h\nDúvida do Colaborador: Qual a cor da Sala?\nResposta Validada: A cor da Sala é AZUL\nCurador/Revisor: ID=u1 | Nome=Maria Silva | Setor=DEPGI",
        "file_name": "Base de Conhecimento Curada - DEPGI",
        "similarity": 0.88,
    }
    mock_ingestion_service.search_similar_chunks = AsyncMock(return_value=[curated])
    rag = RagService(ingestion_service=mock_ingestion_service, llm_provider=MockLLMProvider("A cor é AZUL."))
    res = await rag.answer_query("Qual a cor da Sala?")
    assert res.curation_item_id == "curated-1"
    assert res.curation_reviewer_name == "Maria Silva"
    assert res.curation_reviewer_sector == "DEPGI"
    assert res.sources[0].is_curated is True
