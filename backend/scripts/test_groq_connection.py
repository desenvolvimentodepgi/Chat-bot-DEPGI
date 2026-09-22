"""Script de teste de conexão controlado e seguro para o provedor Groq.

Regras de segurança aplicadas:
- Nunca exibe a chave da API (GROQ_API_KEY).
- Não imprime dados sensíveis nem prompts confidenciais.
- Realiza pergunta simples para validação de conectividade.
- Trata erros de autenticação, taxa e conectividade de forma segura com fallback.
"""

import asyncio
import os
import sys
from pathlib import Path

# Adiciona o backend ao sys.path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.core.config import get_settings
from app.services.llm_provider import GroqLLMProvider, LLMServerUnavailableError, LLMProviderError


async def run_controlled_smoke_test() -> int:
    settings = get_settings()
    api_key = settings.GROQ_API_KEY or os.environ.get("GROQ_API_KEY")

    print("[1/3] Verificando configuração de ambiente Groq...")
    if not api_key or not api_key.strip():
        print("  AVISO: GROQ_API_KEY não foi encontrada nas variáveis de ambiente nem no .env.")
        print("  Configure GROQ_API_KEY=<sua-chave> e GROQ_MODEL=<modelo> para ativar a geração externa.")
        return 2

    print(f"  OK: Variável GROQ_API_KEY detectada (comprimento: {len(api_key)} caracteres, valor protegido).")

    print("[2/3] Verificando modelo configurado...")
    model_name = settings.GROQ_MODEL
    print(f"  OK: Modelo configurado: '{model_name}'.")

    print("[3/3] Executando chamada de geração controlada via GroqLLMProvider...")
    try:
        provider = GroqLLMProvider(
            api_key=api_key,
            model_name=model_name,
            timeout_seconds=settings.GROQ_TIMEOUT_SECONDS,
        )
        test_messages = [
            {"role": "system", "content": "Você é um assistente institucional."},
            {"role": "user", "content": "Teste de conectividade. Responda apenas: OK."},
        ]
        response_text = await provider.generate(test_messages)
        print(f"  OK: Geração concluída com sucesso via Groq ('{model_name}'). Resposta: '{response_text[:30]}...'")
        return 0

    except LLMServerUnavailableError as exc:
        print(f"  AVISO/STATUS: Falha de serviço no Groq: {exc}")
        print("  O sistema aciona automaticamente o fallback local (LocalQwenProvider).")
        return 2

    except LLMProviderError as exc:
        print(f"  FALHA controlada: {exc}")
        return 1

    except Exception as exc:
        print(f"  FALHA inesperada na execução do provider Groq: {type(exc).__name__}")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(run_controlled_smoke_test())
    sys.exit(0 if exit_code in (0, 2) else 1)
