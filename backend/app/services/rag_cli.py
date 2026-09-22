"""CLI de execução interativa e automatizada do pipeline RAG fundamentado.

Executa perguntas reais contra os 5 documentos piloto ingeridos no Supabase,
exibindo respostas geradas pelo Qwen3 4B local com fontes, localizações e métricas.
"""

import argparse
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.abspath("backend"))

from app.services.rag_service import RagService


async def run_query(query: str, top_k: int = 3, threshold: float = 0.4) -> None:
    """Executa uma pergunta e imprime a resposta estruturada de forma humanizada."""
    service = RagService()

    print("=" * 80)
    print("PERGUNTA:")
    print(f"'{query}'")
    print("=" * 80)

    res = await service.answer_query(query, top_k=top_k, threshold=threshold)

    print("\nRESPOSTA GERADA:")
    print("-" * 80)
    print(res.answer)
    print("-" * 80)

    print("\nMETADADOS DE FUNDAMENTAÇÃO E AUDITORIA:")
    print(f"- Status de Grounding:   {res.grounding_status.upper()}")
    print(f"- Chunks Recuperados:    {res.retrieval_count}")
    print(f"- Scores de Similaridade: {res.similarity_scores}")
    print(f"- Modelo de Linguagem:   {res.model_name}")
    print(f"- Latência Total:        {res.latency_ms:.2f} ms ({res.latency_ms / 1000:.2f}s)")
    if res.escalation_status:
        print(f"- Status de Escalação:   {res.escalation_status}")

    if res.sources:
        print("\nFONTES CITADAS:")
        for idx, src in enumerate(res.sources, start=1):
            conf = f" (OCR: {src.confidence}%)" if src.confidence else ""
            print(f"  [{idx}] {src.file_name} | {src.location_label}{conf} | Similaridade: {src.similarity}")
            if src.web_view_link:
                print(f"      Link: {src.web_view_link}")
    print("=" * 80 + "\n")


def main():
    parser = argparse.ArgumentParser(description="CLI de Teste do RAG Fundamentado com Qwen3 4B.")
    parser.add_argument(
        "query",
        type=str,
        nargs="?",
        default="Qual é a missão, visão e valores da EMSERH?",
        help="Pergunta a ser enviada ao assistente.",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=3,
        help="Quantidade de chunks mais relevantes para o contexto.",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.4,
        help="Limiar mínimo de similaridade de cosseno (padrão: 0.4).",
    )

    args = parser.parse_args()
    asyncio.run(run_query(args.query, top_k=args.top_k, threshold=args.threshold))


if __name__ == "__main__":
    main()
