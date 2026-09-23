"""CLI Operacional de Reindexação Controlada de Respostas Homologadas da Curadoria.

Permite simular (dry-run) e persistir (execute) as respostas publicadas da esteira de
curadoria institucional (curation_queue) na tabela vetorial (document_chunks).

Uso:
  # 1. Simulação segura (Dry-run de todos os itens publicados):
  python scripts/reindex_curation_cli.py --dry-run

  # 2. Reindexação de um único item específico em staging:
  python scripts/reindex_curation_cli.py --execute --item-id 5558fd87-6e9f-4f6c-851b-fa2ec971fbef

  # 3. Execução em lote com limite:
  python scripts/reindex_curation_cli.py --execute --limit 5
"""

import argparse
import asyncio
import os
import sys
import time

# Configura path raiz do backend
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from app.core.config import get_settings
from app.services.curation_reindexer import CurationReindexerService, mask_id, sanitize_message


def print_banner(dry_run: bool) -> None:
    settings = get_settings()
    env_name = settings.APP_ENV.upper()
    mode_label = "SIMULAÇÃO (DRY-RUN - SOMENTE LEITURA)" if dry_run else "EXECUÇÃO REAL (PERSISTÊNCIA EM BANCO)"

    print("=" * 80)
    print("REINDEXAÇÃO CONTROLADA DE RESPOSTAS HOMOLOGADAS - CHAT-BOT-DEPGI")
    print(f"Ambiente: {env_name} | Modo: {mode_label}")
    print("=" * 80)


def print_report(result: dict, elapsed: float) -> None:
    dry_run = result.get("dry_run", True)
    total_found = result.get("total_found", 0)
    indexed_count = result.get("indexed_count", 0)
    candidate_count = indexed_count if dry_run else 0
    skipped_count = result.get("skipped_count", 0)
    error_count = result.get("error_count", 0)
    model = result.get("embedding_model", "intfloat/multilingual-e5-small")
    dim = result.get("vector_dimension", 384)

    print("\nTABELA DE ITENS PROCESSADOS:")
    print("-" * 85)
    print(f"{'ID MASCARADO':<22} | {'STATUS':<26} | {'HASH':<16} | {'INFO'}")
    print("-" * 85)

    for it in result.get("items", []):
        iid = it.get("id", "N/A")
        st = it.get("status", "N/A")
        h = it.get("content_hash", "N/A")
        msg = it.get("message") or it.get("error_message") or (f"chunk_idx: {it.get('chunk_index')}")
        print(f"{iid:<22} | {st:<26} | {h:<16} | {msg}")

    print("-" * 85)
    print("\nRELATÓRIO CONSOLIDADO:")
    print(f"  - Modo Operacional:         {'DRY-RUN (Simulação)' if dry_run else 'EXECUÇÃO EFETIVA'}")
    print(f"  - Total de Itens Avaliados: {total_found}")
    print(f"  - Candidatos à Indexação:    {candidate_count}" if dry_run else f"  - Total Indexado:           {indexed_count}")
    print(f"  - Total Ignorado (Idempot): {skipped_count}")
    print(f"  - Total com Erro:           {error_count}")
    print(f"  - Provedor de Embeddings:   {model} (dimensão: {dim})")
    print(f"  - Tempo de Execução:        {round(elapsed, 2)}s")

    if dry_run:
        print("\n[INFO] Nenhuma alteração foi realizada no Supabase.")
        print("Para gravar os chunks no banco vetorial, execute com a flag: --execute")
    else:
        print("\n[INFO] Chunks persistidos com sucesso no contêiner 'Base de Conhecimento Curada - DEPGI'.")


async def main() -> int:
    parser = argparse.ArgumentParser(
        description="Reindexação controlada das respostas homologadas da esteira de curadoria."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Executa em modo simulação (somente leitura, sem persistir chunks no Supabase).",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        default=False,
        help="Executa a persistência efetiva no banco de dados Supabase.",
    )
    parser.add_argument(
        "--item-id",
        type=str,
        default=None,
        help="ID específico (UUID) do item de curadoria a ser reindexado pontualmente.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limite máximo de itens a processar.",
    )

    args = parser.parse_args()

    # Se --execute não for informado expressamente, assume modo dry-run por segurança
    dry_run = not args.execute

    print_banner(dry_run=dry_run)

    start_time = time.time()
    reindexer = CurationReindexerService()

    try:
        result = await reindexer.reindex_items(
            dry_run=dry_run,
            single_item_id=args.item_id,
            limit=args.limit,
        )
        elapsed = time.time() - start_time
        print_report(result, elapsed)
        return 0 if result.get("error_count", 0) == 0 else 1

    except Exception as exc:
        sanitized_err = sanitize_message(str(exc))
        print(f"\n[ERRO OPERACIONAL]: {sanitized_err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
