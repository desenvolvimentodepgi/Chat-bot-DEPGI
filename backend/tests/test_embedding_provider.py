"""Testes unitários para o provedor de embeddings e validações de vetores."""

import math
import pytest
from unittest.mock import MagicMock, patch

from app.ingestion.embedding_provider import (
    BaseEmbeddingProvider,
    EmbeddingValidationError,
    SentenceTransformerEmbeddingProvider,
    get_embedding_provider,
)


def test_embedding_provider_factory():
    """Testa a fábrica get_embedding_provider."""
    provider = get_embedding_provider("sentence_transformers")
    assert isinstance(provider, SentenceTransformerEmbeddingProvider)
    assert provider.dimension == 384
    assert provider.model_name == "intfloat/multilingual-e5-small"

    with pytest.raises(ValueError, match="não suportado"):
        get_embedding_provider("invalid_provider")


def test_vector_validation_success():
    """Testa validação bem-sucedida de vetor com 384 dimensões."""
    provider = SentenceTransformerEmbeddingProvider(dimension=384)
    valid_vec = [0.1] * 384
    # Não deve levantar exceção
    provider.validate_vector(valid_vec)


def test_vector_validation_failures():
    """Testa rejeição estrita de vetores inválidos, com NaN, infinito ou dimensão incorreta."""
    provider = SentenceTransformerEmbeddingProvider(dimension=384)

    # Vetor vazio
    with pytest.raises(EmbeddingValidationError, match="vazio ou não é uma lista"):
        provider.validate_vector([])

    # Dimensão incorreta
    with pytest.raises(EmbeddingValidationError, match="dimensão incorreta"):
        provider.validate_vector([0.1] * 128)

    # Valor NaN
    nan_vec = [0.1] * 384
    nan_vec[10] = float("nan")
    with pytest.raises(EmbeddingValidationError, match="valor NaN"):
        provider.validate_vector(nan_vec)

    # Valor Infinito (+Inf)
    inf_vec = [0.1] * 384
    inf_vec[20] = float("inf")
    with pytest.raises(EmbeddingValidationError, match="valor infinito"):
        provider.validate_vector(inf_vec)

    # Valor Infinito (-Inf)
    neg_inf_vec = [0.1] * 384
    neg_inf_vec[30] = float("-inf")
    with pytest.raises(EmbeddingValidationError, match="valor infinito"):
        provider.validate_vector(neg_inf_vec)

    # Tipo não numérico
    invalid_type_vec = [0.1] * 384
    invalid_type_vec[5] = "string"  # type: ignore
    with pytest.raises(EmbeddingValidationError, match="não numérico"):
        provider.validate_vector(invalid_type_vec)


def test_e5_passage_prefix_applied():
    """Testa se o prefixo 'passage: ' é aplicado a documentos para o modelo E5."""
    provider = SentenceTransformerEmbeddingProvider()
    mock_model = MagicMock()
    mock_model.encode.return_value = [[0.05] * 384]
    mock_model.get_embedding_dimension.return_value = 384
    provider._model = mock_model

    texts = ["Diretrizes estratégicas da EMSERH"]
    vectors = provider.embed_documents(texts)

    assert len(vectors) == 1
    assert len(vectors[0]) == 384
    # Confirma que encode foi chamado com o prefixo 'passage: '
    called_args = mock_model.encode.call_args[0][0]
    assert called_args == ["passage: Diretrizes estratégicas da EMSERH"]


def test_e5_query_prefix_applied():
    """Testa se o prefixo 'query: ' é aplicado a buscas para o modelo E5."""
    provider = SentenceTransformerEmbeddingProvider()
    mock_model = MagicMock()
    mock_model.encode.return_value = [0.08] * 384
    mock_model.get_embedding_dimension.return_value = 384
    provider._model = mock_model

    query = "Qual é a missão institucional?"
    vec = provider.embed_query(query)

    assert len(vec) == 384
    # Confirma que encode foi chamado com o prefixo 'query: '
    called_arg = mock_model.encode.call_args[0][0]
    assert called_arg == "query: Qual é a missão institucional?"


def test_empty_query_raises_error():
    """Testa que consulta vazia levanta erro explícito."""
    provider = SentenceTransformerEmbeddingProvider()
    with pytest.raises(ValueError, match="não pode ser vazio"):
        provider.embed_query("")
    with pytest.raises(ValueError, match="não pode ser vazio"):
        provider.embed_query("   ")


def test_empty_documents_returns_empty_list():
    """Testa que lote vazio de documentos retorna lista vazia imediatamente."""
    provider = SentenceTransformerEmbeddingProvider()
    assert provider.embed_documents([]) == []
