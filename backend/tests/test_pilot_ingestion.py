"""Testes unitários para o serviço de ingestão idempotente e busca semântica."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
import httpx

from app.ingestion.chunker import DocumentChunk, DocumentChunker
from app.ingestion.embedding_provider import BaseEmbeddingProvider
from app.ingestion.extractors import DocumentSection, ExtractionResult
from app.ingestion.ingest_service import IngestionService


class DummyEmbeddingProvider(BaseEmbeddingProvider):
    """Provedor dummy para testes unitários com dimensão 384."""

    def __init__(self):
        super().__init__(model_name="intfloat/multilingual-e5-small", dimension=384)

    def embed_documents(self, texts):
        return [[0.05] * 384 for _ in texts]

    def embed_query(self, text):
        return [0.08] * 384


@pytest.fixture
def mock_supabase():
    client = MagicMock()
    client.url = "https://mock.supabase.co"
    client.service_key = "mock_service_key"
    client.anon_key = "mock_anon_key"
    return client


@pytest.fixture
def sample_result():
    sec = DocumentSection(
        text="Diretrizes do Sistema de Gestão da Qualidade EMSERH.",
        page_number=1,
        method="native",
    )
    return ExtractionResult(
        file_id="fid_sgq_01",
        name="MAN-0001-Manual do SGQ.pdf",
        mime_type="application/pdf",
        folder_path="/SGQ",
        web_view_link="https://drive.google.com/file/d/fid_sgq_01",
        sections=[sec],
    )


@pytest.mark.anyio
async def test_dry_run_does_not_write_to_database(mock_supabase, sample_result):
    """Garante que o modo dry-run não executa nenhuma chamada HTTP de escrita."""
    service = IngestionService(
        supabase_client=mock_supabase,
        embedding_provider=DummyEmbeddingProvider(),
    )

    with patch("httpx.AsyncClient.post") as mock_post, \
         patch("httpx.AsyncClient.patch") as mock_patch, \
         patch("httpx.AsyncClient.delete") as mock_delete:

        res = await service.ingest_document(sample_result, dry_run=True)

        assert res["status"] == "dry_run_success"
        assert res["chunks_count"] == 1
        assert res["embeddings_count"] == 1
        assert res["dimension"] == 384

        mock_post.assert_not_called()
        mock_patch.assert_not_called()
        mock_delete.assert_not_called()


@pytest.mark.anyio
async def test_idempotent_ingestion_new_document(mock_supabase, sample_result):
    """Testa cadastro de novo documento com chunks e embeddings no Supabase."""
    service = IngestionService(
        supabase_client=mock_supabase,
        embedding_provider=DummyEmbeddingProvider(),
    )

    # Simula documento não existente (GET retorna []), criação POST retorna id gerado
    mock_get_resp = MagicMock(status_code=200, json=MagicMock(return_value=[]))
    mock_post_doc_resp = MagicMock(
        status_code=201,
        json=MagicMock(return_value=[{"id": "doc_uuid_123"}]),
    )
    mock_post_chunks_resp = MagicMock(status_code=201, text="ok")

    with patch("httpx.AsyncClient.get", return_value=mock_get_resp), \
         patch("httpx.AsyncClient.post", side_effect=[mock_post_doc_resp, mock_post_chunks_resp]) as mock_post:

        res = await service.ingest_document(sample_result, dry_run=False)

        assert res["status"] == "ingested"
        assert res["document_id"] == "doc_uuid_123"
        assert res["chunks_count"] == 1
        assert res["embeddings_count"] == 1

        # Confirma que chunks foram postados com document_id correto
        assert mock_post.call_count == 2
        chunks_payload = mock_post.call_args_list[1][1]["json"]
        assert len(chunks_payload) == 1
        assert chunks_payload[0]["document_id"] == "doc_uuid_123"
        assert len(chunks_payload[0]["embedding"]) == 384


@pytest.mark.anyio
async def test_idempotent_reexecution_updates_and_replaces_chunks(mock_supabase, sample_result):
    """Garante que a reexecução para o mesmo file_id não duplica dados: atualiza doc e deleta chunks antigos."""
    service = IngestionService(
        supabase_client=mock_supabase,
        embedding_provider=DummyEmbeddingProvider(),
    )

    # Simula documento existente encontrado por file_id
    mock_get_resp = MagicMock(
        status_code=200,
        json=MagicMock(return_value=[{"id": "existing_uuid_999", "file_id": "fid_sgq_01"}]),
    )
    mock_patch_resp = MagicMock(status_code=200, text="ok")
    mock_del_resp = MagicMock(status_code=200, text="ok")
    mock_post_chunks_resp = MagicMock(status_code=201, text="ok")

    with patch("httpx.AsyncClient.get", return_value=mock_get_resp), \
         patch("httpx.AsyncClient.patch", return_value=mock_patch_resp) as mock_patch, \
         patch("httpx.AsyncClient.delete", return_value=mock_del_resp) as mock_delete, \
         patch("httpx.AsyncClient.post", return_value=mock_post_chunks_resp) as mock_post:

        res = await service.ingest_document(sample_result, dry_run=False)

        assert res["status"] == "ingested"
        assert res["document_id"] == "existing_uuid_999"

        # Verifica que PATCH atualizou o documento
        mock_patch.assert_called_once()
        patch_url = mock_patch.call_args[0][0]
        assert "existing_uuid_999" in patch_url

        # Verifica que DELETE removeu os chunks antigos do documento
        mock_delete.assert_called_once()
        del_url = mock_delete.call_args[0][0]
        assert "existing_uuid_999" in del_url

        # Verifica que POST inseriu apenas os novos chunks
        mock_post.assert_called_once()
        chunks_payload = mock_post.call_args[1]["json"]
        assert len(chunks_payload) == 1
        assert chunks_payload[0]["document_id"] == "existing_uuid_999"


@pytest.mark.anyio
async def test_search_similar_chunks_calls_rpc(mock_supabase):
    """Testa chamada da RPC match_documents com vetor de 384 dimensões."""
    service = IngestionService(
        supabase_client=mock_supabase,
        embedding_provider=DummyEmbeddingProvider(),
    )

    mock_rpc_data = [
        {
            "id": "chunk_uuid_1",
            "content": "Diretrizes do SGQ",
            "similarity": 0.89,
            "file_name": "MAN-0001-Manual do SGQ.pdf",
            "page_number": 1,
            "web_view_link": "https://drive.google.com/...",
        }
    ]
    mock_resp = MagicMock(status_code=200, json=MagicMock(return_value=mock_rpc_data))

    with patch("httpx.AsyncClient.post", return_value=mock_resp) as mock_post:
        results = await service.search_similar_chunks(
            query="Qual a diretriz do SGQ?",
            match_count=3,
            match_threshold=0.5,
        )

        assert len(results) == 1
        assert results[0]["similarity"] == 0.89
        assert results[0]["file_name"] == "MAN-0001-Manual do SGQ.pdf"

        # Confirma payload da chamada RPC
        call_args = mock_post.call_args
        assert "match_documents" in call_args[0][0]
        payload = call_args[1]["json"]
        assert len(payload["query_embedding"]) == 384
        assert payload["match_count"] == 3
        assert payload["match_threshold"] == 0.5
