import asyncio
import os
import sys
import httpx

sys.path.insert(0, os.path.abspath("backend"))

from app.db.supabase_client import get_supabase_client

async def main():
    sb = get_supabase_client()
    url = sb.url.rstrip("/")
    headers = {
        "apikey": sb.service_key,
        "Authorization": f"Bearer {sb.service_key}",
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        # Count documents
        doc_resp = await client.get(f"{url}/rest/v1/documents?select=id,file_id,name,total_chunks,status", headers=headers)
        if doc_resp.status_code == 200:
            docs = doc_resp.json()
            print(f"Total de documentos em public.documents: {len(docs)}")
            for d in docs:
                fid = d.get('file_id', '')
                masked_id = fid[:8] + "..." if len(fid) > 8 else fid
                print(f"  - [{d.get('id')}] {d.get('name')} | file_id: {masked_id} | Chunks: {d.get('total_chunks')} | Status: {d.get('status')}")
        else:
            print(f"Erro ao consultar documents: {doc_resp.status_code}")

        # Count chunks
        chunk_resp = await client.get(f"{url}/rest/v1/document_chunks?select=id", headers={**headers, "Prefer": "count=exact", "Range": "0-0"})
        print(f"Header Range/Content-Range chunks: {chunk_resp.headers.get('content-range')}")

if __name__ == "__main__":
    asyncio.run(main())
