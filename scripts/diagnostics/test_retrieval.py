import asyncio
import os
import sys
from pathlib import Path

# Adiciona o diretório backend ao sys.path para execução direta a partir de scripts/diagnostics
backend_dir = Path(__file__).resolve().parent.parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.ingestion.ingest_service import IngestionService


async def main():
    service = IngestionService()
    queries = [
        "Quais são os indicadores monitorados no Painel da Diretoria?",
        'Qual é a META do indicador "Índice de satisfação dos clientes da DEPGI"?',
        'Qual é o REAL do indicador "Índice de satisfação dos clientes da DEPGI"?',
        'Em qual aba fica o indicador "% de unidades integradas ao repositório corporativo"?',
        "Qual é a cor do unicórnio voador do RH?",
    ]
    for idx, q in enumerate(queries, 1):
        print(f"\n==================== QUERY {idx}: {q} ====================")
        chunks = await service.search_similar_chunks(query=q, match_count=3, match_threshold=0.3)
        print(f"Retrieved chunks count: {len(chunks)}")
        for c in chunks:
            print(f"  - Sheet: {c.get('sheet_name')} | Sim: {c.get('similarity'):.4f} | Method: {c.get('method')}")
            content_preview = c.get("content", "").replace("\n", " ")[:140]
            print(f"    Content: {content_preview}...")


if __name__ == "__main__":
    asyncio.run(main())
