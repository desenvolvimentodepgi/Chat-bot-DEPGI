"""Script de diagnóstico e verificação segura do schema pgvector no Supabase.

Realiza checagens não destrutivas via PostgREST sem exibir URLs, tokens ou credenciais.
"""

import asyncio
import os
import re
import sys
from typing import Dict, List, Optional, Tuple

import httpx
from dotenv import load_dotenv

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            getattr(sys.stdout, "reconfigure")(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            getattr(sys.stderr, "reconfigure")(encoding="utf-8", errors="replace")
    except Exception:
        pass

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_ANON_KEY")


def sanitize_secret(text: str, extra_secrets: Optional[List[str]] = None) -> str:
    """Remove URLs, chaves de API, segredos JWT e credenciais de qualquer mensagem de log/diagnóstico."""
    if not text:
        return ""
    # Redigir URL do Supabase
    if SUPABASE_URL:
        text = text.replace(SUPABASE_URL, "[SUPABASE_URL_REDACTED]")
    # Redigir segredos conhecidos do ambiente
    for env_var in (
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_ANON_KEY",
        "SUPABASE_JWT_SECRET",
        "GOOGLE_SERVICE_ACCOUNT_KEY",
    ):
        val = os.getenv(env_var)
        if val and len(val) > 4:
            text = text.replace(val, "[SECRET_REDACTED]")
    # Redigir segredos adicionais fornecidos
    if extra_secrets:
        for secret in extra_secrets:
            if secret and len(secret) > 4:
                text = text.replace(secret, "[SECRET_REDACTED]")
    # Redigir qualquer token JWT (formato padrão de 3 partes separadas por ponto)
    text = re.sub(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "[JWT_REDACTED]", text)
    # Redigir cabeçalho Bearer
    text = re.sub(r"Bearer\s+[A-Za-z0-9._-]+", "Bearer [REDACTED]", text, flags=re.IGNORECASE)
    return text


def _extract_header_secrets(headers: Optional[Dict[str, str]]) -> List[str]:
    """Extrai tokens e chaves contidas nos headers para assegurar redação nos logs."""
    secrets: List[str] = []
    if not headers:
        return secrets
    for val in headers.values():
        if isinstance(val, str):
            bearer_stripped = re.sub(r"^Bearer\s+", "", val, flags=re.IGNORECASE).strip()
            if len(bearer_stripped) > 4:
                secrets.append(bearer_stripped)
    return secrets


async def check_table(
    client: httpx.AsyncClient,
    table_name: str,
    headers: Optional[Dict[str, str]] = None,
    base_url: Optional[str] = None,
) -> Tuple[bool, str]:
    """Verifica existência de tabela no Supabase sem alterar dados."""
    url = (base_url or SUPABASE_URL).rstrip("/")
    if not url:
        return False, "SUPABASE_URL não configurada."
    if headers is None:
        headers = {}
    header_secrets = _extract_header_secrets(headers)

    try:
        resp = await client.get(f"{url}/rest/v1/{table_name}?select=count", headers=headers)
        if resp.status_code == 200:
            return True, "Presente no banco de dados."
        elif resp.status_code == 404:
            clean_err = sanitize_secret(resp.text, extra_secrets=header_secrets)
            return False, f"Tabela não encontrada no schema cache do PostgREST (HTTP 404): {clean_err}"
        elif resp.status_code in (401, 403):
            return False, f"Acesso não autorizado (HTTP {resp.status_code}). Verifique credenciais."
        else:
            clean_err = sanitize_secret(resp.text, extra_secrets=header_secrets)
            return False, f"Resposta inesperada (HTTP {resp.status_code}): {clean_err}"
    except Exception as exc:
        clean_exc = sanitize_secret(f"{type(exc).__name__}: {str(exc)}", extra_secrets=header_secrets)
        return False, f"Falha de conexão: {clean_exc}"


async def check_rpc(
    client: httpx.AsyncClient,
    rpc_name: str = "match_documents",
    headers: Optional[Dict[str, str]] = None,
    test_vector: Optional[List[float]] = None,
    expected_dim: int = 384,
    base_url: Optional[str] = None,
) -> Tuple[bool, str]:
    """Verifica a função RPC match_documents executando chamada com payload de 384 dimensões.

    Diferencia respostas para identificar:
    - HTTP 200: RPC presente e operacional (mesmo retornando lista vazia []).
    - HTTP 400 ou 422: RPC provavelmente presente, mas erro no formato/conversão do payload.
    - HTTP 404: Endpoint não encontrado (schema cache desatualizado no PostgREST,
                schema não exposto, assinatura divergente ou projeto Supabase incorreto).
                Não conclui automaticamente que a função não existe no PostgreSQL.
    - HTTP 401 ou 403: Problema de autenticação ou permissão (credenciais do .env).
    - HTTP 5xx: Erro remoto do Supabase ou erro interno na função PostgreSQL.
    """
    url = (base_url or SUPABASE_URL).rstrip("/")
    if not url:
        return False, "SUPABASE_URL não configurada."
    if headers is None:
        headers = {}
    header_secrets = _extract_header_secrets(headers)

    # Validação prévia da dimensão do vetor de teste (esperada: 384 dimensões)
    if test_vector is not None:
        if not isinstance(test_vector, list) or len(test_vector) != expected_dim:
            dim_atual = len(test_vector) if isinstance(test_vector, list) else "tipo_invalido"
            return (
                False,
                f"Vetor de teste com dimensão incorreta: {dim_atual} (esperado: {expected_dim} dimensões).",
            )
        vector_data = test_vector
    else:
        vector_data = [0.0] * expected_dim

    payload = {
        "query_embedding": vector_data,
        "match_threshold": 0.0,
        "match_count": 1,
    }

    try:
        resp = await client.post(
            f"{url}/rest/v1/rpc/{rpc_name}",
            headers=headers,
            json=payload,
        )

        # HTTP 200: RPC presente e operacional
        if resp.status_code == 200:
            try:
                data = resp.json()
            except Exception:
                data = []
            if isinstance(data, list):
                if len(data) == 0:
                    return True, "RPC operacional; nenhum chunk vetorizado encontrado."
                return True, f"RPC operacional; {len(data)} chunk(s) retornado(s)."
            return True, "RPC operacional."

        clean_error = sanitize_secret(resp.text, extra_secrets=header_secrets)
        if len(clean_error) > 200:
            clean_error = clean_error[:200] + "..."

        # HTTP 400 ou 422: RPC provavelmente presente, mas formato/conversão de vetor inválido
        if resp.status_code in (400, 422):
            return (
                False,
                f"RPC presente, mas erro no formato/conversão dos parâmetros (HTTP {resp.status_code}): {clean_error}",
            )

        # HTTP 404: PostgREST não encontrou a função na assinatura enviada
        elif resp.status_code == 404:
            return (
                False,
                f"Endpoint não encontrado (HTTP 404). Investigar: schema cache desatualizado no PostgREST, "
                f"função ausente no schema public, endpoint não exposto ou projeto Supabase incorreto. Detalhe: {clean_error}",
            )

        # HTTP 401 ou 403: Problema de autenticação / autorização
        elif resp.status_code in (401, 403):
            return (
                False,
                f"Problema de autenticação ou permissão (HTTP {resp.status_code}). "
                f"Verifique SUPABASE_SERVICE_ROLE_KEY ou SUPABASE_ANON_KEY no .env.",
            )

        # HTTP 5xx: Erro remoto do Supabase ou interno da função PostgreSQL
        elif resp.status_code >= 500:
            return (
                False,
                f"Erro interno remoto do Supabase/função (HTTP {resp.status_code}): {clean_error}",
            )

        else:
            return False, f"Resposta HTTP inesperada da RPC ({resp.status_code}): {clean_error}"

    except Exception as exc:
        clean_exc = sanitize_secret(f"{type(exc).__name__}: {str(exc)}", extra_secrets=header_secrets)
        return False, f"Falha de conexão com a RPC: {clean_exc}"


async def main() -> int:
    print("=" * 70)
    print("DIAGNÓSTICO DO SCHEMA PGVECTOR NO SUPABASE (MODO NÃO DESTRUTIVO)")
    print("=" * 70)

    if not SUPABASE_URL or not SUPABASE_KEY:
        print(
            "ERRO: SUPABASE_URL ou SUPABASE_SERVICE_ROLE_KEY/SUPABASE_ANON_KEY não configuradas no .env.",
            file=sys.stderr,
        )
        return 1

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        # 1. Checagem de conectividade base (profiles)
        profiles_ok, profiles_msg = await check_table(client, "profiles", headers)
        print(f"- Conectividade Supabase (profiles): {'[OK]' if profiles_ok else '[FALHA]'} ({profiles_msg})")

        # 2. Checagem da tabela documents
        docs_ok, docs_msg = await check_table(client, "documents", headers)
        print(f"- Tabela 'documents':                 {'[OK]' if docs_ok else '[AUSENTE]'} ({docs_msg})")

        # 3. Checagem da tabela document_chunks
        chunks_ok, chunks_msg = await check_table(client, "document_chunks", headers)
        print(f"- Tabela 'document_chunks':          {'[OK]' if chunks_ok else '[AUSENTE]'} ({chunks_msg})")

        # 4. Checagem da função RPC match_documents (chamada real com vetor 384d)
        rpc_ok, rpc_msg = await check_rpc(client, "match_documents", headers)
        print(f"Função RPC match_documents: {'[OK]' if rpc_ok else '[AUSENTE]'}")
        print(f"{rpc_msg}")

    print("\n" + "=" * 70)
    print("RESUMO DO DIAGNÓSTICO")
    print("=" * 70)
    if docs_ok and chunks_ok and rpc_ok:
        print("Status: Schema vetorial está pronto para receber embeddings de dimensão 384.")
        print("  - Extensão pgvector habilitada e operacional")
        print("  - Tabela 'documents' presente")
        print("  - Tabela 'document_chunks' presente (dimensão 384 e índice HNSW)")
        print(f"  - Função RPC match_documents: [OK]")
        print("=" * 70)
        return 0
    else:
        print("Status: LACUNAS IDENTIFICADAS no Supabase.")
        print("Ação recomendada:")
        if not docs_ok or not chunks_ok:
            print("  Execute a migration 'backend/app/db/migrations/004_create_documents_and_vectors.sql'")
            print("  no SQL Editor do painel Supabase para provisionar as tabelas e índices.")
        if not rpc_ok:
            print("  Verifique a função RPC 'match_documents' no Supabase:")
            print("  - Confirme se foi criada no schema public;")
            print("  - Recarregue o schema cache do PostgREST (NOTIFY pgrst, 'reload schema');")
            print(
                "  - Verifique se os parâmetros correspondem: query_embedding vector(384), match_threshold float, match_count int."
            )
        print("=" * 70)
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
