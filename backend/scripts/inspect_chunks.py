import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.abspath("backend"))
from app.ingestion.pilot_ingestion_cli import load_pilot_extraction_results
from app.ingestion.chunker import DocumentChunker

async def inspect():
    results = load_pilot_extraction_results(
        file_ids=["1x4hEBvsuT2s4KAtnCsxiszVwfVe22DVY"],
        enable_ocr=True
    )
    res = results[0]
    
    chunker = DocumentChunker(target_chunk_size=600, chunk_overlap=80)
    chunks = chunker.chunk_document(res)
    
    with open("chunks_inspect.txt", "w", encoding="utf-8") as f:
        f.write(f"Total de chunks: {len(chunks)}\n\n")
        for i, c in enumerate(chunks[:3]):
            f.write(f"--- Chunk {i+1} ---\n")
            f.write(c.content + "\n")
            f.write("-" * 40 + "\n")

if __name__ == "__main__":
    asyncio.run(inspect())
