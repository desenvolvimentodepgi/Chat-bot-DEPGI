import asyncio
import os
import sys
from pathlib import Path

# Adiciona o diretório backend ao sys.path para execução direta a partir de scripts/diagnostics
backend_dir = Path(__file__).resolve().parent.parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import httpx
from app.db.supabase_client import get_supabase_client


async def main():
    client = get_supabase_client()
    url = client.url.rstrip("/")
    headers = {
        "apikey": client.service_key,
        "Authorization": f"Bearer {client.service_key}",
        "Prefer": "count=exact",
    }
    async with httpx.AsyncClient() as http:
        # get document
        doc_resp = await http.get(f"{url}/rest/v1/documents?name=ilike.*Painel*&select=id,name", headers=headers)
        print("Documents:", doc_resp.status_code, doc_resp.json())
        if doc_resp.json():
            doc_id = doc_resp.json()[0]["id"]
            chunks_resp = await http.get(
                f"{url}/rest/v1/document_chunks?document_id=eq.{doc_id}&select=id,chunk_index,sheet_name",
                headers=headers,
            )
            print("Chunks status:", chunks_resp.status_code)
            print("Chunks total count:", len(chunks_resp.json()))
            print("Range header:", chunks_resp.headers.get("content-range"))


if __name__ == "__main__":
    asyncio.run(main())
