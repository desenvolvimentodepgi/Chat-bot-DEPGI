"""Testes unitários para o script de diagnóstico do schema pgvector (scripts/verify_pgvector_schema.py).

Valida todas as classificações de resposta HTTP, dimensões de vetor e prevenção de vazamento de credenciais.
"""

import asyncio
import json
from pathlib import Path
import sys
from typing import Any, Dict

import httpx

# Garante que a raiz do projeto esteja no sys.path para importar scripts.verify_pgvector_schema
ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.verify_pgvector_schema import (
    check_rpc,
    check_table,
    sanitize_secret,
)

FAKE_BASE_URL = "https://mock-supabase-project.supabase.co"
FAKE_HEADERS = {
    "apikey": "fake-anon-key-12345",
    "Authorization": "Bearer fake-anon-key-12345",
    "Content-Type": "application/json",
}


def test_check_rpc_http_200_empty_list():
    """Cenário 1: HTTP 200 com lista vazia -> RPC operacional, nenhum chunk encontrado."""
    async def _test():
        received_payload: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal received_payload
            assert request.method == "POST"
            assert request.url.path == "/rest/v1/rpc/match_documents"
            received_payload = json.loads(request.content)
            return httpx.Response(200, json=[])

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers=FAKE_HEADERS,
                base_url=FAKE_BASE_URL,
            )

        assert ok is True
        assert "RPC operacional; nenhum chunk vetorizado encontrado." in msg

        # Validação do payload enviado: exatamente 384 dimensões e parâmetros esperados
        assert "query_embedding" in received_payload
        assert len(received_payload["query_embedding"]) == 384
        assert all(val == 0.0 for val in received_payload["query_embedding"])
        assert received_payload["match_threshold"] == 0.0
        assert received_payload["match_count"] == 1

    asyncio.run(_test())


def test_check_rpc_http_200_with_results():
    """Cenário 1b: HTTP 200 com resultados -> RPC operacional com chunks retornados."""
    async def _test():
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=[{"id": "doc-1", "similarity": 0.89}])

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers=FAKE_HEADERS,
                base_url=FAKE_BASE_URL,
            )

        assert ok is True
        assert "1 chunk(s) retornado(s)" in msg

    asyncio.run(_test())


def test_check_rpc_http_400():
    """Cenário 2: HTTP 400 -> RPC presente, erro de formato/conversão do vetor."""
    async def _test():
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                400,
                json={"code": "22P02", "message": "invalid input syntax for type vector: \"invalid\""},
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers=FAKE_HEADERS,
                base_url=FAKE_BASE_URL,
            )

        assert ok is False
        assert "RPC presente, mas erro no formato/conversão" in msg
        assert "HTTP 400" in msg

    asyncio.run(_test())


def test_check_rpc_http_422():
    """Cenário 2b: HTTP 422 -> Parâmetro não processável."""
    async def _test():
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                422,
                json={"message": "Unprocessable entity in RPC parameters"},
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers=FAKE_HEADERS,
                base_url=FAKE_BASE_URL,
            )

        assert ok is False
        assert "RPC presente, mas erro no formato/conversão" in msg
        assert "HTTP 422" in msg

    asyncio.run(_test())


def test_check_rpc_http_404_schema_cache_or_unexposed():
    """Cenário 3: HTTP 404 -> Schema cache desatualizado, endpoint não exposto ou projeto incorreto."""
    async def _test():
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                404,
                json={
                    "code": "PGRST202",
                    "message": "Could not find the function public.match_documents in the schema cache",
                },
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers=FAKE_HEADERS,
                base_url=FAKE_BASE_URL,
            )

        assert ok is False
        assert "HTTP 404" in msg
        assert "schema cache desatualizado" in msg
        assert "função ausente no schema public" in msg
        # Não conclui automaticamente que a função não existe no PostgreSQL
        assert "projeto Supabase incorreto" in msg

    asyncio.run(_test())


def test_check_rpc_http_401_and_403():
    """Cenário 4: HTTP 401 ou 403 -> Problema de autenticação ou credencial no .env."""
    async def _test():
        # Teste 401
        transport_401 = httpx.MockTransport(lambda req: httpx.Response(401, json={"message": "Invalid JWT"}))
        async with httpx.AsyncClient(transport=transport_401) as client:
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers=FAKE_HEADERS,
                base_url=FAKE_BASE_URL,
            )
        assert ok is False
        assert "HTTP 401" in msg
        assert "autenticação ou permissão" in msg

        # Teste 403
        transport_403 = httpx.MockTransport(lambda req: httpx.Response(403, json={"message": "Forbidden"}))
        async with httpx.AsyncClient(transport=transport_403) as client:
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers=FAKE_HEADERS,
                base_url=FAKE_BASE_URL,
            )
        assert ok is False
        assert "HTTP 403" in msg
        assert "autenticação ou permissão" in msg

    asyncio.run(_test())


def test_check_rpc_incorrect_vector_dimension():
    """Cenário 5: Vetor de teste com dimensão diferente de 384."""
    async def _test():
        call_count = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            return httpx.Response(200, json=[])

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            # Vetor com 128 dimensões em vez de 384
            short_vector = [0.0] * 128
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers=FAKE_HEADERS,
                test_vector=short_vector,
                expected_dim=384,
                base_url=FAKE_BASE_URL,
            )

        assert ok is False
        assert "dimensão incorreta: 128" in msg
        assert "esperado: 384 dimensões" in msg
        # Confirma que a requisição nem sequer foi enviada com dimensão inválida
        assert call_count == 0

    asyncio.run(_test())


def test_sanitization_no_secrets_in_logs_and_errors():
    """Cenário 6: Confirmação de que nenhum segredo (JWT, API key, URL) aparece nos logs/erros."""
    sensitive_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.doNotLeakThisSignature"
    secret_key = "super-secret-service-role-key-9999"
    secret_url = "https://sensitive-project.supabase.co"

    # Teste direto da função sanitize_secret
    raw_message = (
        f"Erro de conexão com {secret_url}/rest/v1/rpc/match_documents "
        f"usando chave {secret_key} e Authorization: Bearer {sensitive_jwt}"
    )

    clean = sanitize_secret(raw_message, extra_secrets=[secret_key, secret_url])

    assert secret_url not in clean
    assert secret_key not in clean
    assert sensitive_jwt not in clean
    assert "[JWT_REDACTED]" in clean or "[SECRET_REDACTED]" in clean

    # Teste via check_rpc simulando corpo de erro que reflete a chave ou JWT
    async def _test():
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                500,
                text=f"Internal database crash with key {secret_key} on {sensitive_jwt}",
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers={"apikey": secret_key},
                base_url=FAKE_BASE_URL,
            )

        assert ok is False
        assert secret_key not in msg
        assert sensitive_jwt not in msg
        assert "[JWT_REDACTED]" in msg or "[SECRET_REDACTED]" in msg

    asyncio.run(_test())


def test_check_rpc_http_500():
    """Cenário extra: HTTP 500 -> Erro remoto do Supabase ou interno da função."""
    async def _test():
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"message": "PostgreSQL internal error in function"})

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            ok, msg = await check_rpc(
                client,
                rpc_name="match_documents",
                headers=FAKE_HEADERS,
                base_url=FAKE_BASE_URL,
            )

        assert ok is False
        assert "HTTP 500" in msg
        assert "Erro interno remoto do Supabase" in msg

    asyncio.run(_test())
