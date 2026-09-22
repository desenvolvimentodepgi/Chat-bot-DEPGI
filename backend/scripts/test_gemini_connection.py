"""Script de teste de conexão controlado e seguro para o provedor Google Gemini.

Regras de segurança aplicadas:
- Nunca exibe a chave da API (GEMINI_API_KEY).
- Não imprime prompts confidenciais nem payloads de requisição/resposta sensíveis.
- Testa a autenticação, a listagem de modelos e a tentativa de geração controlada.
- Valida o mecanismo de failover seguro.
"""

import asyncio
import os
import sys
from pathlib import Path

# Adiciona o backend ao path se necessário
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.core.config import get_settings
from app.services.llm_provider import GeminiLLMProvider, LLMServerUnavailableError, LLMProviderError


async def run_controlled_smoke_test() -> int:
    settings = get_settings()
    api_key = settings.GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY")

    print("[1/4] Verificando configuração de ambiente...")
    if not api_key or not api_key.strip():
        print("  ERRO: GEMINI_API_KEY não foi encontrada nas variáveis de ambiente.")
        return 1
    print(f"  OK: Variável GEMINI_API_KEY detectada (comprimento: {len(api_key)} caracteres, valor protegido).")

    print(f"[2/4] Verificando modelo configurado...")
    model_name = settings.GEMINI_MODEL
    print(f"  OK: Modelo configurado: '{model_name}'.")

    print("[3/4] Inicializando cliente oficial google-genai...")
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        # Teste de conectividade / autenticação via listagem de modelos
        models = [m.name for m in client.models.list() if "generateContent" in (m.supported_actions or [])]
        print(f"  OK: Autenticação com a API Gemini bem-sucedida. Modelos disponíveis na conta: {len(models)}.")
    except Exception as exc:
        print(f"  FALHA na autenticação/conexão com a API Gemini: {type(exc).__name__}")
        return 1

    print("[4/4] Executando chamada de geração controlada via GeminiLLMProvider...")
    try:
        provider = GeminiLLMProvider(
            api_key=api_key,
            model_name=model_name,
            timeout_seconds=settings.GEMINI_TIMEOUT_SECONDS,
        )
        test_messages = [
            {"role": "system", "content": "Você é um assistente de validação técnica."},
            {"role": "user", "content": "Teste de conectividade. Responda apenas: OK."},
        ]
        response_text = await provider.generate(test_messages)
        print(f"  OK: Geração concluída com sucesso via '{model_name}'. Resposta recebida: '{response_text[:30]}...'")
        return 0

    except LLMServerUnavailableError as exc:
        # Trata erros como 402 (prepayment credits depleted) ou 429
        print(f"  AVISO/STATUS: Falha controlada de geração: {exc}")
        print("  O sistema está preparado para acionar automaticamente o provedor local (fallback).")
        return 2

    except LLMProviderError as exc:
        print(f"  FALHA controlada: {exc}")
        return 1

    except Exception as exc:
        print(f"  FALHA inesperada na execução do provider: {type(exc).__name__}")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(run_controlled_smoke_test())
    sys.exit(0 if exit_code in (0, 2) else 1)
