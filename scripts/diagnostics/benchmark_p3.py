"""Benchmark de Latência, Memória e Concorrência - Frente P3.

Mede de forma não destrutiva:
1. Baseline de Hardware e Configuração
2. Cold Start (restart, readiness, 1ª inferência fria, 2ª inferência aquecida)
3. 10 Consultas Sequenciais Aquecidas (métricas completas de tempo, tokens, RAM, CPU)
4. Concorrência (2 e 3 requisições simultâneas com parallel=1)
"""

import argparse
import asyncio
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

# Adiciona o diretório backend ao sys.path
backend_dir = Path(__file__).resolve().parents[2] / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import httpx
from app.services.llm_provider import (
    LLMEmptyResponseError,
    LLMProviderError,
    LLMServerUnavailableError,
    LLMTimeoutError,
    LocalQwenProvider,
)
from app.services.rag_service import RagService


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_host_ram() -> Dict[str, Any]:
    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
    total_gb = round(stat.ullTotalPhys / (1024**3), 2)
    avail_gb = round(stat.ullAvailPhys / (1024**3), 2)
    used_gb = round(total_gb - avail_gb, 2)
    return {
        "total_gb": total_gb,
        "avail_gb": avail_gb,
        "used_gb": used_gb,
        "load_pct": stat.dwMemoryLoad,
    }


def get_container_stats() -> Dict[str, str]:
    try:
        out = subprocess.check_output(
            ["docker", "stats", "emserh-bot-llm", "--no-stream", "--format", "{{.MemUsage}}||{{.CPUPerc}}"],
            text=True,
            timeout=5,
        ).strip()
        if "||" in out:
            mem, cpu = out.split("||")
            return {"mem": mem.strip(), "cpu": cpu.strip()}
    except Exception:
        pass
    return {"mem": "N/A", "cpu": "N/A"}


class CPUMonitor:
    def __init__(self, interval: float = 0.5):
        self.interval = interval
        self.stop_flag = False
        self.peak_cpu_pct = 0.0
        self.peak_mem = ""
        self.samples: List[float] = []
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.stop_flag = False
        self.thread.start()

    def _run(self):
        while not self.stop_flag:
            try:
                out = subprocess.check_output(
                    ["docker", "stats", "emserh-bot-llm", "--no-stream", "--format", "{{.CPUPerc}}||{{.MemUsage}}"],
                    text=True,
                    timeout=3,
                ).strip()
                if "||" in out:
                    cpu_str, mem_str = out.split("||")
                    cpu_val = float(cpu_str.replace("%", "").strip())
                    self.samples.append(cpu_val)
                    if cpu_val > self.peak_cpu_pct:
                        self.peak_cpu_pct = cpu_val
                    self.peak_mem = mem_str.strip()
            except Exception:
                pass
            time.sleep(self.interval)

    def stop(self) -> Dict[str, Any]:
        self.stop_flag = True
        self.thread.join(timeout=3)
        avg_cpu = round(sum(self.samples) / len(self.samples), 1) if self.samples else 0.0
        return {
            "peak_container_cpu": f"{self.peak_cpu_pct:.1f}%",
            "avg_container_cpu": f"{avg_cpu:.1f}%",
            "peak_container_mem": self.peak_mem,
        }


class InstrumentedQwenProvider(LocalQwenProvider):
    """Provedor instrumentado que captura tokens e timings do llama-server sem alterar comportamento."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.last_stats: Dict[str, Any] = {}

    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        if not messages:
            raise ValueError("A lista de mensagens para o LLM não pode ser vazia.")

        endpoint = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model_name,
            "messages": messages,
            "temperature": temperature if temperature is not None else self.default_temperature,
            "max_tokens": max_tokens if max_tokens is not None else self.default_max_tokens,
            "stream": False,
        }

        t0 = time.perf_counter()
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(endpoint, json=payload)
            wall_duration = time.perf_counter() - t0

            http_status = resp.status_code
            data = resp.json() if http_status == 200 else {}
            usage = data.get("usage", {})
            timings = data.get("timings", {})

            self.last_stats = {
                "http_status": http_status,
                "llm_wall_s": round(wall_duration, 2),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "prompt_eval_ms": timings.get("prompt_ms"),
                "eval_ms": timings.get("predicted_ms"),
            }

            if http_status == 200:
                choices = data.get("choices", [])
                if not choices:
                    raise LLMEmptyResponseError("Servidor retornou lista de choices vazia.")

                raw_content = choices[0].get("message", {}).get("content", "")
                cleaned_content = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL).strip()
                if not cleaned_content:
                    raise LLMEmptyResponseError("O modelo retornou uma resposta textual em branco.")
                return cleaned_content

            elif http_status in (404, 502, 503, 504):
                raise LLMServerUnavailableError(f"HTTP {http_status}")
            else:
                raise LLMProviderError(f"HTTP {http_status}")


# 10 Perguntas Padronizadas para a Frente P3
BENCHMARK_QUESTIONS = [
    # 3 Institucionais
    {"id": "Q01_INST", "cat": "Institucional", "query": "Qual é a missão, visão e valores da EMSERH?"},
    {"id": "Q02_INST", "cat": "Institucional", "query": "Qual é o objetivo do evento Conexões Estratégicas III?"},
    {"id": "Q03_INST", "cat": "Institucional", "query": "Quais são as principais atividades e campanhas relatadas no Relatório de Atividades da EMSERH?"},
    # 2 XLSX
    {"id": "Q04_XLSX", "cat": "XLSX", "query": "Qual é a META do indicador 'Índice de satisfação dos clientes da DEPGI' no Painel da Diretoria?"},
    {"id": "Q05_XLSX", "cat": "XLSX", "query": "Qual é o REAL do indicador '% de unidades integradas ao repositório corporativo' no Painel da Diretoria?"},
    # 2 PDF
    {"id": "Q06_PDF", "cat": "PDF", "query": "Qual é o objetivo do Manual do SGQ (MAN-0001) da EMSERH?"},
    {"id": "Q07_PDF", "cat": "PDF", "query": "Quais são as diretrizes para elaboração de documentos normativos segundo o Manual do SGQ?"},
    # 1 Fora do Corpus
    {"id": "Q08_OUT", "cat": "Fora do Corpus", "query": "Qual é a cor do unicórnio voador do departamento de Recursos Humanos?"},
    # 1 Conflito / Divergência
    {"id": "Q09_CONF", "cat": "Potencial Conflito", "query": "Existe divergência sobre a meta de satisfação de clientes entre diferentes abas ou documentos da EMSERH?"},
    # 1 Controle Curta
    {"id": "Q10_CTRL", "cat": "Controle Curto", "query": "O que é o Painel de Indicadores da Diretoria?"},
]


async def run_single_query(rag_service: RagService, provider: InstrumentedQwenProvider, query_info: Dict[str, str]) -> Dict[str, Any]:
    qid = query_info["id"]
    cat = query_info["cat"]
    q = query_info["query"]

    ram_before = get_host_ram()
    cont_before = get_container_stats()
    monitor = CPUMonitor(interval=0.5)
    monitor.start()

    t0 = time.perf_counter()
    error_str = None
    http_status = None
    grounding_status = None
    answer_text = ""

    try:
        resp = await rag_service.answer_query(query=q)
        grounding_status = resp.grounding_status
        answer_text = resp.answer
        http_status = provider.last_stats.get("http_status", 200)
    except Exception as exc:
        error_str = f"{type(exc).__name__}: {str(exc)}"
        grounding_status = "processing_error"
        http_status = provider.last_stats.get("http_status", 500)

    total_duration_s = round(time.perf_counter() - t0, 2)
    cpu_metrics = monitor.stop()
    ram_after = get_host_ram()
    cont_after = get_container_stats()

    stats = provider.last_stats
    prompt_eval_ms = stats.get("prompt_eval_ms")
    eval_ms = stats.get("eval_ms")
    p_tokens = stats.get("prompt_tokens")
    c_tokens = stats.get("completion_tokens")

    return {
        "id": qid,
        "categoria": cat,
        "pergunta": q,
        "duracao_total_s": total_duration_s,
        "prompt_eval_ms": prompt_eval_ms,
        "eval_ms": eval_ms,
        "prompt_tokens": p_tokens,
        "completion_tokens": c_tokens,
        "grounding_status": grounding_status,
        "http_status": http_status,
        "erro": error_str,
        "ram_host_antes_gb": ram_before["avail_gb"],
        "ram_host_depois_gb": ram_after["avail_gb"],
        "cont_mem_antes": cont_before["mem"],
        "cont_mem_depois": cont_after["mem"],
        "cont_cpu_pico": cpu_metrics["peak_container_cpu"],
        "cont_cpu_media": cpu_metrics["avg_container_cpu"],
        "resposta_preview": answer_text[:120].replace("\n", " "),
    }


def compute_statistics(values: List[float]) -> Dict[str, float]:
    if not values:
        return {"min": 0, "mean": 0, "median": 0, "p95": 0, "max": 0}
    s = sorted(values)
    n = len(s)
    min_val = round(s[0], 2)
    max_val = round(s[-1], 2)
    mean_val = round(sum(s) / n, 2)
    median_val = round(s[n // 2] if n % 2 != 0 else (s[n // 2 - 1] + s[n // 2]) / 2, 2)
    # p95
    p95_idx = int(0.95 * (n - 1))
    p95_val = round(s[p95_idx], 2)
    return {
        "min": min_val,
        "mean": mean_val,
        "median": median_val,
        "p95": p95_val,
        "max": max_val,
    }


async def main():
    parser = argparse.ArgumentParser(description="Frente P3 - Benchmark Latência, Memória e Concorrência")
    parser.add_argument("--cold-start", action="store_true", help="Executa medição de cold start com docker restart")
    parser.add_argument("--sequential", action="store_true", help="Executa as 10 consultas sequenciais aquecidas")
    parser.add_argument("--concurrency-2", action="store_true", help="Executa teste com 2 consultas simultâneas")
    parser.add_argument("--concurrency-3", action="store_true", help="Executa teste com 3 consultas simultâneas")
    parser.add_argument("--all", action="store_true", help="Executa todos os testes sequencialmente")
    args = parser.parse_args()

    results_dir = Path("reports")
    results_dir.mkdir(parents=True, exist_ok=True)
    report_file = results_dir / "p3_benchmark_results.json"

    master_results: Dict[str, Any] = {}
    if report_file.exists():
        try:
            with open(report_file, "r", encoding="utf-8") as f:
                master_results = json.load(f)
        except Exception:
            master_results = {}

    provider = InstrumentedQwenProvider()
    rag = RagService(llm_provider=provider)

    # 1. COLD START
    if args.cold_start or args.all:
        print("\n==================================================")
        print("1. MEDIÇÃO DE COLD START")
        print("==================================================")
        print("[1/4] Executando docker compose restart llm...")
        t_restart_start = time.perf_counter()
        subprocess.run(["docker", "compose", "restart", "llm"], check=True)
        print(f"Docker restart comando finalizado em {time.perf_counter() - t_restart_start:.2f}s.")

        print("[2/4] Aguardando /health retornar HTTP 200...")
        t_poll_start = time.perf_counter()
        ready = False
        async with httpx.AsyncClient(timeout=5.0) as client:
            for attempt in range(1, 151):
                try:
                    r = await client.get("http://localhost:8080/health")
                    if r.status_code == 200:
                        ready = True
                        break
                except Exception:
                    pass
                await asyncio.sleep(1.0)

        load_duration_s = round(time.perf_counter() - t_poll_start, 2)
        print(f"Readiness (/health HTTP 200) atingido em: {load_duration_s}s (tentativa {attempt})")

        # 1ª consulta após readiness (Cold query)
        print("[3/4] Executando 1ª consulta após readiness (Cold Query)...")
        cold_query_info = {"id": "COLD_01", "cat": "Cold Start", "query": "Qual é a missão, visão e valores da EMSERH?"}
        cold_result = await run_single_query(rag, provider, cold_query_info)
        print(f"1ª Consulta finalizada: {cold_result['duracao_total_s']}s | Prompt Eval: {cold_result['prompt_eval_ms']}ms | Eval: {cold_result['eval_ms']}ms")

        # 2ª consulta aquecida
        print("[4/4] Executando 2ª consulta aquecida (Warm Query)...")
        warm_query_info = {"id": "WARM_01", "cat": "Warm Query", "query": "Qual é a missão, visão e valores da EMSERH?"}
        warm_result = await run_single_query(rag, provider, warm_query_info)
        print(f"2ª Consulta finalizada: {warm_result['duracao_total_s']}s | Prompt Eval: {warm_result['prompt_eval_ms']}ms | Eval: {warm_result['eval_ms']}ms")

        master_results["cold_start"] = {
            "tempo_carregamento_s": load_duration_s,
            "primeira_consulta_fria": cold_result,
            "segunda_consulta_aquecida": warm_result,
        }
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(master_results, f, indent=2, ensure_ascii=False)

    # 2. SEQUENTIAL (10 CONSULTAS AQUECIDAS)
    if args.sequential or args.all:
        print("\n==================================================")
        print("2. EXECUTANDO 10 CONSULTAS SEQUENCIAIS AQUECIDAS")
        print("==================================================")
        seq_results = []
        for idx, q_info in enumerate(BENCHMARK_QUESTIONS, 1):
            print(f"\n[{idx}/10] {q_info['id']} ({q_info['cat']}): {q_info['query']}")
            res = await run_single_query(rag, provider, q_info)
            print(f"  -> Duração: {res['duracao_total_s']}s | Tokens: {res['prompt_tokens']} in / {res['completion_tokens']} out")
            print(f"  -> Prompt Eval: {res['prompt_eval_ms']}ms | Eval: {res['eval_ms']}ms | Status: {res['grounding_status']} (HTTP {res['http_status']})")
            print(f"  -> RAM Host Livre: {res['ram_host_antes_gb']}GB -> {res['ram_host_depois_gb']}GB | Container: {res['cont_mem_depois']} | CPU Pico: {res['cont_cpu_pico']}")
            seq_results.append(res)
            # Pequeno intervalo de 1s entre consultas para estabilização
            await asyncio.sleep(1.0)

        durations = [r["duracao_total_s"] for r in seq_results if r["duracao_total_s"] is not None]
        stats = compute_statistics(durations)
        print("\n--- ESTATÍSTICAS DE LATÊNCIA (10 CONSULTAS) ---")
        print(f"Mínimo: {stats['min']}s | Média: {stats['mean']}s | Mediana: {stats['median']}s | P95: {stats['p95']}s | Máximo: {stats['max']}s")

        master_results["sequential_10"] = {
            "queries": seq_results,
            "estatisticas_duracao_s": stats,
        }
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(master_results, f, indent=2, ensure_ascii=False)

    # 3. CONCURRENCY - 2 CONSULTAS SIMULTÂNEAS
    can_proceed_to_3 = False
    if args.concurrency_2 or args.all:
        print("\n==================================================")
        print("3. EXECUTANDO 2 CONSULTAS SIMULTÂNEAS (parallel=1)")
        print("==================================================")
        q_a = {"id": "CONC2_A", "cat": "XLSX", "query": "Qual é a META do indicador 'Índice de satisfação dos clientes da DEPGI' no Painel da Diretoria?"}
        q_b = {"id": "CONC2_B", "cat": "Institucional", "query": "Qual é o objetivo do evento Conexões Estratégicas III?"}

        # Cria instâncias separadas do provider para capturar métricas individuais
        prov_a = InstrumentedQwenProvider()
        prov_b = InstrumentedQwenProvider()
        rag_a = RagService(llm_provider=prov_a)
        rag_b = RagService(llm_provider=prov_b)

        ram_before = get_host_ram()
        monitor = CPUMonitor(interval=0.5)
        monitor.start()

        t_wall_start = time.perf_counter()
        task_a = asyncio.create_task(run_single_query(rag_a, prov_a, q_a))
        task_b = asyncio.create_task(run_single_query(rag_b, prov_b, q_b))
        res_a, res_b = await asyncio.gather(task_a, task_b, return_exceptions=False)
        total_wall_s = round(time.perf_counter() - t_wall_start, 2)
        cpu_metrics = monitor.stop()
        ram_after = get_host_ram()

        # Verificação de respostas cruzadas
        ans_a = res_a.get("resposta_preview", "")
        ans_b = res_b.get("resposta_preview", "")
        cross_talk = False
        if "Conexões Estratégicas" in ans_a or "META" in ans_b:
            cross_talk = True

        has_error = bool(res_a.get("erro") or res_b.get("erro") or res_a["http_status"] != 200 or res_b["http_status"] != 200)

        print(f"Tempo Total de Parede: {total_wall_s}s")
        print(f"Consulta A ({res_a['id']}): {res_a['duracao_total_s']}s (HTTP {res_a['http_status']})")
        print(f"Consulta B ({res_b['id']}): {res_b['duracao_total_s']}s (HTTP {res_b['http_status']})")
        print(f"Efeito de Fila (Delta B - A): {round(abs(res_b['duracao_total_s'] - res_a['duracao_total_s']), 2)}s")
        print(f"Respostas Cruzadas Detectadas: {'SIM (FALHA)' if cross_talk else 'NÃO (OK)'}")
        print(f"Erros / Timeouts: {'SIM' if has_error else 'NENHUM'}")
        print(f"Container CPU Pico: {cpu_metrics['peak_container_cpu']} | Container Memória Pico: {cpu_metrics['peak_container_mem']}")

        master_results["concurrency_2"] = {
            "duracao_total_parede_s": total_wall_s,
            "consulta_a": res_a,
            "consulta_b": res_b,
            "efeito_fila_s": round(abs(res_b["duracao_total_s"] - res_a["duracao_total_s"]), 2),
            "respostas_cruzadas": cross_talk,
            "erros_ou_timeouts": has_error,
            "cpu_pico": cpu_metrics["peak_container_cpu"],
            "mem_pico": cpu_metrics["peak_container_mem"],
            "ram_host_livre_antes_gb": ram_before["avail_gb"],
            "ram_host_livre_depois_gb": ram_after["avail_gb"],
        }
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(master_results, f, indent=2, ensure_ascii=False)

        if not has_error and not cross_talk:
            can_proceed_to_3 = True

    # 4. CONCURRENCY - 3 CONSULTAS SIMULTÂNEAS (SOMENTE SE 2 TERMINOU SEM ERRO)
    conc2_ok = master_results.get("concurrency_2", {}).get("erros_ou_timeouts") is False
    if (args.concurrency_3 and conc2_ok) or (args.all and can_proceed_to_3):
        print("\n==================================================")
        print("4. EXECUTANDO 3 CONSULTAS SIMULTÂNEAS (parallel=1)")
        print("==================================================")
        q_a = {"id": "CONC3_A", "cat": "XLSX", "query": "Qual é a META do indicador 'Índice de satisfação dos clientes da DEPGI' no Painel da Diretoria?"}
        q_b = {"id": "CONC3_B", "cat": "Institucional", "query": "Qual é o objetivo do evento Conexões Estratégicas III?"}
        q_c = {"id": "CONC3_C", "cat": "PDF", "query": "Qual é o objetivo do Manual do SGQ (MAN-0001) da EMSERH?"}

        prov_a = InstrumentedQwenProvider()
        prov_b = InstrumentedQwenProvider()
        prov_c = InstrumentedQwenProvider()
        rag_a = RagService(llm_provider=prov_a)
        rag_b = RagService(llm_provider=prov_b)
        rag_c = RagService(llm_provider=prov_c)

        ram_before = get_host_ram()
        monitor = CPUMonitor(interval=0.5)
        monitor.start()

        t_wall_start = time.perf_counter()
        task_a = asyncio.create_task(run_single_query(rag_a, prov_a, q_a))
        task_b = asyncio.create_task(run_single_query(rag_b, prov_b, q_b))
        task_c = asyncio.create_task(run_single_query(rag_c, prov_c, q_c))
        res_a, res_b, res_c = await asyncio.gather(task_a, task_b, task_c, return_exceptions=False)
        total_wall_s = round(time.perf_counter() - t_wall_start, 2)
        cpu_metrics = monitor.stop()
        ram_after = get_host_ram()

        has_error = bool(
            res_a.get("erro") or res_b.get("erro") or res_c.get("erro")
            or res_a["http_status"] != 200 or res_b["http_status"] != 200 or res_c["http_status"] != 200
        )

        print(f"Tempo Total de Parede: {total_wall_s}s")
        print(f"Consulta A ({res_a['id']}): {res_a['duracao_total_s']}s (HTTP {res_a['http_status']})")
        print(f"Consulta B ({res_b['id']}): {res_b['duracao_total_s']}s (HTTP {res_b['http_status']})")
        print(f"Consulta C ({res_c['id']}): {res_c['duracao_total_s']}s (HTTP {res_c['http_status']})")
        print(f"Erros / Timeouts: {'SIM' if has_error else 'NENHUM'}")
        print(f"Container CPU Pico: {cpu_metrics['peak_container_cpu']} | Container Memória Pico: {cpu_metrics['peak_container_mem']}")

        master_results["concurrency_3"] = {
            "duracao_total_parede_s": total_wall_s,
            "consulta_a": res_a,
            "consulta_b": res_b,
            "consulta_c": res_c,
            "erros_ou_timeouts": has_error,
            "cpu_pico": cpu_metrics["peak_container_cpu"],
            "mem_pico": cpu_metrics["peak_container_mem"],
            "ram_host_livre_antes_gb": ram_before["avail_gb"],
            "ram_host_livre_depois_gb": ram_after["avail_gb"],
        }
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(master_results, f, indent=2, ensure_ascii=False)

    print("\n[OK] Benchmark concluído. Resultados salvos em:", report_file)


if __name__ == "__main__":
    asyncio.run(main())
