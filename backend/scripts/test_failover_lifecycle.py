"""Teste de integração do ciclo completo de failover e recuperação (self-healing)

dos modelos locais Qwen3 4B (principal) e Qwen3 1.7B (fallback).

Fases:
1. Estado normal: Qwen3 4B ativo -> Resposta gerada pelo provedor 'primary'
2. Falha induzida: emserh-bot-llm parado -> Failover automático para 'fallback' (Qwen3 1.7B)
3. Recuperação: emserh-bot-llm reiniciado -> Restabelecimento automático do provedor 'primary'
"""

import asyncio
import json
import os
import subprocess
import sys
import time
from unittest.mock import AsyncMock
import httpx

sys.path.insert(0, os.path.abspath("backend"))

from app.services.llm_provider import get_llm_provider, FailoverLLMProvider
from app.services.rag_service import RagService

SYNTHETIC_CHUNKS = [
    {
        "id": "c1",
        "file_name": "MAN-0004-Infraestrutura_TI.pdf",
        "page_number": 5,
        "sheet_name": None,
        "slide_number": None,
        "content": "Os backups completos dos servidores corporativos são executados diariamente às 23h pela equipe de infraestrutura de TI.",
        "similarity": 0.92,
        "method": "native",
        "web_view_link": None
    }
]

TEST_QUERY = "Qual o horário da execução dos backups dos servidores?"


def check_health(url: str) -> bool:
    try:
        r = httpx.get(url, timeout=3.0)
        return r.status_code == 200 and r.json().get("status") == "ok"
    except Exception:
        return False


def run_docker_command(args: list[str]) -> str:
    res = subprocess.run(["docker"] + args, capture_output=True, text=True, check=True)
    return res.stdout.strip()


async def execute_rag_query(step_name: str) -> dict:
    print(f"\n[{step_name}] Executando query: '{TEST_QUERY}'")
    mock_ingest = AsyncMock()
    mock_ingest.search_similar_chunks.return_value = SYNTHETIC_CHUNKS

    # Utiliza a fábrica oficial get_llm_provider() que instancia FailoverLLMProvider
    provider = get_llm_provider()
    rag = RagService(ingestion_service=mock_ingest, llm_provider=provider)

    start = time.perf_counter()
    resp = await rag.answer_query(TEST_QUERY)
    latency = time.perf_counter() - start

    print(f"[{step_name}] Status: {resp.grounding_status} | Provider: {resp.provider_used} | Model: {resp.model_name}")
    print(f"[{step_name}] Latência: {latency:.3f}s")
    print(f"[{step_name}] Resposta:\n  {resp.answer}")

    return {
        "fase": step_name,
        "latencia_s": round(latency, 3),
        "grounding_status": resp.grounding_status,
        "provider_used": resp.provider_used,
        "model_name": resp.model_name,
        "fontes": [s.model_dump() for s in resp.sources],
        "resposta": resp.answer,
    }


async def main():
    print("=" * 80)
    print("INICIANDO TESTE DE INTEGRAÇÃO DE FAILOVER E RECUPERAÇÃO")
    print("=" * 80)

    # 1. Validação inicial de saúde
    h8080 = check_health("http://localhost:8080/health")
    h8081 = check_health("http://localhost:8081/health")
    print(f"Healthcheck Inicial -> 8080 (Qwen3 4B): {'OK' if h8080 else 'DOWN'} | 8081 (Qwen3 1.7B): {'OK' if h8081 else 'DOWN'}")
    assert h8080, "Porta 8080 deve estar ativa no início do teste."
    assert h8081, "Porta 8081 deve estar ativa no início do teste."

    # 2. Fase 1: Consulta normal no Qwen3 4B
    fase1 = await execute_rag_query("FASE 1 - Modelo Principal Ativo")
    assert fase1["provider_used"] == "primary", f"Esperado 'primary', obtido '{fase1['provider_used']}'"
    assert "23h" in fase1["resposta"], "Resposta da Fase 1 deve conter '23h'"

    # 3. Fase 2: Parada de emserh-bot-llm e teste de fallback
    print("\nParando container emserh-bot-llm...")
    run_docker_command(["stop", "emserh-bot-llm"])
    time.sleep(2)
    assert not check_health("http://localhost:8080/health"), "Porta 8080 deve estar inativa após parada do container."

    fase2 = await execute_rag_query("FASE 2 - Modelo Principal Inativo (Failover para 1.7B)")
    assert fase2["provider_used"] == "fallback", f"Esperado 'fallback', obtido '{fase2['provider_used']}'"
    assert "23h" in fase2["resposta"], "Resposta da Fase 2 deve conter '23h'"
    assert "<think>" not in fase2["resposta"] and "</think>" not in fase2["resposta"], "Sem tags residuais"

    # 4. Fase 3: Reinício de emserh-bot-llm e retorno ao modelo principal
    print("\nReiniciando container emserh-bot-llm...")
    run_docker_command(["start", "emserh-bot-llm"])

    print("Aguardando emserh-bot-llm atingir estado saudável...")
    for _ in range(30):
        if check_health("http://localhost:8080/health"):
            print("emserh-bot-llm está saudável novamente!")
            break
        time.sleep(2)
    assert check_health("http://localhost:8080/health"), "Porta 8080 deve estar saudável após reinício."

    fase3 = await execute_rag_query("FASE 3 - Recuperação do Modelo Principal")
    assert fase3["provider_used"] == "primary", f"Esperado 'primary', obtido '{fase3['provider_used']}'"
    assert "23h" in fase3["resposta"], "Resposta da Fase 3 deve conter '23h'"

    results = {
        "fase1_principal": fase1,
        "fase2_fallback": fase2,
        "fase3_recuperacao": fase3,
    }

    with open("failover_lifecycle_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 80)
    print("CICLO DE FAILOVER E RECUPERAÇÃO CONCLUÍDO COM 100% DE SUCESSO!")
    print("Resultados salvos em failover_lifecycle_results.json")
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
