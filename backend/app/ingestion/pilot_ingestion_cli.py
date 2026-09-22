"""CLI de execução controlada da Etapa 2.7: Ingestão Piloto e Embeddings Locais.

Executa extração, chunking, geração de embeddings locais (intfloat/multilingual-e5-small)
e persistência idempotente no Supabase (pgvector 384) para exatamente 5 arquivos reais.
"""

import argparse
import asyncio
import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.abspath("backend"))

from app.core.config import get_settings
from app.ingestion.chunker import DocumentChunker
from app.ingestion.content_extractor import ContentExtractionManager
from app.ingestion.embedding_provider import get_embedding_provider
from app.ingestion.extractors import DocumentSection, ExtractionResult
from app.ingestion.ingest_service import IngestionService

# Lista oficial dos 5 arquivos validados para o piloto (1 PDF nativo, 1 PDF escaneado, 1 DOCX, 1 XLSX, 1 PPTX)
DEFAULT_PILOT_FILE_IDS = [
    "1bOPHDzfNvsUvhTkWnKOqSVBdDzNQq4TU",  # 1. PDF nativo (MAN-0001-Manual do SGQ_Rev04.pdf)
    "1OLqKI7uy79EEvcGxIUjozPUNtQmi55ld",  # 2. PDF escaneado OCR (Anexo X - Fluxo de Elaboração e Revisão Procedimentos_Rev04.pdf)
    "1F3RpXyBqpG0K0JotzEPvJ-V7zqDJM4HF",  # 3. DOCX (Evento Conexões Estratégicas III_DESAFIO.docx)
    "1x4hEBvsuT2s4KAtnCsxiszVwfVe22DVY",  # 4. XLSX (Anexo II – Painel de Indicadores da Diretoria.xlsx)
    "103cpnZq0GlOfkE7nnv8bJ3cWi9QnQowQ",  # 5. PPTX (Missão, visão e valores.pptx)
]


def sanitize_output(text: str) -> str:
    """Remove chaves e segredos conhecidos da saída de console."""
    settings = get_settings()
    for secret in (
        settings.SUPABASE_SERVICE_ROLE_KEY,
        settings.SUPABASE_ANON_KEY,
        settings.SUPABASE_JWT_SECRET,
    ):
        if secret and len(secret) > 5:
            text = text.replace(secret, "[SECRET_REDACTED]")
    # Redige tokens JWT genéricos
    text = re.sub(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "[JWT_REDACTED]", text)
    return text


def load_pilot_extraction_results(
    file_ids: List[str],
    inventory_path: str = "reports/drive_inventory.json",
    sample_report_path: str = "reports/extraction_sample.json",
    credentials_path: Optional[str] = None,
    enable_ocr: bool = True,
) -> List[ExtractionResult]:
    """Carrega ou extrai os resultados para os arquivos selecionados.
    
    Aproveita extrações prévias validadas de OCR presentes em extraction_sample.json
    ou extrai diretamente via ContentExtractionManager.
    """
    if not os.path.exists(inventory_path):
        raise FileNotFoundError(f"Inventário não encontrado em: {inventory_path}")

    with open(inventory_path, "r", encoding="utf-8") as f:
        inv_data = json.load(f)

    files_by_id = {f.get("file_id") or f.get("id"): f for f in inv_data.get("files", [])}

    # Carrega cache de amostras de extração validadas (especialmente OCR)
    sample_cache: Dict[str, ExtractionResult] = {}
    if os.path.exists(sample_report_path):
        try:
            with open(sample_report_path, "r", encoding="utf-8") as sf:
                s_data = json.load(sf)
                for item in s_data.get("results", []):
                    sample_cache[item.get("file_id")] = ExtractionResult(**item)
        except Exception:
            pass

    # Resolve credenciais do Google Drive
    settings = get_settings()
    cred_file = credentials_path or settings.GOOGLE_SERVICE_ACCOUNT_HOST_PATH
    if not cred_file or not os.path.exists(cred_file):
        cred_file = settings.GOOGLE_SERVICE_ACCOUNT_JSON_PATH

    manager = ContentExtractionManager(
        credentials_path=cred_file if (cred_file and os.path.exists(cred_file)) else None,
        enable_ocr=enable_ocr,
    )

    results: List[ExtractionResult] = []
    for fid in file_ids:
        file_meta = files_by_id.get(fid)
        if not file_meta:
            print(f"AVISO: Arquivo com ID {fid} não encontrado no inventário.", file=sys.stderr)
            continue

        # Se houver extração pré-validada (ex: OCR verificado), utiliza o resultado
        if fid in sample_cache and sample_cache[fid].status == "extracted":
            results.append(sample_cache[fid])
            continue

        # Caso contrário, extrai diretamente via ContentExtractionManager
        res = manager.process_document(file_meta)
        results.append(res)

    return results


async def run_pilot(
    file_ids: List[str],
    dry_run: bool,
    execute: bool,
    test_query: Optional[str] = None,
    credentials_path: Optional[str] = None,
) -> int:
    """Orquestra a execução da ingestão piloto e validações."""
    start_time = time.time()

    print("=" * 80)
    print("ETAPA 2.7: INGESTÃO PILOTO E EMBEDDINGS LOCAIS (intfloat/multilingual-e5-small)")
    print("=" * 80)

    # 1. Carregamento dos dados dos 5 arquivos
    print(f"\n1. Selecionando {len(file_ids)} arquivos reais validados para o piloto...")
    results = load_pilot_extraction_results(
        file_ids=file_ids,
        credentials_path=credentials_path,
        enable_ocr=True,
    )

    print("\nTABELA DE ARQUIVOS DO LOTE PILOTO:")
    print("-" * 105)
    print(f"{'FILE_ID':<35} | {'TIPO':<10} | {'STATUS':<10} | {'CHARS':<8} | {'NOME'}")
    print("-" * 105)
    for r in results:
        ext = os.path.splitext(r.name)[1].upper() or r.mime_type.split(".")[-1]
        print(f"{r.file_id:<35} | {ext:<10} | {r.status:<10} | {r.total_characters:<8} | {r.name}")
        print(f"   -> Link Drive: {r.web_view_link}")
    print("-" * 105)

    # 2. Inicialização dos componentes
    provider = get_embedding_provider()
    chunker = DocumentChunker(target_chunk_size=600, chunk_overlap=80)
    service = IngestionService(embedding_provider=provider, chunker=chunker)

    # 3. Execução Dry-Run
    print("\n" + "=" * 80)
    print("MODO DRY-RUN: Gerando chunks e embeddings sem persistência no Supabase")
    print("=" * 80)

    total_chunks = 0
    total_embeddings = 0

    for r in results:
        dry_res = await service.ingest_document(r, dry_run=True)
        c_count = dry_res.get("chunks_count", 0)
        e_count = dry_res.get("embeddings_count", 0)
        total_chunks += c_count
        total_embeddings += e_count
        print(
            f"Arquivo: {r.name:<45} | Chunks: {c_count:<4} | Embeddings: {e_count:<4} | "
            f"Modelo: {provider.model_name} (dim: {provider.dimension})"
        )

    print("\nRELATÓRIO CONSOLIDADO DO DRY-RUN:")
    print(f"  - Total de arquivos no piloto:       {len(results)}")
    print(f"  - Total de chunks gerados:           {total_chunks}")
    print(f"  - Total de embeddings calculados:    {total_embeddings}")
    print(f"  - Modelo utilizado:                  {provider.model_name}")
    print(f"  - Dimensão confirmada dos vetores:   {provider.dimension}")
    print(f"  - Escritas no Supabase:              0 (zero - somente leitura/memória)")

    if dry_run and not execute:
        elapsed = round(time.time() - start_time, 2)
        print(f"\nDry-run concluído com sucesso em {elapsed}s.")
        print("Para persistir no Supabase, execute com a flag --execute.")
        return 0

    # 4. Inserção Real no Supabase
    if execute:
        print("\n" + "=" * 80)
        print("EXECUÇÃO REAL: Persistência Idempotente no Supabase (documents + document_chunks)")
        print("=" * 80)

        ingested_docs = 0
        ingested_chunks = 0

        for r in results:
            print(f"Persistindo documento: {r.name} (file_id: {r.file_id})...")
            res = await service.ingest_document(r, dry_run=False)
            ingested_docs += 1
            ingested_chunks += res["chunks_count"]
            print(
                f"  -> Concluído! doc_id: {res.get('document_id')} | "
                f"Chunks inseridos: {res['chunks_count']} | Status: {res['status']}"
            )

        print("\nRESUMO DA INGESTÃO:")
        print(f"  - Documentos inseridos/atualizados: {ingested_docs}")
        print(f"  - Chunks vetoriais inseridos:      {ingested_chunks}")
        print(f"  - Dimensão vetorial:               {provider.dimension}")

        # 5. Validação de Busca Semântica via RPC match_documents
        query_text = test_query or "Qual é a missão, visão e valores da EMSERH?"
        print("\n" + "=" * 80)
        print(f"VALIDAÇÃO DA BUSCA SEMÂNTICA (RPC match_documents)")
        print(f"Pergunta de teste: '{query_text}'")
        print("=" * 80)

        similar_chunks = await service.search_similar_chunks(
            query=query_text,
            match_count=3,
            match_threshold=0.3,
        )

        print(f"\nRetornados {len(similar_chunks)} chunk(s) mais relevantes:")
        for idx, match in enumerate(similar_chunks, start=1):
            sim = match.get("similarity", 0.0)
            fname = match.get("file_name", "Desconhecido")
            page = match.get("page_number")
            slide = match.get("slide_number")
            sheet = match.get("sheet_name")
            loc = f"Página {page}" if page else (f"Slide {slide}" if slide else (f"Aba {sheet}" if sheet else "N/A"))
            content_snippet = match.get("content", "").replace("\n", " ")[:180]
            link = match.get("web_view_link")

            print(f"\n[{idx}] Similaridade: {sim:.4f} | Arquivo: {fname} ({loc})")
            print(f"    Conteúdo: {content_snippet}...")
            print(f"    Link Drive: {link}")

    elapsed = round(time.time() - start_time, 2)
    print("\n" + "=" * 80)
    print(f"PROCESSO CONCLUÍDO COM SUCESSO EM {elapsed}s.")
    print("=" * 80)
    return 0


def main():
    parser = argparse.ArgumentParser(description="Etapa 2.7: Ingestão Piloto e Embeddings Locais.")
    parser.add_argument(
        "--file-ids",
        type=str,
        default=",".join(DEFAULT_PILOT_FILE_IDS),
        help="Lista de IDs de arquivos separados por vírgula (padrão: 5 arquivos piloto).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Executa o pipeline gerando chunks e embeddings sem gravar no Supabase.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        default=False,
        help="Executa a inserção real e idempotente no Supabase.",
    )
    parser.add_argument(
        "--test-query",
        type=str,
        default=None,
        help="Pergunta para teste da busca semântica pós-ingestão.",
    )
    parser.add_argument(
        "--credentials-path",
        type=str,
        default=None,
        help="Caminho do arquivo de credenciais da conta de serviço Google Cloud.",
    )

    args = parser.parse_args()

    # Se nenhuma opção foi fornecida, roda dry-run por padrão
    if not args.dry_run and not args.execute:
        args.dry_run = True

    ids = [fid.strip() for fid in args.file_ids.split(",") if fid.strip()]

    # Limita explicitamente para não processar mais do que o piloto
    if len(ids) > 10:
        print("ERRO: O lote piloto deve processar somente arquivos específicos.", file=sys.stderr)
        sys.exit(1)

    code = asyncio.run(
        run_pilot(
            file_ids=ids,
            dry_run=args.dry_run,
            execute=args.execute,
            test_query=args.test_query,
            credentials_path=args.credentials_path,
        )
    )
    sys.exit(code)


if __name__ == "__main__":
    main()
