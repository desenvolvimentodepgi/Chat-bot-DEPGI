"""Contratos Gemini reais no SDK, com transporte e documentos simulados."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from google.genai import types

from app.models.attribution import AnswerDraft, SupportVerdict
from app.services.llm_provider import (
    FailoverLLMProvider, GeminiLLMProvider, LLMProviderError,
    LLMTimeoutError, LLMTruncatedResponseError, LocalQwenProvider,
    OpenAICompatibleProvider, generate_structured_response,
    _gemini_response_schema,
)
from app.services.rag_service import RagService


def sdk_response(text, finish="STOP"):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(
            content=types.Content(role="model", parts=[types.Part.from_text(text=text)]),
            finish_reason=finish,
        )],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            candidates_token_count=30, thoughts_token_count=12,
        ),
    )


@pytest.fixture
def gemini():
    with patch("google.genai.Client") as client_class:
        client_class.return_value.aio.models.generate_content = AsyncMock()
        provider = GeminiLLMProvider(
            api_key="synthetic-google-key", model_name="gemini-3.8-flash",
            timeout_seconds=20, max_tokens=350,
        )
        yield provider


@pytest.mark.anyio
@pytest.mark.parametrize("schema,budget", [(AnswerDraft, 1200), (SupportVerdict, 256)])
async def test_native_schema_system_role_and_budget(gemini, schema, budget):
    gemini.client.aio.models.generate_content.return_value = sdk_response(
        '{"claims":[]}' if schema is AnswerDraft else '{"checks":[]}',
    )
    await generate_structured_response(gemini, [
        {"role": "system", "content": "Contrato institucional"},
        {"role": "user", "content": "Dados simulados"},
    ], schema, max_tokens=budget, temperature=0)
    kwargs = gemini.client.aio.models.generate_content.call_args.kwargs
    config = kwargs["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_schema == _gemini_response_schema(schema)
    assert config.system_instruction == "Contrato institucional"
    assert config.max_output_tokens == 2048
    assert config.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert config.http_options.timeout == 20000
    assert kwargs["contents"][0].role == "user"
    assert kwargs["contents"][0].parts[0].text == "Dados simulados"


@pytest.mark.anyio
async def test_unstructured_generation_keeps_requested_budget(gemini):
    gemini.client.aio.models.generate_content.return_value = sdk_response("Texto")
    assert await gemini.generate([{"role": "user", "content": "Olá"}], max_tokens=100) == "Texto"
    config = gemini.client.aio.models.generate_content.call_args.kwargs["config"]
    assert config.max_output_tokens == 100
    assert config.response_json_schema is None


@pytest.mark.anyio
async def test_gemini_25_flash_uses_compatible_thinking_config(gemini):
    gemini.model_name = "gemini-2.5-flash"
    gemini.client.aio.models.generate_content.return_value = sdk_response('{"checks":[]}')
    await gemini.generate_structured([{"role": "user", "content": "Dados"}], SupportVerdict)
    thinking = gemini.client.aio.models.generate_content.call_args.kwargs["config"].thinking_config
    assert thinking.thinking_budget == 0
    assert thinking.thinking_level is None


@pytest.mark.anyio
async def test_truncation_rejects_even_valid_looking_json_without_logging_text(gemini, caplog):
    secret = "synthetic-private-document"
    gemini.client.aio.models.generate_content.return_value = sdk_response(
        '{"claims":[]}', finish="MAX_TOKENS",
    )
    with caplog.at_level("INFO"), pytest.raises(LLMTruncatedResponseError):
        await gemini.generate_structured([{"role": "user", "content": secret}], AnswerDraft)
    assert "MAX_TOKENS" in caplog.text and "AnswerDraft" in caplog.text
    assert secret not in caplog.text and gemini.api_key not in caplog.text
    assert '{"claims"' not in caplog.text


@pytest.mark.anyio
async def test_timeout_is_mapped_without_exposing_provider_detail(gemini):
    gemini.client.aio.models.generate_content.side_effect = asyncio.TimeoutError("private-detail")
    with pytest.raises(LLMTimeoutError) as error:
        await gemini.generate_structured([{"role": "user", "content": "Dados"}], SupportVerdict)
    assert "private-detail" not in str(error.value)


@pytest.mark.anyio
async def test_api_error_does_not_leak_credentials(gemini):
    gemini.client.aio.models.generate_content.side_effect = RuntimeError(gemini.api_key)
    with pytest.raises(LLMProviderError) as error:
        await gemini.generate_structured([{"role": "user", "content": "Dados"}], SupportVerdict)
    assert gemini.api_key not in str(error.value)


@pytest.mark.anyio
@pytest.mark.parametrize("supported,invalid", [(True, False), (False, False), (True, True)])
async def test_rag_uses_both_schemas_through_failover_and_keeps_semantic_checks(gemini, supported, invalid):
    quote = "A missão é integrar o planejamento institucional."
    draft = json.dumps({"claims": [{"text": quote, "citations": [
        {"evidence_id": "1", "quote": quote},
    ]}]})
    verification = (json.dumps({"checks": [{"citation_id": "C1", "supported": supported}]})
                    if not invalid else '{"checks":[{"citation_id":"C1","supported":"true"}]}')
    gemini.client.aio.models.generate_content.side_effect = [sdk_response(draft), sdk_response(verification)]
    fallback = LocalQwenProvider(base_url="http://unused.invalid/v1")
    fallback.generate = AsyncMock()
    provider = FailoverLLMProvider(gemini, fallback)
    ingestion = MagicMock()
    ingestion.search_similar_chunks = AsyncMock(return_value=[{
        "id": "synthetic-ppt", "file_name": "Missão.pptx", "slide_number": 1,
        "content": quote, "similarity": 0.89,
    }])
    result = await RagService(ingestion_service=ingestion, llm_provider=provider).answer_query("Qual a missão?")
    assert gemini.client.aio.models.generate_content.await_count == 2
    configs = [call.kwargs["config"] for call in gemini.client.aio.models.generate_content.call_args_list]
    assert [c.response_schema for c in configs] == [_gemini_response_schema(AnswerDraft), _gemini_response_schema(SupportVerdict)]
    if invalid:
        assert result.attribution.reason == "invalid_verification_contract"
        assert result.sources == []
    elif supported:
        assert result.grounding_status == "answered"
        assert result.answer == quote
        assert result.sources[0].support_status == "verified"
        assert result.model_name == "gemini-3.8-flash"
    else:
        assert result.grounding_status == "unanswered"
        assert result.attribution.reason == "unsupported_claim"
        assert result.sources == []
    fallback.generate.assert_not_awaited()


@pytest.mark.anyio
async def test_truncated_gemini_can_still_fall_back_to_local(gemini):
    gemini.client.aio.models.generate_content.return_value = sdk_response('{"checks":', "MAX_TOKENS")
    fallback = LocalQwenProvider(base_url="http://unused.invalid/v1")
    fallback.generate = AsyncMock(return_value='{"checks":[]}')
    provider = FailoverLLMProvider(gemini, fallback)
    assert await generate_structured_response(
        provider, [{"role": "user", "content": "Dados"}], SupportVerdict, max_tokens=256,
    ) == '{"checks":[]}'
    assert provider.last_provider_used == "fallback"
    fallback.generate.assert_awaited_once_with(
        [{"role": "user", "content": "Dados"}], temperature=None, max_tokens=256,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("base_url", ["https://api.groq.com/openai/v1", "http://localhost:11434/v1"])
async def test_groq_and_ollama_keep_the_openai_compatible_request(base_url):
    with patch("openai.AsyncOpenAI"):
        provider = OpenAICompatibleProvider(api_key="synthetic-key", base_url=base_url, model_name="synthetic-model")
        provider.client.chat.completions.create = AsyncMock(return_value=MagicMock(
            choices=[MagicMock(message=MagicMock(content='{"checks":[]}'))],
        ))
        result = await generate_structured_response(
            provider, [{"role": "user", "content": "Contrato JSON"}], SupportVerdict, max_tokens=256,
        )
        assert result == '{"checks":[]}'
        kwargs = provider.client.chat.completions.create.call_args.kwargs
        assert kwargs["max_tokens"] == 256
        assert "response_format" not in kwargs
        assert kwargs["messages"] == [{"role": "user", "content": "Contrato JSON"}]


def test_endpoint_schema_uses_supported_types_and_keeps_nested_required_fields():
    schema = _gemini_response_schema(AnswerDraft)
    claim = schema["properties"]["claims"]["items"]
    reference = claim["properties"]["citations"]["items"]
    assert schema["type"] == "OBJECT" and schema["required"] == ["claims"]
    assert claim["required"] == ["text", "citations"]
    assert reference["required"] == ["evidence_id", "quote"]
    serialized = json.dumps(schema)
    assert "$ref" not in serialized and "$defs" not in serialized
    assert "additionalProperties" not in serialized and "maxLength" not in serialized
    check = _gemini_response_schema(SupportVerdict)["properties"]["checks"]["items"]
    assert check["properties"]["supported"]["type"] == "BOOLEAN"
