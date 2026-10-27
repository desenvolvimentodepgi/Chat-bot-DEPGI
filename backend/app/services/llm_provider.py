"""Módulo central de integração com Provedores de LLM (Large Language Models).

Suporta:
1. OpenAICompatibleProvider (usando AsyncOpenAI para Groq, vLLM, OpenAI, Ollama, etc.)
2. LocalQwenProvider (integração direta HTTP com llama.cpp / llama-server)
3. GeminiLLMProvider (integração com Google GenAI SDK)
4. FailoverLLMProvider (mecanismo resiliente de failover primário -> fallback)
5. Sanitização automática de raciocínio interno (<think>...</think>)
6. Proteção estrita contra vazamento de chaves de API em logs e __repr__
"""

import asyncio
import logging
import os
import re
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, cast

import httpx
import openai
from pydantic import BaseModel

from app.core.config import get_settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceções Customizadas do Sistema de LLM
# ---------------------------------------------------------------------------


class LLMProviderError(Exception):
    """Erro base para falhas do provedor LLM."""

    pass


class LLMTimeoutError(LLMProviderError):
    """Erro disparado quando o tempo limite de resposta do LLM é excedido."""

    pass


class LLMServerUnavailableError(LLMProviderError):
    """Erro disparado quando o servidor LLM está inacessível (5xx, 429, conexão)."""

    pass


class LLMEmptyResponseError(LLMProviderError):
    """Erro disparado quando o modelo retorna resposta em branco ou sem conteúdo textual."""

    pass


class LLMTruncatedResponseError(LLMProviderError):
    """A saída atingiu o limite de tokens e não pode ser aceita como completa."""

    pass


# ---------------------------------------------------------------------------
# Função Utilitária de Sanitização de Saída
# ---------------------------------------------------------------------------


def clean_llm_output(text: str) -> str:
    """Remove blocos de raciocínio interno <think>...</think> ou tags residuais da resposta."""
    if not text:
        return ""

    # 1. Remove blocos completos <think>...</think> (multilinha / DOTALL)
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)

    # 2. Remove tags de fechamento órfãs no início do texto ou após truncamento
    cleaned = re.sub(r"^.*?</think>", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"</think>", "", cleaned, flags=re.IGNORECASE)

    # 3. Remove tags de abertura órfãs restantes
    cleaned = re.sub(r"<think>", "", cleaned, flags=re.IGNORECASE)

    return cleaned.strip()


# ---------------------------------------------------------------------------
# Interface Base
# ---------------------------------------------------------------------------


class BaseLLMProvider(ABC):
    """Interface abstrata para provedores de LLM."""

    _model_name: str = ""
    provider_type: str = "base"
    last_provider_used: Optional[str] = None
    last_model_name: Optional[str] = None

    @property
    def model_name(self) -> str:
        """Nome do modelo do provedor."""
        return self._model_name

    @model_name.setter
    def model_name(self, value: str) -> None:
        self._model_name = value

    @abstractmethod
    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        """Gera resposta textual a partir de lista de mensagens no formato chat."""
        pass

    async def generate_structured(
        self,
        messages: List[Dict[str, str]],
        response_schema: type[BaseModel],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        """Mantém o protocolo por prompt dos provedores sem JSON Schema nativo."""
        return await self.generate(messages, temperature=temperature, max_tokens=max_tokens)


async def generate_structured_response(
    provider: BaseLLMProvider,
    messages: List[Dict[str, str]],
    response_schema: type[BaseModel],
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
) -> str:
    """Usa a capacidade declarada pelo provedor, aceitando adaptadores antigos."""
    structured = getattr(type(provider), "generate_structured", None)
    if structured is not None:
        return await structured(provider, messages, response_schema,
                                temperature=temperature, max_tokens=max_tokens)
    return await provider.generate(messages, temperature=temperature, max_tokens=max_tokens)


def _gemini_response_schema(model: type[BaseModel]) -> Dict[str, Any]:
    """Converte os contratos para o subconjunto Schema aceito pelo Gemini.

    Restrições como extra=forbid e limites de tamanho seguem obrigatórias no
    Pydantic local; o endpoint não aceita todas as palavras-chave JSON Schema.
    """
    schema = model.model_json_schema()
    definitions = schema.get("$defs", {})

    def expand(node: Dict[str, Any], references: tuple[str, ...] = ()) -> Dict[str, Any]:
        reference = node.get("$ref")
        if reference:
            if reference in references or not reference.startswith("#/$defs/"):
                raise ValueError("Contrato Gemini requer referências locais não recursivas.")
            return expand(definitions[reference.removeprefix("#/$defs/")], references + (reference,))
        result: Dict[str, Any] = {"type": node["type"].upper()}
        if "required" in node:
            result["required"] = node["required"]
        if "enum" in node:
            result["enum"] = node["enum"]
        if "properties" in node:
            result["properties"] = {name: expand(value, references)
                                    for name, value in node["properties"].items()}
        if "items" in node:
            result["items"] = expand(node["items"], references)
        return result

    return expand(schema)


# ---------------------------------------------------------------------------
# Provedor Local Qwen (via llama-server / HTTP OpenAI-compatible)
# ---------------------------------------------------------------------------


class LocalQwenProvider(BaseLLMProvider):
    """Provedor local para inferência em modelos Qwen via llama-server."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.LLM_API_BASE_URL).rstrip("/")
        self.model_name = model_name or settings.LLM_MODEL_NAME
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.LLM_LOCAL_TIMEOUT_SECONDS
        )
        self.temperature = temperature if temperature is not None else settings.LLM_TEMPERATURE
        self.max_tokens = max_tokens if max_tokens is not None else settings.LLM_MAX_TOKENS
        self.provider_type = "local"
        self.last_provider_used = "primary"
        self.last_model_name = self.model_name

    def __repr__(self) -> str:
        return f"<LocalQwenProvider model_name='{self.model_name}' base_url='{self.base_url}'>"

    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        if not messages:
            raise ValueError("A lista de mensagens não pode ser vazia.")

        temp = temperature if temperature is not None else self.temperature
        tokens = max_tokens if max_tokens is not None else self.max_tokens

        payload = {
            "model": self.model_name,
            "messages": messages,
            "temperature": temp,
            "max_tokens": tokens,
        }

        endpoint = f"{self.base_url}/chat/completions"

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(endpoint, json=payload)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.NetworkError) as exc:
            raise LLMServerUnavailableError(
                f"Servidor LLM local indisponível ({self.base_url}): {exc}"
            ) from exc
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"Tempo limite de geração excedido ({self.timeout_seconds}s)."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMServerUnavailableError(
                f"Erro de comunicação com servidor LLM local: {exc}"
            ) from exc

        if resp.status_code >= 400:
            raise LLMServerUnavailableError(
                f"Servidor LLM local retornou HTTP {resp.status_code}: {resp.text}"
            )

        try:
            data = resp.json()
            choices = data.get("choices", [])
            if not choices:
                raise LLMEmptyResponseError("O provedor retornou uma resposta textual em branco.")

            content = choices[0].get("message", {}).get("content", "")
            if not content or not content.strip():
                raise LLMEmptyResponseError("O provedor retornou uma resposta textual em branco.")

            cleaned = clean_llm_output(content)
            if not cleaned:
                raise LLMEmptyResponseError(
                    "O provedor retornou uma resposta textual em branco após sanitização."
                )

            self.last_model_name = self.model_name
            self.last_provider_used = "primary"
            return cleaned

        except LLMEmptyResponseError:
            raise
        except Exception as exc:
            raise LLMProviderError(f"Falha ao processar resposta do servidor LLM: {exc}") from exc


# ---------------------------------------------------------------------------
# Provedor Compatível com OpenAI (AsyncOpenAI / Groq / Ollama / etc.)
# ---------------------------------------------------------------------------


class OpenAICompatibleProvider(BaseLLMProvider):
    """Provedor padrão assíncrono para qualquer endpoint compatível com OpenAI (Groq, vLLM, etc.)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        connect_timeout_seconds: Optional[float] = None,
        max_retries: int = 0,
    ) -> None:
        settings = get_settings()
        key = api_key or settings.effective_llm_api_key
        if not key or not key.strip():
            raise ValueError("LLM_API_KEY é obrigatória para o provedor OpenAICompatibleProvider.")

        self.api_key = key.strip()
        self.base_url = (base_url or settings.effective_llm_base_url or "https://api.groq.com/openai/v1").rstrip("/")
        self.model_name = model_name or settings.effective_llm_model or "openai/gpt-oss-120b"
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.LLM_TIMEOUT_SECONDS
        )
        self.connect_timeout_seconds = (
            connect_timeout_seconds if connect_timeout_seconds is not None else min(5.0, self.timeout_seconds)
        )
        self.max_retries = max_retries
        self.temperature = temperature if temperature is not None else settings.LLM_TEMPERATURE
        self.max_tokens = max_tokens if max_tokens is not None else settings.LLM_MAX_TOKENS
        self.provider_type = "openai_compatible"
        self.last_provider_used = "primary"
        self.last_model_name = self.model_name

        self.http_timeout = openai.Timeout(
            timeout=self.timeout_seconds,
            connect=self.connect_timeout_seconds,
            read=self.timeout_seconds,
            write=self.timeout_seconds,
        )

        self.client = openai.AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.http_timeout,
            max_retries=self.max_retries,
        )

    def __repr__(self) -> str:
        # NUNCA exibe a chave da API no repr
        return f"OpenAICompatibleProvider(model_name='{self.model_name}', base_url='{self.base_url}', api_key='***')"

    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        if not messages:
            raise ValueError("A lista de mensagens não pode ser vazia.")

        temp = temperature if temperature is not None else self.temperature
        tokens = max_tokens if max_tokens is not None else self.max_tokens

        try:
            completion = await self.client.chat.completions.create(
                model=self.model_name,
                messages=cast(Any, messages),
                temperature=temp,
                max_tokens=tokens,
                timeout=self.http_timeout,
            )
        except openai.APITimeoutError as exc:
            logger.warning("Tempo limite de geração excedido no provedor LLM.")
            raise LLMTimeoutError("Tempo limite de geração excedido no provedor LLM.") from exc
        except openai.APIConnectionError as exc:
            logger.warning("Falha de conexão com o endpoint do provedor LLM.")
            raise LLMServerUnavailableError(
                "Falha de conexão com o provedor LLM. Serviço temporariamente indisponível."
            ) from exc
        except openai.AuthenticationError as exc:
            raise LLMProviderError(
                "Falha de autenticação no provedor LLM: credenciais inválidas ou expiradas."
            ) from exc
        except openai.RateLimitError as exc:
            raise LLMServerUnavailableError(
                "Limite de taxa/cota excedido no provedor LLM (429)."
            ) from exc
        except openai.InternalServerError as exc:
            raise LLMServerUnavailableError(
                "Servidor do provedor LLM indisponível (500)."
            ) from exc
        except openai.APIStatusError as exc:
            if exc.status_code in (429, 500, 502, 503, 504):
                raise LLMServerUnavailableError(
                    f"Provedor LLM temporariamente indisponível (HTTP {exc.status_code})."
                ) from exc
            raise LLMProviderError(
                f"Erro de status retornado pelo provedor LLM (HTTP {exc.status_code})."
            ) from exc
        except openai.APIError as exc:
            raise LLMProviderError(f"Erro na API do provedor LLM: {str(exc)}") from exc
        except Exception as exc:
            raise LLMProviderError(f"Erro inesperado ao gerar resposta LLM: {type(exc).__name__}") from exc

        if (
            not completion
            or not getattr(completion, "choices", None)
            or len(completion.choices) == 0
            or not completion.choices[0].message
            or not completion.choices[0].message.content
            or not completion.choices[0].message.content.strip()
        ):
            raise LLMEmptyResponseError("O provedor retornou uma resposta textual em branco.")

        raw_content = completion.choices[0].message.content
        cleaned = clean_llm_output(raw_content)
        if not cleaned:
            raise LLMEmptyResponseError(
                "O provedor retornou uma resposta textual em branco após sanitização."
            )

        self.last_model_name = self.model_name
        self.last_provider_used = "primary"
        return cleaned


# ---------------------------------------------------------------------------
# Provedor Groq (Compatibilidade Retroativa)
# ---------------------------------------------------------------------------


class GroqLLMProvider(OpenAICompatibleProvider):
    """Alias retrocompatível para OpenAICompatibleProvider com endpoint Groq."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        base_url: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> None:
        settings = get_settings()
        super().__init__(
            api_key=api_key or settings.GROQ_API_KEY or settings.LLM_API_KEY,
            base_url=base_url or settings.LLM_BASE_URL or "https://api.groq.com/openai/v1",
            model_name=model_name or settings.GROQ_MODEL or settings.LLM_MODEL or "openai/gpt-oss-120b",
            timeout_seconds=timeout_seconds if timeout_seconds is not None else settings.GROQ_TIMEOUT_SECONDS,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        self.provider_type = "groq"


# ---------------------------------------------------------------------------
# Provedor Google Gemini (google-genai SDK)
# ---------------------------------------------------------------------------


class GeminiLLMProvider(BaseLLMProvider):
    """Provedor para Google Gemini utilizando a SDK oficial google-genai."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> None:
        settings = get_settings()
        key = api_key or settings.GEMINI_API_KEY
        if not key or not key.strip():
            raise ValueError("GEMINI_API_KEY é obrigatória para o provedor GeminiLLMProvider.")

        self.api_key = key.strip()
        self.model_name = model_name or settings.GEMINI_MODEL or "gemini-flash-latest"
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.GEMINI_TIMEOUT_SECONDS
        )
        self.temperature = temperature if temperature is not None else settings.LLM_TEMPERATURE
        self.max_tokens = max_tokens if max_tokens is not None else settings.LLM_MAX_TOKENS
        self.provider_type = "gemini"
        self.last_provider_used = "primary"
        self.last_model_name = self.model_name

        try:
            from google import genai

            self.client = genai.Client(api_key=self.api_key)
        except Exception:
            self.client = None

    def __repr__(self) -> str:
        return f"<GeminiLLMProvider model_name='{self.model_name}' api_key='***'>"

    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        return await self._generate(messages, temperature, max_tokens)

    async def generate_structured(
        self,
        messages: List[Dict[str, str]],
        response_schema: type[BaseModel],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        return await self._generate(messages, temperature, max_tokens, response_schema)

    async def _generate(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float],
        max_tokens: Optional[int],
        response_schema: Optional[type[BaseModel]] = None,
    ) -> str:
        if not messages:
            raise ValueError("A lista de mensagens não pode ser vazia.")

        try:
            from google import genai
            from google.genai import types as genai_types

            client = self.client or genai.Client(api_key=self.api_key)
            system_instruction = "\n\n".join(
                m["content"] for m in messages if m.get("role") == "system"
            ) or None
            contents = [genai_types.Content(
                role="model" if m.get("role") == "assistant" else "user",
                parts=[genai_types.Part.from_text(text=m["content"])],
            ) for m in messages if m.get("role") != "system"]
            tokens = max_tokens if max_tokens is not None else self.max_tokens
            structured_config: Dict[str, Any] = {}
            if response_schema is not None:
                # O teto inclui raciocínio e JSON final; 256 tokens pode truncar
                # até a verificação de uma única citação em modelos thinking.
                tokens = max(tokens, 2048)
                structured_config = {
                    "response_mime_type": "application/json",
                    "response_schema": _gemini_response_schema(response_schema),
                }
                if (self.model_name.startswith("gemini-3")
                        or self.model_name == "gemini-flash-latest"):
                    structured_config["thinking_config"] = genai_types.ThinkingConfig(
                        thinking_level="low",
                    )
                elif self.model_name.startswith("gemini-2.5-flash"):
                    structured_config["thinking_config"] = genai_types.ThinkingConfig(
                        thinking_budget=0,
                    )
            config = genai_types.GenerateContentConfig(
                temperature=temperature if temperature is not None else self.temperature,
                max_output_tokens=tokens,
                system_instruction=system_instruction,
                http_options=genai_types.HttpOptions(timeout=int(self.timeout_seconds * 1000)),
                **structured_config,
            )

            # Chamada assíncrona ou síncrona tratada
            if hasattr(client, "aio") and hasattr(client.aio, "models"):
                response = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=self.model_name, contents=contents, config=config,
                    ),
                    timeout=self.timeout_seconds,
                )
            else:
                loop = asyncio.get_running_loop()
                response = await asyncio.wait_for(
                    loop.run_in_executor(
                        None,
                        lambda: client.models.generate_content(
                            model=self.model_name, contents=contents, config=config,
                        ),
                    ),
                    timeout=self.timeout_seconds,
                )

        except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
            raise LLMTimeoutError("Tempo limite de geração excedido no Gemini.") from exc
        except Exception as exc:
            err_str = str(exc).lower()
            if "402" in err_str or "credits depleted" in err_str or "quota" in err_str or "429" in err_str:
                raise LLMServerUnavailableError(
                    "Limite de cota ou créditos excedido no Gemini (HTTP 402/429)."
                ) from exc
            if "404" in err_str or "not found" in err_str:
                raise LLMProviderError(
                    f"Modelo Gemini '{self.model_name}' não encontrado ou indisponível (HTTP 404)."
                ) from exc
            raise LLMProviderError(f"Erro na API Gemini ({type(exc).__name__}).") from exc

        candidates = getattr(response, "candidates", None)
        if isinstance(candidates, list) and candidates:
            finish = getattr(candidates[0], "finish_reason", None)
            finish_reason = str(getattr(finish, "value", finish) or "UNKNOWN")
            usage = getattr(response, "usage_metadata", None)
            # Sem prompts, documentos, rascunhos ou chaves nos registros.
            logger.info(
                "Gemini: contrato=%s término=%s tokens_saida=%s tokens_raciocinio=%s",
                response_schema.__name__ if response_schema else "text",
                finish_reason,
                getattr(usage, "candidates_token_count", None),
                getattr(usage, "thoughts_token_count", None),
            )
            if finish_reason == "MAX_TOKENS":
                raise LLMTruncatedResponseError("Resposta Gemini truncada pelo limite de tokens.")

        text = getattr(response, "text", "")
        if not text or not str(text).strip():
            raise LLMEmptyResponseError("O provedor retornou uma resposta textual em branco.")

        cleaned = clean_llm_output(text)
        if not cleaned:
            raise LLMEmptyResponseError(
                "O provedor retornou uma resposta textual em branco após sanitização."
            )

        self.last_model_name = self.model_name
        self.last_provider_used = "primary"
        return cleaned


# ---------------------------------------------------------------------------
# Provedor com Failover Resiliente (Self-Healing)
# ---------------------------------------------------------------------------


class FailoverLLMProvider(BaseLLMProvider):
    """Encapsula provedor primário e fallback automático com preservação de auditoria."""

    def __init__(
        self,
        primary_provider: BaseLLMProvider,
        fallback_provider: BaseLLMProvider,
    ) -> None:
        self.primary_provider = primary_provider
        self.fallback_provider = fallback_provider
        self.provider_type = "failover"
        self.last_provider_used: Optional[str] = None
        self.last_model_name: Optional[str] = None

    @property
    def model_name(self) -> str:
        return self.primary_provider.model_name

    @model_name.setter
    def model_name(self, value: str) -> None:
        self.primary_provider.model_name = value

    def __repr__(self) -> str:
        return (
            f"<FailoverLLMProvider primary={repr(self.primary_provider)} "
            f"fallback={repr(self.fallback_provider)}>"
        )

    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        return await self._generate(messages, temperature, max_tokens)

    async def generate_structured(
        self,
        messages: List[Dict[str, str]],
        response_schema: type[BaseModel],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        return await self._generate(messages, temperature, max_tokens, response_schema)

    async def _generate(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float],
        max_tokens: Optional[int],
        response_schema: Optional[type[BaseModel]] = None,
    ) -> str:
        async def call(provider: BaseLLMProvider) -> str:
            if response_schema is not None:
                return await generate_structured_response(
                    provider, messages, response_schema,
                    temperature=temperature, max_tokens=max_tokens,
                )
            return await provider.generate(messages, temperature=temperature, max_tokens=max_tokens)

        try:
            result = await call(self.primary_provider)
            self.last_provider_used = "primary"
            self.last_model_name = getattr(self.primary_provider, "last_model_name", None) or self.primary_provider.model_name
            return result
        except (LLMServerUnavailableError, LLMTimeoutError, LLMEmptyResponseError, LLMProviderError) as primary_exc:
            logger.warning(
                "Falha no provedor primário (%s). Acionando fallback...",
                type(primary_exc).__name__,
            )
            try:
                result = await call(self.fallback_provider)
                self.last_provider_used = "fallback"
                self.last_model_name = getattr(self.fallback_provider, "last_model_name", None) or self.fallback_provider.model_name
                return result
            except Exception as fallback_exc:
                logger.error(
                    "Falha também no provedor de fallback (%s).",
                    type(fallback_exc).__name__,
                )
                raise fallback_exc from primary_exc


# ---------------------------------------------------------------------------
# Fábrica Singleton
# ---------------------------------------------------------------------------

_cached_provider: Optional[BaseLLMProvider] = None


def get_llm_provider(force_refresh: bool = False) -> BaseLLMProvider:
    """Fábrica para instanciar o provedor LLM configurado nas variáveis de ambiente."""
    global _cached_provider
    if _cached_provider is not None and not force_refresh:
        return _cached_provider

    settings = get_settings()
    provider_type = (settings.LLM_PROVIDER or "openai_compatible").lower().strip()

    if provider_type == "local":
        primary = LocalQwenProvider(
            base_url=settings.LLM_API_BASE_URL,
            model_name=settings.LLM_MODEL_NAME,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
            temperature=settings.LLM_TEMPERATURE,
            max_tokens=settings.LLM_MAX_TOKENS,
        )
        if hasattr(settings, "LLM_FALLBACK_API_BASE_URL") and settings.LLM_FALLBACK_API_BASE_URL:
            fallback = LocalQwenProvider(
                base_url=settings.LLM_FALLBACK_API_BASE_URL,
                model_name=settings.LLM_FALLBACK_MODEL_NAME,
                timeout_seconds=settings.LLM_FALLBACK_TIMEOUT_SECONDS,
                temperature=settings.LLM_TEMPERATURE,
                max_tokens=settings.LLM_MAX_TOKENS,
            )
            _cached_provider = FailoverLLMProvider(
                primary_provider=primary, fallback_provider=fallback
            )
        else:
            _cached_provider = primary

    elif provider_type == "gemini":
        primary = GeminiLLMProvider(
            api_key=settings.GEMINI_API_KEY,
            model_name=settings.GEMINI_MODEL,
            timeout_seconds=settings.GEMINI_TIMEOUT_SECONDS,
            temperature=settings.LLM_TEMPERATURE,
            max_tokens=settings.LLM_MAX_TOKENS,
        )
        fallback = LocalQwenProvider(
            base_url=settings.LLM_API_BASE_URL,
            model_name=settings.LLM_MODEL_NAME,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
            temperature=settings.LLM_TEMPERATURE,
            max_tokens=settings.LLM_MAX_TOKENS,
        )
        _cached_provider = FailoverLLMProvider(
            primary_provider=primary, fallback_provider=fallback
        )

    elif provider_type in ("openai_compatible", "groq"):
        primary = OpenAICompatibleProvider(
            api_key=settings.effective_llm_api_key,
            base_url=settings.effective_llm_base_url,
            model_name=settings.effective_llm_model,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
            connect_timeout_seconds=min(5.0, settings.LLM_TIMEOUT_SECONDS),
            max_retries=0,
            temperature=settings.LLM_TEMPERATURE,
            max_tokens=settings.LLM_MAX_TOKENS,
        )
        if getattr(settings, "LLM_FALLBACK_ENABLED", False):
            fallback = LocalQwenProvider(
                base_url=settings.LLM_API_BASE_URL,
                model_name=settings.LLM_MODEL_NAME,
                timeout_seconds=settings.LLM_FALLBACK_TIMEOUT_SECONDS,
                temperature=settings.LLM_TEMPERATURE,
                max_tokens=settings.LLM_MAX_TOKENS,
            )
            _cached_provider = FailoverLLMProvider(
                primary_provider=primary, fallback_provider=fallback
            )
        else:
            _cached_provider = primary

    else:
        raise ValueError(f"Provedor LLM '{settings.LLM_PROVIDER}' não suportado.")

    return _cached_provider
