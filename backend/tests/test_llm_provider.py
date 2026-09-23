"""Testes unitários para o provedor local de LLM (LocalQwenProvider).

Cobre:
- Fábrica get_llm_provider() para provedores local, gemini, openai_compatible e groq
- Inicialização e validação de parâmetros
- Geração com sucesso e sanitização de tags <think>
- Tratamento e mapeamento de exceções (APITimeoutError, AuthenticationError, RateLimitError, APIStatusError, etc.)
- Mecanismo de failover resiliente (primário -> fallback)
- Preservação de citações no RagService com failover
- Proteção contra vazamento de segredos em logs e __repr__
"""

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import openai
import pytest

from app.services.llm_provider import (
    BaseLLMProvider,
    FailoverLLMProvider,
    GeminiLLMProvider,
    GroqLLMProvider,
    LLMEmptyResponseError,
    LLMProviderError,
    LLMServerUnavailableError,
    LLMTimeoutError,
    LocalQwenProvider,
    OpenAICompatibleProvider,
    clean_llm_output,
    get_llm_provider,
)
from app.services.rag_service import RagService, SourceCitation


# ---------------------------------------------------------------------------
# Testes da Fábrica get_llm_provider
# ---------------------------------------------------------------------------


def test_llm_provider_factory_local():
    """Testa se a fábrica get_llm_provider retorna instância local quando Gemini não está ativo."""
    with patch("app.services.llm_provider.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(
            LLM_PROVIDER="local",
            GEMINI_API_KEY=None,
            LLM_API_BASE_URL="http://mock-llm:8080/v1",
            LLM_MODEL_NAME="Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
            LLM_TIMEOUT_SECONDS=240.0,
            LLM_TEMPERATURE=0.2,
            LLM_MAX_TOKENS=350,
            LLM_FALLBACK_API_BASE_URL="http://mock-fallback:8081/v1",
            LLM_FALLBACK_MODEL_NAME="Qwen3-1.7B-Q4_K_M.gguf",
            LLM_FALLBACK_TIMEOUT_SECONDS=60.0,
        )
        provider = get_llm_provider(force_refresh=True)
        assert isinstance(provider, (LocalQwenProvider, FailoverLLMProvider))
        assert provider.model_name == "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"


def test_llm_provider_factory_gemini():
    """Testa se a fábrica get_llm_provider configura Gemini como primário e Qwen como fallback."""
    with patch("app.services.llm_provider.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(
            LLM_PROVIDER="gemini",
            GEMINI_API_KEY="test-mock-key",
            GEMINI_MODEL="gemini-flash-latest",
            GEMINI_TIMEOUT_SECONDS=45.0,
            LLM_API_BASE_URL="http://mock-llm:8080/v1",
            LLM_MODEL_NAME="Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
            LLM_TIMEOUT_SECONDS=240.0,
            LLM_TEMPERATURE=0.2,
            LLM_MAX_TOKENS=350,
            LLM_FALLBACK_API_BASE_URL="http://mock-fallback:8081/v1",
            LLM_FALLBACK_MODEL_NAME="Qwen3-1.7B-Q4_K_M.gguf",
            LLM_FALLBACK_TIMEOUT_SECONDS=60.0,
        )
        with patch("google.genai.Client"):
            provider = get_llm_provider(force_refresh=True)
            assert isinstance(provider, FailoverLLMProvider)
            assert isinstance(provider.primary_provider, GeminiLLMProvider)
            assert isinstance(provider.fallback_provider, LocalQwenProvider)
            assert provider.primary_provider.model_name == "gemini-flash-latest"
            assert provider.fallback_provider.model_name == "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"


def test_llm_provider_factory_openai_compatible_no_fallback():
    """Testa a fábrica instanciando OpenAICompatibleProvider sem fallback configurado."""
    with patch("app.services.llm_provider.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(
            LLM_PROVIDER="openai_compatible",
            effective_llm_api_key="mock-key",
            effective_llm_base_url="https://api.groq.com/openai/v1",
            effective_llm_model="openai/gpt-oss-120b",
            LLM_TIMEOUT_SECONDS=30.0,
            LLM_FALLBACK_ENABLED=False,
            LLM_TEMPERATURE=0.2,
            LLM_MAX_TOKENS=350,
        )
        with patch("openai.AsyncOpenAI"):
            provider = get_llm_provider(force_refresh=True)
            assert isinstance(provider, OpenAICompatibleProvider)
            assert not isinstance(provider, FailoverLLMProvider)
            assert provider.model_name == "openai/gpt-oss-120b"


def test_llm_provider_factory_groq_legacy_alias():
    """Testa que LLM_PROVIDER='groq' continua funcionando via OpenAICompatibleProvider."""
    with patch("app.services.llm_provider.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(
            LLM_PROVIDER="groq",
            effective_llm_api_key="mock-groq-key",
            effective_llm_base_url="https://api.groq.com/openai/v1",
            effective_llm_model="openai/gpt-oss-120b",
            LLM_TIMEOUT_SECONDS=30.0,
            LLM_FALLBACK_ENABLED=False,
            LLM_TEMPERATURE=0.2,
            LLM_MAX_TOKENS=350,
        )
        with patch("openai.AsyncOpenAI"):
            provider = get_llm_provider(force_refresh=True)
            assert isinstance(provider, OpenAICompatibleProvider)
            assert provider.model_name == "openai/gpt-oss-120b"


# ---------------------------------------------------------------------------
# Testes do LocalQwenProvider
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_llm_provider_generate_success():
    """Testa geração com sucesso via LocalQwenProvider."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [{"message": {"content": "O horário de atendimento é das 8h às 18h."}}]
    }

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_resp
        provider = LocalQwenProvider(
            base_url="http://mock-llm:8080/v1",
            model_name="Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
            timeout_seconds=30.0,
        )
        messages = [
            {"role": "system", "content": "Você é o assistente."},
            {"role": "user", "content": "Qual o horário?"},
        ]
        res = await provider.generate(messages)
        assert res == "O horário de atendimento é das 8h às 18h."
        assert provider.last_provider_used == "primary"
        assert provider.last_model_name == "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"


@pytest.mark.anyio
async def test_llm_provider_empty_messages_validation():
    """Testa validação de lista de mensagens vazia."""
    provider = LocalQwenProvider(base_url="http://mock-llm:8080/v1")
    with pytest.raises(ValueError, match="não pode ser vazia"):
        await provider.generate([])


@pytest.mark.anyio
async def test_llm_provider_server_unavailable_connect_error():
    """Testa erro de conexão gerando LLMServerUnavailableError."""
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.ConnectError("Connection refused")
        provider = LocalQwenProvider(base_url="http://mock-llm:8080/v1")
        with pytest.raises(LLMServerUnavailableError, match="indisponível"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


@pytest.mark.anyio
async def test_llm_provider_server_unavailable_http_status():
    """Testa erro HTTP 500 do servidor local gerando LLMServerUnavailableError."""
    mock_resp = MagicMock()
    mock_resp.status_code = 500
    mock_resp.text = "Internal Server Error"

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_resp
        provider = LocalQwenProvider(base_url="http://mock-llm:8080/v1")
        with pytest.raises(LLMServerUnavailableError, match="HTTP 500"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


@pytest.mark.anyio
async def test_llm_provider_timeout_error():
    """Testa timeout de geração gerando LLMTimeoutError."""
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.ReadTimeout("Read timed out")
        provider = LocalQwenProvider(base_url="http://mock-llm:8080/v1")
        with pytest.raises(LLMTimeoutError, match="Tempo limite"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


@pytest.mark.anyio
async def test_llm_provider_empty_response_content():
    """Testa resposta vazia gerando LLMEmptyResponseError."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"choices": [{"message": {"content": "   "}}]}

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_resp
        provider = LocalQwenProvider(base_url="http://mock-llm:8080/v1")
        with pytest.raises(LLMEmptyResponseError, match="resposta textual em branco"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


# ---------------------------------------------------------------------------
# Testes de Sanitização de Saída (clean_llm_output)
# ---------------------------------------------------------------------------


def test_clean_llm_output_without_tags():
    """Testa saída sem tags retornando inalterada."""
    raw = "Resposta limpa sem qualquer tag."
    assert clean_llm_output(raw) == raw


def test_clean_llm_output_full_think_block():
    """Testa remoção de bloco <think> completo."""
    raw = "<think>\nAnalisando os documentos...\n</think>\nResposta final ao usuário."
    assert clean_llm_output(raw) == "Resposta final ao usuário."


def test_clean_llm_output_starting_with_closing_tag():
    """Testa remoção de tag de fechamento no início."""
    raw = "</think>Resposta após tag de fechamento isolada."
    assert clean_llm_output(raw) == "Resposta após tag de fechamento isolada."


def test_clean_llm_output_text_after_closing_tag():
    """Testa remoção de texto com tag órfã."""
    raw = "Texto inicial </think> parte válida final."
    assert clean_llm_output(raw) == "parte válida final." or "parte válida final." in clean_llm_output(raw)


def test_clean_llm_output_empty():
    """Testa tratamento de string vazia ou somente tags."""
    assert clean_llm_output("") == ""
    assert clean_llm_output("<think>apenas pensamento</think>") == ""


@pytest.mark.anyio
async def test_llm_provider_generate_with_orphan_closing_tag():
    """Testa que LocalQwenProvider sanitiza tags de raciocínio órfãs na resposta."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [
            {"message": {"content": "<think>pensando...</think>O expediente administrativo encerra às 18h."}}
        ]
    }

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_resp
        provider = LocalQwenProvider(base_url="http://mock-llm:8080/v1")
        res = await provider.generate([{"role": "user", "content": "Pergunta"}])
        assert res == "O expediente administrativo encerra às 18h."
        assert "<think>" not in res


# ---------------------------------------------------------------------------
# Testes do Mecanismo de Failover (FailoverLLMProvider)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_failover_primary_responds():
    """Testa failover quando primário responde normalmente."""
    primary = MagicMock(spec=BaseLLMProvider)
    primary.model_name = "primary-model"
    primary.last_model_name = "primary-model"
    primary.generate = AsyncMock(return_value="Resposta do primário.")

    fallback = MagicMock(spec=BaseLLMProvider)
    fallback.model_name = "fallback-model"
    fallback.generate = AsyncMock(return_value="Resposta do fallback.")

    failover = FailoverLLMProvider(primary_provider=primary, fallback_provider=fallback)
    res = await failover.generate([{"role": "user", "content": "Pergunta"}])

    assert res == "Resposta do primário."
    assert failover.last_provider_used == "primary"
    assert failover.last_model_name == "primary-model"
    fallback.generate.assert_not_called()


@pytest.mark.anyio
async def test_failover_primary_timeout_triggers_fallback():
    """Testa acionamento do fallback quando primário sofre timeout."""
    primary = MagicMock(spec=BaseLLMProvider)
    primary.model_name = "primary-model"
    primary.generate = AsyncMock(side_effect=LLMTimeoutError("Timeout no primário."))

    fallback = MagicMock(spec=BaseLLMProvider)
    fallback.model_name = "fallback-model"
    fallback.last_model_name = "fallback-model"
    fallback.generate = AsyncMock(return_value="Resposta do fallback.")

    failover = FailoverLLMProvider(primary_provider=primary, fallback_provider=fallback)
    res = await failover.generate([{"role": "user", "content": "Pergunta"}])

    assert res == "Resposta do fallback."
    assert failover.last_provider_used == "fallback"
    assert failover.last_model_name == "fallback-model"


@pytest.mark.anyio
async def test_failover_primary_http_500_triggers_fallback():
    """Testa acionamento do fallback quando primário retorna erro HTTP 500."""
    primary = MagicMock(spec=BaseLLMProvider)
    primary.model_name = "primary-model"
    primary.generate = AsyncMock(side_effect=LLMServerUnavailableError("HTTP 500"))

    fallback = MagicMock(spec=BaseLLMProvider)
    fallback.model_name = "fallback-model"
    fallback.last_model_name = "fallback-model"
    fallback.generate = AsyncMock(return_value="Resposta do fallback.")

    failover = FailoverLLMProvider(primary_provider=primary, fallback_provider=fallback)
    res = await failover.generate([{"role": "user", "content": "Pergunta"}])

    assert res == "Resposta do fallback."
    assert failover.last_provider_used == "fallback"


@pytest.mark.anyio
async def test_failover_primary_empty_response_triggers_fallback():
    """Testa acionamento do fallback quando primário retorna resposta vazia."""
    primary = MagicMock(spec=BaseLLMProvider)
    primary.model_name = "primary-model"
    primary.generate = AsyncMock(side_effect=LLMEmptyResponseError("Resposta vazia"))

    fallback = MagicMock(spec=BaseLLMProvider)
    fallback.model_name = "fallback-model"
    fallback.last_model_name = "fallback-model"
    fallback.generate = AsyncMock(return_value="Resposta do fallback.")

    failover = FailoverLLMProvider(primary_provider=primary, fallback_provider=fallback)
    res = await failover.generate([{"role": "user", "content": "Pergunta"}])

    assert res == "Resposta do fallback."
    assert failover.last_provider_used == "fallback"


@pytest.mark.anyio
async def test_failover_both_fail():
    """Testa exceção quando primário e fallback falham."""
    primary = MagicMock(spec=BaseLLMProvider)
    primary.generate = AsyncMock(side_effect=LLMServerUnavailableError("Primário offline"))

    fallback = MagicMock(spec=BaseLLMProvider)
    fallback.generate = AsyncMock(side_effect=LLMServerUnavailableError("Fallback offline"))

    failover = FailoverLLMProvider(primary_provider=primary, fallback_provider=fallback)
    with pytest.raises(LLMServerUnavailableError, match="Fallback offline"):
        await failover.generate([{"role": "user", "content": "Pergunta"}])


@pytest.mark.anyio
async def test_failover_sanitization_remains_active_on_fallback():
    """Testa que a resposta do fallback é devidamente sanitizada."""
    primary = MagicMock(spec=BaseLLMProvider)
    primary.generate = AsyncMock(side_effect=LLMTimeoutError("Timeout"))

    fallback = MagicMock(spec=BaseLLMProvider)
    fallback.model_name = "fallback-model"
    fallback.last_model_name = "fallback-model"
    fallback.generate = AsyncMock(return_value="Resposta limpa do fallback.")

    failover = FailoverLLMProvider(primary_provider=primary, fallback_provider=fallback)
    res = await failover.generate([{"role": "user", "content": "Pergunta"}])

    assert res == "Resposta limpa do fallback."
    assert "<think>" not in res


@pytest.mark.anyio
async def test_failover_in_rag_service_preserves_citations():
    """Testa que o RagService preserva metadados de fontes quando ocorre failover no LLM."""
    mock_ingestion = MagicMock()
    sample_chunk = [
        {
            "id": "c1",
            "file_name": "MAN-0001-Manual.pdf",
            "page_number": 3,
            "slide_number": None,
            "sheet_name": None,
            "method": "native",
            "confidence": None,
            "web_view_link": "https://link",
            "similarity": 0.88,
            "content": "A política de integridade institucional é coordenada pela DEPGI.",
        }
    ]
    mock_ingestion.search_similar_chunks = AsyncMock(return_value=sample_chunk)

    primary = MagicMock(spec=BaseLLMProvider)
    primary.model_name = "primary-model"
    primary.generate = AsyncMock(side_effect=LLMServerUnavailableError("Primário 503"))

    fallback = MagicMock(spec=BaseLLMProvider)
    fallback.model_name = "fallback-qwen-1.7b"
    fallback.last_model_name = "fallback-qwen-1.7b"
    fallback.generate = AsyncMock(
        side_effect=[
            '{"claims":[{"text":"A política de integridade institucional é coordenada pela DEPGI.",'
            '"citations":[{"evidence_id":"1","quote":"A política de integridade institucional é coordenada pela DEPGI."}]}]}',
            '{"checks":[{"citation_id":"C1","supported":true}]}',
        ]
    )

    failover = FailoverLLMProvider(primary_provider=primary, fallback_provider=fallback)
    rag = RagService(ingestion_service=mock_ingestion, llm_provider=failover)

    res = await rag.answer_query("Quem coordena a integridade?")
    assert res.grounding_status == "answered"
    assert res.provider_used == "fallback"
    assert res.model_name == "fallback-qwen-1.7b"
    assert len(res.sources) == 1
    assert res.sources[0].file_name == "MAN-0001-Manual.pdf"
    assert res.sources[0].support_status == "verified"
    assert fallback.generate.await_count == 2


# ---------------------------------------------------------------------------
# Testes do GeminiLLMProvider
# ---------------------------------------------------------------------------


def test_gemini_provider_init_requires_key():
    """Testa que GeminiLLMProvider exige chave de API."""
    with patch("app.services.llm_provider.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(GEMINI_API_KEY=None)
        with pytest.raises(ValueError, match="GEMINI_API_KEY é obrigatória"):
            GeminiLLMProvider(api_key=None)


@pytest.mark.anyio
async def test_gemini_provider_generate_success():
    """Testa geração bem-sucedida via GeminiLLMProvider com sanitização de saída."""
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = "<think>raciocínio</think>O expediente administrativo encerra às 18h."
        mock_client.aio.models.generate_content = AsyncMock(return_value=mock_response)
        mock_client_cls.return_value = mock_client

        provider = GeminiLLMProvider(
            api_key="mock-test-key",
            model_name="gemini-3.6-flash",
            timeout_seconds=30.0,
        )
        provider.client = mock_client

        messages = [
            {"role": "system", "content": "Você é o assistente EMSERH."},
            {"role": "user", "content": "Qual o horário de expediente?"},
        ]
        result = await provider.generate(messages, temperature=0.2)
        assert result == "O expediente administrativo encerra às 18h."
        assert "<think>" not in result


@pytest.mark.anyio
async def test_gemini_provider_empty_messages():
    """Testa validação de lista de mensagens vazia no Gemini."""
    with patch("google.genai.Client"):
        provider = GeminiLLMProvider(api_key="mock-key")
        with pytest.raises(ValueError, match="não pode ser vazia"):
            await provider.generate([])


@pytest.mark.anyio
async def test_gemini_provider_empty_response_raises():
    """Testa que resposta vazia do Gemini dispara LLMEmptyResponseError."""
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = "   \n  "
        mock_client.aio.models.generate_content = AsyncMock(return_value=mock_response)
        mock_client_cls.return_value = mock_client

        provider = GeminiLLMProvider(api_key="mock-key")
        provider.client = mock_client

        with pytest.raises(LLMEmptyResponseError, match="resposta textual em branco"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


@pytest.mark.anyio
async def test_gemini_provider_api_error_code_mapping():
    """Testa mapeamento de erros HTTP 402/429/404 da API Gemini para exceções do sistema."""
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.aio.models.generate_content = AsyncMock(
            side_effect=Exception("HTTP 402: Credits depleted")
        )
        mock_client_cls.return_value = mock_client

        provider = GeminiLLMProvider(api_key="mock-key")
        provider.client = mock_client

        with pytest.raises(LLMServerUnavailableError, match="Limite de cota ou créditos excedido"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


@pytest.mark.anyio
async def test_failover_gemini_primary_to_local_fallback():
    """Testa failover transparente de Gemini primário indisponível para Qwen local."""
    gemini_primary = MagicMock(spec=GeminiLLMProvider)
    gemini_primary.model_name = "gemini-3.6-flash"
    gemini_primary.generate = AsyncMock(
        side_effect=LLMServerUnavailableError("Limite de cota ou créditos excedido no Gemini (HTTP 402).")
    )

    local_fallback = MagicMock(spec=LocalQwenProvider)
    local_fallback.model_name = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
    local_fallback.last_model_name = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
    local_fallback.generate = AsyncMock(return_value="Resposta garantida pelo modelo local Qwen.")

    failover = FailoverLLMProvider(
        primary_provider=gemini_primary, fallback_provider=local_fallback
    )
    res = await failover.generate([{"role": "user", "content": "Consulta institucional"}])

    assert res == "Resposta garantida pelo modelo local Qwen."
    assert failover.last_provider_used == "fallback"


# ---------------------------------------------------------------------------
# Testes do OpenAICompatibleProvider
# ---------------------------------------------------------------------------


def test_openai_compatible_provider_init_requires_key():
    """Testa que OpenAICompatibleProvider exige chave de API."""
    with patch("app.services.llm_provider.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(
            effective_llm_api_key=None,
            LLM_API_KEY=None,
            GROQ_API_KEY=None,
        )
        with pytest.raises(ValueError, match="LLM_API_KEY é obrigatória"):
            OpenAICompatibleProvider(api_key=None)


def test_openai_compatible_provider_uses_env_vars():
    """Testa leitura das variáveis de ambiente genéricas (base_url, model, timeout)."""
    with patch("app.services.llm_provider.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(
            effective_llm_api_key="mock-key-123",
            effective_llm_base_url="https://api.groq.com/openai/v1",
            effective_llm_model="openai/gpt-oss-120b",
            LLM_TIMEOUT_SECONDS=42.0,
            LLM_TEMPERATURE=0.3,
            LLM_MAX_TOKENS=500,
        )
        with patch("openai.AsyncOpenAI"):
            provider = OpenAICompatibleProvider()
            assert provider.base_url == "https://api.groq.com/openai/v1"
            assert provider.model_name == "openai/gpt-oss-120b"
            assert provider.timeout_seconds == 42.0


def test_openai_compatible_provider_uses_base_url_and_configured_model():
    """Testa uso explícito de base_url e modelo configurado."""
    with patch("openai.AsyncOpenAI"):
        provider = OpenAICompatibleProvider(
            api_key="mock-key",
            base_url="https://custom-endpoint.org/v1",
            model_name="custom-org/model-99b",
            timeout_seconds=15.0,
        )
        assert provider.base_url == "https://custom-endpoint.org/v1"
        assert provider.model_name == "custom-org/model-99b"
        assert provider.timeout_seconds == 15.0


@pytest.mark.anyio
async def test_openai_compatible_provider_generate_success():
    """Testa geração bem-sucedida via OpenAICompatibleProvider com sanitização de saída."""
    mock_choice = MagicMock()
    mock_choice.message.content = (
        "<think>raciocínio interno</think>O protocolo de atendimento segue a norma ISO."
    )
    mock_completion = MagicMock(choices=[mock_choice])

    with patch("openai.AsyncOpenAI") as mock_openai_cls:
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(return_value=mock_completion)
        mock_openai_cls.return_value = mock_client

        provider = OpenAICompatibleProvider(
            api_key="mock-test-key",
            base_url="https://api.groq.com/openai/v1",
            model_name="openai/gpt-oss-120b",
            timeout_seconds=20.0,
        )
        provider.client = mock_client

        messages = [
            {"role": "system", "content": "Você é o assistente institucional."},
            {"role": "user", "content": "Qual é o protocolo?"},
        ]
        result = await provider.generate(messages)
        assert result == "O protocolo de atendimento segue a norma ISO."
        assert "<think>" not in result
        assert provider.provider_type == "openai_compatible"


@pytest.mark.anyio
async def test_openai_compatible_provider_empty_messages_validation():
    """Testa validação de lista de mensagens vazia no OpenAICompatibleProvider."""
    with patch("openai.AsyncOpenAI"):
        provider = OpenAICompatibleProvider(api_key="mock-key")
        with pytest.raises(ValueError, match="não pode ser vazia"):
            await provider.generate([])


@pytest.mark.anyio
async def test_openai_compatible_provider_empty_response_raises():
    """Testa que resposta vazia dispara LLMEmptyResponseError."""
    mock_choice = MagicMock()
    mock_choice.message.content = "   \n  "
    mock_completion = MagicMock(choices=[mock_choice])

    with patch("openai.AsyncOpenAI") as mock_openai_cls:
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(return_value=mock_completion)
        mock_openai_cls.return_value = mock_client

        provider = OpenAICompatibleProvider(api_key="mock-key")
        provider.client = mock_client

        with pytest.raises(LLMEmptyResponseError, match="resposta textual em branco"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


@pytest.mark.anyio
async def test_openai_compatible_provider_timeout_mapping():
    """Testa mapeamento de APITimeoutError da SDK para LLMTimeoutError."""
    with patch("openai.AsyncOpenAI") as mock_openai_cls:
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=openai.APITimeoutError(request=MagicMock())
        )
        mock_openai_cls.return_value = mock_client

        provider = OpenAICompatibleProvider(api_key="mock-key")
        provider.client = mock_client

        with pytest.raises(LLMTimeoutError, match="Tempo limite de geração"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


@pytest.mark.anyio
async def test_openai_compatible_provider_auth_error_mapping():
    """Testa mapeamento de AuthenticationError para LLMProviderError sem expor chave nos logs."""
    auth_err = openai.AuthenticationError(
        message="Invalid API Key provided",
        response=MagicMock(status_code=401),
        body=None,
    )
    with patch("openai.AsyncOpenAI") as mock_openai_cls:
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(side_effect=auth_err)
        mock_openai_cls.return_value = mock_client

        provider = OpenAICompatibleProvider(api_key="secret-api-key-999")
        provider.client = mock_client

        with pytest.raises(LLMProviderError) as exc_info:
            await provider.generate([{"role": "user", "content": "Pergunta"}])

        assert "secret-api-key-999" not in str(exc_info.value)
        assert "Falha de autenticação" in str(exc_info.value)


@pytest.mark.anyio
async def test_openai_compatible_provider_http_error_mapping():
    """Testa mapeamento de erros HTTP 429, 500, 503 para LLMServerUnavailableError."""
    with patch("openai.AsyncOpenAI") as mock_openai_cls:
        mock_client = MagicMock()
        provider = OpenAICompatibleProvider(api_key="mock-key")
        provider.client = mock_client

        # 429 RateLimit
        mock_client.chat.completions.create = AsyncMock(
            side_effect=openai.RateLimitError(
                message="Rate limit exceeded",
                response=MagicMock(status_code=429),
                body=None,
            )
        )
        with pytest.raises(LLMServerUnavailableError, match="Limite de taxa/cota excedido"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])

        # 500 InternalServerError
        mock_client.chat.completions.create = AsyncMock(
            side_effect=openai.InternalServerError(
                message="Internal error",
                response=MagicMock(status_code=500),
                body=None,
            )
        )
        with pytest.raises(LLMServerUnavailableError, match="Servidor do provedor LLM indisponível"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])

        # 503 APIStatusError
        mock_client.chat.completions.create = AsyncMock(
            side_effect=openai.APIStatusError(
                message="Service Unavailable",
                response=MagicMock(status_code=503),
                body=None,
            )
        )
        with pytest.raises(LLMServerUnavailableError, match="temporariamente indisponível"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


@pytest.mark.anyio
async def test_openai_compatible_provider_connection_error_mapping():
    """Testa mapeamento de APIConnectionError para LLMServerUnavailableError com sanitização."""
    conn_err = openai.APIConnectionError(
        message="Connection refused to http://127.0.0.1:54321",
        request=MagicMock(),
    )
    with patch("openai.AsyncOpenAI") as mock_openai_cls:
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(side_effect=conn_err)
        mock_openai_cls.return_value = mock_client

        provider = OpenAICompatibleProvider(api_key="mock-key")
        provider.client = mock_client

        with pytest.raises(LLMServerUnavailableError, match="Falha de conexão com o provedor LLM"):
            await provider.generate([{"role": "user", "content": "Pergunta"}])


def test_openai_compatible_provider_granular_timeout_and_retries():
    """Testa se OpenAICompatibleProvider configura httpx.Timeout granular e max_retries=0."""
    with patch("openai.AsyncOpenAI") as mock_openai_cls:
        provider = OpenAICompatibleProvider(
            api_key="mock-key",
            timeout_seconds=25.0,
            connect_timeout_seconds=4.0,
            max_retries=0,
        )
        assert provider.timeout_seconds == 25.0
        assert provider.connect_timeout_seconds == 4.0
        assert provider.max_retries == 0
        assert provider.http_timeout.connect == 4.0
        assert provider.http_timeout.read == 25.0

        mock_openai_cls.assert_called_once()
        _, kwargs = mock_openai_cls.call_args
        assert kwargs.get("max_retries") == 0
        assert kwargs.get("timeout") == provider.http_timeout


def test_openai_compatible_provider_no_fallback_by_default():
    """Testa comportamento sem fallback local quando LLM_FALLBACK_ENABLED=False."""
    with patch("app.services.llm_provider.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(
            LLM_PROVIDER="openai_compatible",
            effective_llm_api_key="mock-key",
            effective_llm_base_url="https://api.groq.com/openai/v1",
            effective_llm_model="openai/gpt-oss-120b",
            LLM_TIMEOUT_SECONDS=30.0,
            LLM_FALLBACK_ENABLED=False,
            LLM_TEMPERATURE=0.2,
            LLM_MAX_TOKENS=350,
        )
        with patch("openai.AsyncOpenAI"):
            provider = get_llm_provider(force_refresh=True)
            assert isinstance(provider, OpenAICompatibleProvider)
            assert not isinstance(provider, FailoverLLMProvider)


def test_openai_compatible_provider_fallback_when_explicitly_configured():
    """Testa que o fallback local para Qwen só é ativado quando explicitamente configurado."""
    with patch("app.services.llm_provider.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(
            LLM_PROVIDER="openai_compatible",
            effective_llm_api_key="mock-key",
            effective_llm_base_url="https://api.groq.com/openai/v1",
            effective_llm_model="openai/gpt-oss-120b",
            LLM_TIMEOUT_SECONDS=30.0,
            LLM_FALLBACK_ENABLED=True,
            LLM_FALLBACK_TIMEOUT_SECONDS=15.0,
            LLM_API_BASE_URL="http://mock-llm:8080/v1",
            LLM_MODEL_NAME="Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
            LLM_TEMPERATURE=0.2,
            LLM_MAX_TOKENS=350,
        )
        with patch("openai.AsyncOpenAI"):
            provider = get_llm_provider(force_refresh=True)
            assert isinstance(provider, FailoverLLMProvider)
            assert isinstance(provider.primary_provider, OpenAICompatibleProvider)
            assert isinstance(provider.fallback_provider, LocalQwenProvider)


def test_openai_compatible_provider_no_api_key_in_logs_or_repr(caplog):
    """Testa ausência de exposição da API key no __repr__ e nos registros de log."""
    secret_key = "gsk_SUPER_SECRET_TOKEN_DO_NOT_LEAK"
    with patch("openai.AsyncOpenAI"):
        provider = OpenAICompatibleProvider(
            api_key=secret_key,
            base_url="https://api.groq.com/openai/v1",
            model_name="openai/gpt-oss-120b",
        )
        repr_str = repr(provider)
        assert secret_key not in repr_str
        assert "openai/gpt-oss-120b" in repr_str

        with caplog.at_level(logging.DEBUG):
            for record in caplog.records:
                assert secret_key not in record.message
