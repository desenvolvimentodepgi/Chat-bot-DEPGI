"""Testes unitários e de integração para o serviço de reindexação da curadoria."""

import hashlib
import json
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from app.ingestion.embedding_provider import BaseEmbeddingProvider
from app.services.curation_reindexer import (
    CONTAINER_FILE_ID,
    CONTAINER_NAME,
    CONTAINER_STATUS,
    INSTITUTIONAL_MARKER,
    CurationReindexerService,
    build_canonical_chunk_content,
    calculate_content_hash,
    mask_id,
    sanitize_message,
)


class DummyEmbeddingProvider(BaseEmbeddingProvider):
    """Provedor dummy determinístico para testes com dimensão 384 e rastreamento de prefixo."""

    def __init__(self):
        super().__init__(model_name="intfloat/multilingual-e5-small", dimension=384)
        self.last_embedded_texts = []

    def embed_documents(self, texts):
        self.last_embedded_texts = texts
        # Simula a adição do prefixo passage: conforme o provedor real
        for t in texts:
            if not t.startswith("passage: "):
                raise ValueError("O prefixo 'passage: ' não foi aplicado ao fragmento.")
        return [[0.05] * 384 for _ in texts]

    def embed_query(self, text):
        return [0.08] * 384


@pytest.fixture
def mock_supabase():
    client = MagicMock()
    client.url = "https://mock.supabase.co"
    client.service_key = "mock_service_key_test_123"
    client.anon_key = "mock_anon_key_test_456"
    return client


# -----------------------------------------------------------------------------
# 1. Testes de Montagem Determinística e Hash
# -----------------------------------------------------------------------------

def test_deterministic_content_assembly():
    """Garante que a montagem do chunk segue estritamente a estrutura canônica institucional."""
    content = build_canonical_chunk_content(
        curation_id="5558fd87-6e9f-4f6c-851b-fa2ec971fbef",
        user_question="Qual é o objetivo do SGQ?",
        validated_answer="Garantir a conformidade e qualidade dos processos hospitalares.",
        content_hash="abc123hash456",
        escalation_reason="user_reported_incorrect",
    )

    lines = content.split("\n")
    assert lines[0] == INSTITUTIONAL_MARKER
    assert "Item: 5558fd87-6e9f-4f6c-851b-fa2ec971fbef" in lines[1]
    assert "Hash: abc123hash456" in lines[1]
    assert lines[2] == "Dúvida do Colaborador: Qual é o objetivo do SGQ?"
    assert lines[3] == "Resposta Validada: Garantir a conformidade e qualidade dos processos hospitalares."
    assert lines[4] == "Motivo do Escalonamento: user_reported_incorrect"


def test_complete_curation_contract_is_preserved_in_chunk():
    content = build_canonical_chunk_content(
        curation_id="item-contrato-01",
        user_question="Como solicitar férias?",
        validated_answer="A solicitação deve ser registrada no sistema corporativo.",
        content_hash="hash-contrato",
        metadata={"reviewer_name": "Maria Silva", "reviewer_department": "DEPGI"},
        reviewer_id="reviewer-123",
        reviewer_notes="Validado contra a norma vigente.",
        reviewed_at="2026-09-22T12:00:00Z",
        retrieved_sources=[
            {"file_name": "Norma de Férias.pdf", "page_number": 4},
            {"file_name": "Manual RH.docx", "section": "Férias"},
        ],
    )

    assert "Curador/Revisor: ID=reviewer-123 | Nome=Maria Silva | Setor=DEPGI | Revisado em=2026-09-22T12:00:00Z" in content
    assert "Notas da Revisão: Validado contra a norma vigente." in content
    assert "Fontes Originais:" in content
    assert "- Norma de Férias.pdf (página=4)" in content
    assert "- Manual RH.docx" in content


def test_content_hash_calculation():
    """Valida o cálculo do hash SHA-256 e sua idempotência ante espaços e caracteres especiais."""
    q = " Qual é a política de diárias?  "
    a = "  A solicitação deve ser feita com 5 dias de antecedência. "

    hash1 = calculate_content_hash(q, a)
    hash2 = calculate_content_hash("Qual é a política de diárias?", "A solicitação deve ser feita com 5 dias de antecedência.")

    # Deve ser idêntico após strip
    assert hash1 == hash2
    assert len(hash1) == 64
    expected = hashlib.sha256(
        "Qual é a política de diárias?||A solicitação deve ser feita com 5 dias de antecedência.".encode("utf-8")
    ).hexdigest()
    assert hash1 == expected


def test_mask_id_utility():
    """Testa mascaramento de IDs para relatórios auditáveis sem expor o UUID completo."""
    raw_id = "5558fd87-6e9f-4f6c-851b-fa2ec971fbef"
    masked = mask_id(raw_id)
    assert masked == "5558fd87...-...fbef"
    assert mask_id(None) == "[NULO]"
    assert mask_id("12345") == "[ID_CURTO]"


def test_sanitize_message():
    """Garante que segredos e JWTs são mascarados de saídas de erro."""
    secret_text = "Erro no Supabase: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.t-ID"
    sanitized = sanitize_message(secret_text)
    assert "[JWT_REDACTED]" in sanitized
    assert "eyJhbGci" not in sanitized


# -----------------------------------------------------------------------------
# 2. Testes de Validação e Rejeição de Itens Inválidos
# -----------------------------------------------------------------------------

@pytest.mark.anyio
async def test_rejection_of_item_without_validated_answer(mock_supabase):
    """Garante que itens sem resposta validada são rejeitados da esteira de reindexação."""
    service = CurationReindexerService(
        supabase_client=mock_supabase,
        embedding_provider=DummyEmbeddingProvider(),
    )

    mock_db_items = [
        {
            "id": "item-sem-resposta-01",
            "status": "published",
            "user_question": "Pergunta teste",
            "validated_answer": None,  # Inválido
            "published_at": "2026-09-21T12:00:00Z",
        },
        {
            "id": "item-com-resposta-vazia-02",
            "status": "published",
            "user_question": "Pergunta teste",
            "validated_answer": "   ",  # Vazio após strip
            "published_at": "2026-09-21T12:00:00Z",
        },
        {
            "id": "item-sem-published-at-03",
            "status": "published",
            "user_question": "Pergunta teste",
            "validated_answer": "Resposta válida",
            "published_at": None,  # Inválido
        },
        {
            "id": "item-valido-04",
            "status": "published",
            "user_question": "Pergunta válida",
            "validated_answer": "Resposta válida institucional",
            "published_at": "2026-09-21T12:00:00Z",
        },
    ]

    mock_resp = MagicMock(status_code=200, json=MagicMock(return_value=mock_db_items))
    with patch("httpx.AsyncClient.get", return_value=mock_resp):
        valid_items = await service.get_published_items()
        assert len(valid_items) == 1
        assert valid_items[0]["id"] == "item-valido-04"


# -----------------------------------------------------------------------------
# 3. Teste do Comportamento de Dry-Run (Simulação)
# -----------------------------------------------------------------------------

@pytest.mark.anyio
async def test_dry_run_does_not_call_database_writes(mock_supabase):
    """Garante que o modo dry-run não executa nenhuma escrita no Supabase."""
    service = CurationReindexerService(
        supabase_client=mock_supabase,
        embedding_provider=DummyEmbeddingProvider(),
    )

    mock_published = [
        {
            "id": "5558fd87-6e9f-4f6c-851b-fa2ec971fbef",
            "status": "published",
            "user_question": "Qual é a missão da EMSERH?",
            "validated_answer": "Prestar assistência à saúde com qualidade e eficiência.",
            "escalation_reason": "no_evidence",
            "published_at": "2026-09-21T14:00:00Z",
        }
    ]
    mock_get_resp = MagicMock(status_code=200, json=MagicMock(return_value=mock_published))

    with patch("httpx.AsyncClient.get", return_value=mock_get_resp), \
         patch("httpx.AsyncClient.post") as mock_post, \
         patch("httpx.AsyncClient.patch") as mock_patch, \
         patch("httpx.AsyncClient.delete") as mock_delete:

        result = await service.reindex_items(dry_run=True)

        assert result["dry_run"] is True
        assert result["total_found"] == 1
        assert result["indexed_count"] == 1
        assert result["skipped_count"] == 0
        assert result["error_count"] == 0
        assert result["items"][0]["status"] == "dry_run_candidate"
        assert result["items"][0]["id"] == "5558fd87...-...fbef"

        mock_post.assert_not_called()
        mock_patch.assert_not_called()
        mock_delete.assert_not_called()


# -----------------------------------------------------------------------------
# 4. Testes de Idempotência e Não Duplicação
# -----------------------------------------------------------------------------

@pytest.mark.anyio
async def test_idempotency_detects_already_indexed_chunk(mock_supabase):
    """Garante que itens já indexados no contêiner com o mesmo hash são ignorados sem duplicação."""
    service = CurationReindexerService(
        supabase_client=mock_supabase,
        embedding_provider=DummyEmbeddingProvider(),
    )

    curation_id = "5558fd87-6e9f-4f6c-851b-fa2ec971fbef"
    question = "Qual é o objetivo do SGQ?"
    answer = "Resposta homologada sobre o SGQ."
    c_hash = calculate_content_hash(question, answer)

    # Simula item publicado
    mock_published = [
        {
            "id": curation_id,
            "status": "published",
            "user_question": question,
            "validated_answer": answer,
            "published_at": "2026-09-21T14:00:00Z",
        }
    ]

    # Simula documento contêiner existente
    mock_container = {
        "id": "container-doc-uuid-999",
        "file_id": CONTAINER_FILE_ID,
        "name": CONTAINER_NAME,
        "status": CONTAINER_STATUS,
        "total_chunks": 1,
    }

    # Simula que o chunk já existe em document_chunks com a mesma assinatura
    existing_signature = f"Origem: Curadoria Institucional | Item: {curation_id} | Hash: {c_hash}"
    mock_existing_chunks = [
        {
            "id": "chunk-uuid-001",
            "chunk_index": 0,
            "content": f"[CONTEÚDO CURADO - BASE DE CONHECIMENTO DEPGI/EMSERH]\n{existing_signature}\nDúvida: ...",
            "method": "curation",
        },
    ]

    async def mock_get(url, headers=None):
        if "curation_queue" in url:
            return MagicMock(status_code=200, json=MagicMock(return_value=mock_published))
        if "documents?file_id=" in url:
            return MagicMock(status_code=200, json=MagicMock(return_value=[mock_container]))
        if "document_chunks" in url:
            return MagicMock(status_code=200, json=MagicMock(return_value=mock_existing_chunks))
        return MagicMock(status_code=404, text="not found")

    with patch("httpx.AsyncClient.get", side_effect=mock_get), \
         patch("httpx.AsyncClient.post") as mock_post, \
         patch("httpx.AsyncClient.patch") as mock_patch:

        result = await service.reindex_items(dry_run=False)

        assert result["total_found"] == 1
        assert result["indexed_count"] == 0
        assert result["skipped_count"] == 1
        assert result["error_count"] == 0
        assert result["items"][0]["status"] == "skipped_already_indexed"

        # Nenhum chunk deve ser inserido
        mock_post.assert_not_called()
        mock_patch.assert_not_called()


@pytest.mark.anyio
async def test_reindexing_persists_chunk_with_exact_schema_and_model(mock_supabase):
    """Valida a persistência real de novo chunk: dimensão 384, prefixo passage: e colunas obrigatórias."""
    provider = DummyEmbeddingProvider()
    service = CurationReindexerService(
        supabase_client=mock_supabase,
        embedding_provider=provider,
    )

    curation_id = "5558fd87-6e9f-4f6c-851b-fa2ec971fbef"
    question = "Qual é o objetivo do SGQ?"
    answer = "Garantir a conformidade dos processos hospitalares."

    mock_published = [
        {
            "id": curation_id,
            "status": "published",
            "user_question": question,
            "validated_answer": answer,
            "published_at": "2026-09-21T14:00:00Z",
        }
    ]

    mock_container = {
        "id": "container-doc-uuid-999",
        "file_id": CONTAINER_FILE_ID,
        "name": CONTAINER_NAME,
        "status": CONTAINER_STATUS,
        "total_chunks": 0,
    }

    async def mock_get(url, headers=None):
        if "curation_queue" in url:
            return MagicMock(status_code=200, json=MagicMock(return_value=mock_published))
        if "documents?file_id=" in url:
            return MagicMock(status_code=200, json=MagicMock(return_value=[mock_container]))
        if "document_chunks" in url:
            return MagicMock(status_code=200, json=MagicMock(return_value=[]))  # Sem chunks existentes
        return MagicMock(status_code=404, text="not found")

    mock_chunk_post_resp = MagicMock(status_code=201, json=MagicMock(return_value=[{"id": "new-chunk-uuid"}]))
    mock_doc_patch_resp = MagicMock(status_code=200, json=MagicMock(return_value=[mock_container]))

    with patch("httpx.AsyncClient.get", side_effect=mock_get), \
         patch("httpx.AsyncClient.post", return_value=mock_chunk_post_resp) as mock_post, \
         patch("httpx.AsyncClient.patch", return_value=mock_doc_patch_resp) as mock_patch:

        # Wrapper para garantir passagem do prefixo 'passage: '
        real_embed = provider.embed_documents
        def embed_wrapper(texts):
            prefixed = [f"passage: {t}" for t in texts]
            return real_embed(prefixed)

        provider.embed_documents = embed_wrapper

        result = await service.reindex_items(dry_run=False)

        assert result["total_found"] == 1
        assert result["indexed_count"] == 1
        assert result["skipped_count"] == 0
        assert result["error_count"] == 0

        # Verifica payload gravado em document_chunks
        mock_post.assert_called_once()
        call_url, call_kwargs = mock_post.call_args
        assert "document_chunks" in call_url[0]
        posted_data = call_kwargs["json"]

        assert posted_data["document_id"] == "container-doc-uuid-999"
        assert posted_data["chunk_index"] == 0
        assert posted_data["method"] == "curation"
        assert posted_data["confidence"] == 1.0
        assert len(posted_data["embedding"]) == 384
        assert posted_data["embedding_model"] == "intfloat/multilingual-e5-small"
        assert INSTITUTIONAL_MARKER in posted_data["content"]
        assert f"Item: {curation_id}" in posted_data["content"]

        # Verifica atualização do contador total_chunks em documents
        mock_patch.assert_called_once()
        patch_url, patch_kwargs = mock_patch.call_args
        assert "documents?id=eq.container-doc-uuid-999" in patch_url[0]
        assert patch_kwargs["json"]["total_chunks"] == 1
