"""Serviço de ingestão idempotente de documentos e chunks vetorizados no Supabase.

Garante que execuções subsequentes não criem duplicatas de documentos ou chunks,
e provê busca semântica utilizando a função RPC match_documents (pgvector 384 dimensões).
"""

from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
import httpx

from app.db.supabase_client import SupabaseClient, get_supabase_client
from app.ingestion.chunker import DocumentChunk, DocumentChunker
from app.ingestion.embedding_provider import BaseEmbeddingProvider, get_embedding_provider
from app.ingestion.extractors import ExtractionResult


class IngestionService:
    """Gerencia a persistência idempotente no Supabase e a busca vetorial."""

    def __init__(
        self,
        supabase_client: Optional[SupabaseClient] = None,
        embedding_provider: Optional[BaseEmbeddingProvider] = None,
        chunker: Optional[DocumentChunker] = None,
    ) -> None:
        self.supabase = supabase_client or get_supabase_client()
        self.provider = embedding_provider or get_embedding_provider()
        self.chunker = chunker or DocumentChunker()

    def _get_headers(self) -> Dict[str, str]:
        """Headers HTTP utilizando a chave service_role com permissão administrativa."""
        return {
            "apikey": self.supabase.service_key,
            "Authorization": f"Bearer {self.supabase.service_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    async def ingest_document(
        self,
        extraction_result: ExtractionResult,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Processa um documento: chunking, embeddings e persistência idempotente no Supabase."""
        file_id = extraction_result.file_id
        file_name = extraction_result.name

        # 1. Chunking determinístico
        chunks: List[DocumentChunk] = self.chunker.chunk_document(extraction_result)
        if not chunks:
            return {
                "file_id": file_id,
                "file_name": file_name,
                "status": "skipped_empty",
                "chunks_count": 0,
                "embeddings_count": 0,
                "message": "Nenhum conteúdo textual válido encontrado para fragmentação.",
            }

        # 2. Geração dos embeddings para os chunks
        contents = [c.content for c in chunks]
        embeddings = self.provider.embed_documents(contents)

        if dry_run:
            return {
                "file_id": file_id,
                "file_name": file_name,
                "status": "dry_run_success",
                "chunks_count": len(chunks),
                "embeddings_count": len(embeddings),
                "embedding_model": self.provider.model_name,
                "dimension": self.provider.dimension,
                "sample_chunk": chunks[0].content[:150] + "..." if chunks else None,
            }

        # 3. Persistência Idempotente no Supabase
        url = self.supabase.url.rstrip("/")
        headers = self._get_headers()
        async with httpx.AsyncClient(timeout=30.0) as client:
            # 3.1 Verifica existência prévia do documento por file_id
            check_resp = await client.get(
                f"{url}/rest/v1/documents?file_id=eq.{file_id}&select=id,file_id,total_chunks",
                headers=headers,
            )
            existing_docs = check_resp.json() if check_resp.status_code == 200 else []

            now_iso = datetime.now(timezone.utc).isoformat()
            if existing_docs:
                doc_id = existing_docs[0]["id"]
                # Atualiza metadados do documento
                update_payload = {
                    "name": file_name,
                    "mime_type": extraction_result.mime_type,
                    "folder_path": extraction_result.folder_path,
                    "web_view_link": extraction_result.web_view_link,
                    "modified_time": extraction_result.modified_time,
                    "status": "active",
                    "total_chunks": len(chunks),
                    "updated_at": now_iso,
                }
                patch_resp = await client.patch(
                    f"{url}/rest/v1/documents?id=eq.{doc_id}",
                    headers=headers,
                    json=update_payload,
                )
                if patch_resp.status_code >= 400:
                    raise RuntimeError(f"Falha ao atualizar documento {file_id}: {patch_resp.status_code}")

                # Limpa chunks antigos para evitar qualquer duplicata
                del_resp = await client.delete(
                    f"{url}/rest/v1/document_chunks?document_id=eq.{doc_id}",
                    headers=headers,
                )
                if del_resp.status_code >= 400:
                    raise RuntimeError(f"Falha ao remover chunks antigos do doc {doc_id}: {del_resp.status_code}")
            else:
                # Insere novo documento
                create_payload = {
                    "file_id": file_id,
                    "name": file_name,
                    "mime_type": extraction_result.mime_type,
                    "folder_path": extraction_result.folder_path,
                    "web_view_link": extraction_result.web_view_link,
                    "modified_time": extraction_result.modified_time,
                    "status": "active",
                    "total_chunks": len(chunks),
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
                post_resp = await client.post(
                    f"{url}/rest/v1/documents",
                    headers=headers,
                    json=create_payload,
                )
                if post_resp.status_code >= 400 or not post_resp.json():
                    raise RuntimeError(f"Falha ao cadastrar documento {file_id}: {post_resp.text}")
                doc_id = post_resp.json()[0]["id"]

            # 3.2 Insere os novos chunks em lote
            batch_records: List[Dict[str, Any]] = []
            for chunk, emb in zip(chunks, embeddings):
                batch_records.append({
                    "document_id": doc_id,
                    "chunk_index": chunk.chunk_index,
                    "content": chunk.content,
                    "page_number": chunk.page_number,
                    "slide_number": chunk.slide_number,
                    "sheet_name": chunk.sheet_name,
                    "method": chunk.method,
                    "confidence": chunk.confidence,
                    "embedding": emb,
                    "embedding_model": self.provider.model_name,
                })

            # Inserção em lotes de 50 chunks por requisição
            chunk_batch_size = 50
            for i in range(0, len(batch_records), chunk_batch_size):
                sub_batch = batch_records[i : i + chunk_batch_size]
                chunk_post_resp = await client.post(
                    f"{url}/rest/v1/document_chunks",
                    headers=headers,
                    json=sub_batch,
                )
                if chunk_post_resp.status_code >= 400:
                    raise RuntimeError(
                        f"Falha ao inserir chunks no Supabase (HTTP {chunk_post_resp.status_code}): "
                        f"{chunk_post_resp.text}"
                    )

        return {
            "document_id": doc_id,
            "file_id": file_id,
            "file_name": file_name,
            "status": "ingested",
            "chunks_count": len(chunks),
            "embeddings_count": len(embeddings),
            "embedding_model": self.provider.model_name,
        }

    async def search_similar_chunks(
        self,
        query: str,
        match_count: int = 5,
        match_threshold: float = 0.3,
    ) -> List[Dict[str, Any]]:
        """Executa busca semântica no banco utilizando a função RPC match_documents."""
        query_vec = self.provider.embed_query(query)

        url = self.supabase.url.rstrip("/")
        headers = {
            "apikey": self.supabase.service_key,
            "Authorization": f"Bearer {self.supabase.service_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "query_embedding": query_vec,
            "match_threshold": match_threshold,
            "match_count": match_count,
        }

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{url}/rest/v1/rpc/match_documents",
                headers=headers,
                json=payload,
            )
            if resp.status_code != 200:
                raise RuntimeError(
                    f"Erro na execução da RPC match_documents (HTTP {resp.status_code}): {resp.text}"
                )
            results = resp.json()
            return results if isinstance(results, list) else []

    async def list_active_sheet_chunks(self, document_name: str, sheet_name: str) -> List[Dict[str, Any]]:
        """Lê todos os chunks de uma aba vigente, sem filtro por similaridade.

        O limite é defensivo: se a aba ultrapassar uma página, falha em vez de
        apresentar silenciosamente um inventário parcial.
        """
        url = self.supabase.url.rstrip("/")
        headers = self._get_headers()
        async with httpx.AsyncClient(timeout=15.0) as client:
            documents_resp = await client.get(
                f"{url}/rest/v1/documents",
                headers=headers,
                params={"select": "id,name,web_view_link", "name": f"eq.{document_name}",
                        "status": "eq.active", "limit": 2},
            )
            documents_resp.raise_for_status()
            documents = documents_resp.json()
            if not isinstance(documents, list) or len(documents) != 1:
                raise ValueError("Documento ativo do painel ausente ou ambíguo")
            document = documents[0]
            chunks_resp = await client.get(
                f"{url}/rest/v1/document_chunks",
                headers=headers,
                params={"select": "id,document_id,chunk_index,content,sheet_name,method,confidence",
                        "document_id": f"eq.{document['id']}", "sheet_name": f"eq.{sheet_name}",
                        "order": "chunk_index.asc", "limit": 1000},
            )
            chunks_resp.raise_for_status()
            chunks = chunks_resp.json()
            if not isinstance(chunks, list) or len(chunks) >= 1000:
                raise ValueError("Consulta da aba excedeu o limite seguro de chunks")
            return [{**chunk, "file_name": document["name"],
                     "web_view_link": document.get("web_view_link")}
                    for chunk in chunks]
