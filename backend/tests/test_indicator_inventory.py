"""Inventário completo da aba vigente, sem Supabase ou LLM reais."""

from unittest.mock import AsyncMock, MagicMock

import pytest
import httpx

from app.ingestion.ingest_service import IngestionService
from app.services.indicator_inventory import build_indicator_inventory, is_indicator_inventory_query
from app.services.rag_service import RagService


def panel_chunks():
    chunks = [{
        "id": "header", "document_id": "panel", "chunk_index": 0,
        "file_name": "Anexo II – Painel de Indicadores da Diretoria.xlsx",
        "sheet_name": "INDICADORES - 2026_rev02", "content": "Título do painel",
    }]
    for index in range(28):
        name = "Índice de satisfação\ndos clientes" if index == 0 else f"Indicador {index + 1}"
        chunks.append({
            "id": f"chunk-{index}", "document_id": "panel", "chunk_index": index + 1,
            "file_name": "Anexo II – Painel de Indicadores da Diretoria.xlsx",
            "sheet_name": "INDICADORES - 2026_rev02",
            "web_view_link": "https://drive.google.com/panel",
            "content": f"Arquivo: Painel.xlsx\nRegistros:\nINDICADOR: {name}\nTIPO: META\nANO: 2026",
        })
    return chunks


@pytest.mark.parametrize("query", [
    "Quais indicadores temos?",
    "Quais são os indicadores da DEPGI?",
    "Quais são os indicadores do painel da Diretoria?",
    "Liste os indicadores da DEPGI.",
])
def test_whole_panel_questions_use_inventory(query):
    assert is_indicator_inventory_query(query)


@pytest.mark.parametrize("query", [
    "Qual é a meta do indicador de satisfação?",
    "Quais indicadores da DEPGI têm meta de 85%?",
    "Quais são os indicadores de 2024?",
])
def test_filtered_or_specific_questions_stay_in_rag(query):
    assert not is_indicator_inventory_query(query)


def test_inventory_extracts_all_28_names_with_literal_sources():
    names, sources, attribution, diagnostics = build_indicator_inventory(panel_chunks(), 28)
    assert len(names) == len(sources) == len(attribution.claims) == 28
    assert names[0] == "Índice de satisfação dos clientes"
    assert all(source.sheet_name == "INDICADORES - 2026_rev02" for source in sources)
    assert all(source.support_status == "verified" for source in sources)
    assert diagnostics.candidates_found == 29


@pytest.mark.anyio
async def test_sheet_reader_filters_active_document_and_current_revision(monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.path.endswith("/documents"):
            assert request.url.params["status"] == "eq.active"
            assert request.url.params["name"] == "eq.Painel.xlsx"
            return httpx.Response(200, json=[{
                "id": "panel", "name": "Painel.xlsx", "web_view_link": "https://drive.google.com/panel",
            }])
        assert request.url.params["document_id"] == "eq.panel"
        assert request.url.params["sheet_name"] == "eq.INDICADORES - 2026_rev02"
        return httpx.Response(200, json=[{
            "id": "chunk-1", "document_id": "panel", "chunk_index": 1,
            "sheet_name": "INDICADORES - 2026_rev02", "content": "INDICADOR: Exemplo",
        }])

    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(respond)
    monkeypatch.setattr("app.ingestion.ingest_service.httpx.AsyncClient",
                        lambda **kwargs: original_client(transport=transport, **kwargs))
    ingestion = IngestionService(
        supabase_client=MagicMock(url="https://example.invalid", service_key="test"),
        embedding_provider=MagicMock(), chunker=MagicMock(),
    )
    chunks = await ingestion.list_active_sheet_chunks("Painel.xlsx", "INDICADORES - 2026_rev02")

    assert len(requests) == 2
    assert all(request.method == "GET" for request in requests)
    assert chunks[0]["file_name"] == "Painel.xlsx"


@pytest.mark.anyio
async def test_inventory_query_reads_whole_active_sheet_without_vector_or_llm():
    ingestion = MagicMock()
    ingestion.list_active_sheet_chunks = AsyncMock(return_value=panel_chunks())
    ingestion.search_similar_chunks = AsyncMock()
    llm = MagicMock(model_name="unused")
    llm.generate = AsyncMock()
    rag = RagService(ingestion_service=ingestion, llm_provider=llm)
    rag.settings = MagicMock(
        INDICATOR_PANEL_FILE_NAME="Anexo II – Painel de Indicadores da Diretoria.xlsx",
        INDICATOR_PANEL_ACTIVE_SHEET="INDICADORES - 2026_rev02",
        INDICATOR_PANEL_EXPECTED_COUNT=28,
    )

    result = await rag.answer_query("Quais são os indicadores da DEPGI?")

    assert result.grounding_status == "answered"
    assert result.query_type == "inventory"
    assert result.answer.count("\n") >= 28
    assert "28 indicadores" in result.answer
    assert len(result.sources) == 28
    assert result.attribution.status == "verified"
    ingestion.search_similar_chunks.assert_not_awaited()
    llm.generate.assert_not_awaited()


@pytest.mark.anyio
async def test_inventory_rejects_incomplete_sheet():
    ingestion = MagicMock()
    ingestion.list_active_sheet_chunks = AsyncMock(return_value=panel_chunks()[:-1])
    llm = MagicMock(model_name="unused")
    llm.generate = AsyncMock()
    rag = RagService(ingestion_service=ingestion, llm_provider=llm)
    rag.settings = MagicMock(
        INDICATOR_PANEL_FILE_NAME="Anexo II – Painel de Indicadores da Diretoria.xlsx",
        INDICATOR_PANEL_ACTIVE_SHEET="INDICADORES - 2026_rev02",
        INDICATOR_PANEL_EXPECTED_COUNT=28,
    )

    result = await rag.answer_query("Quais indicadores temos?")

    assert result.grounding_status == "processing_error"
    assert result.sources == []
    llm.generate.assert_not_awaited()
