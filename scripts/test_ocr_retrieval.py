import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))
from app.ingestion.ingest_service import IngestionService


async def main():
    service = IngestionService()
    queries = [
        "Qual é o fluxograma do Anexo X de elaboração e revisão de procedimentos?",
        "Anexo X - Fluxo de Elaboração e Revisão Procedimentos",
        "Qual o fluxo de elaboração de procedimentos aprovado pela Gestão Integrada no Anexo X?",
    ]
    for q in queries:
        print(f"\nQuery: {q}")
        chunks = await service.search_similar_chunks(q, match_count=3, match_threshold=0.3)
        for idx, c in enumerate(chunks, 1):
            fname = c.get("file_name")
            method = c.get("method")
            conf = c.get("confidence")
            sim = c.get("similarity", 0.0)
            page = c.get("page_number")
            print(f"  [{idx}] {fname} | Pag: {page} | Method: {method} | Conf: {conf} | Sim: {sim:.4f}")
            print(f"      Text: {c.get('content', '')[:120]}...")


if __name__ == "__main__":
    asyncio.run(main())
