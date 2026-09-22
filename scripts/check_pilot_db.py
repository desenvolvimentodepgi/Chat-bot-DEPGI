import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))
from app.core.config import get_settings
import httpx


async def main():
    settings = get_settings()
    url = settings.SUPABASE_URL.rstrip("/")
    key = settings.SUPABASE_SERVICE_ROLE_KEY
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}

    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.get(
            f"{url}/rest/v1/documents?select=id,file_id,name,total_chunks,created_at",
            headers=headers,
        )
        docs = r.json()
        print(f"Total docs in Supabase: {len(docs)}")
        for d in docs:
            fid = d.get("file_id", "")
            masked_id = fid[:6] + "..." + fid[-4:] if len(fid) > 10 else "***"
            print(f"  ID: {masked_id:<15} | Name: {d.get('name'):<55} | Chunks: {d.get('total_chunks')}")

        r_c = await client.get(
            f"{url}/rest/v1/document_chunks?select=id",
            headers={**headers, "Prefer": "count=exact"},
        )
        print(f"Total chunks in Supabase: {r_c.headers.get('content-range')}")


if __name__ == "__main__":
    asyncio.run(main())
