"""Cliente desacoplado para integração com serviços reais do Supabase (Auth e PostgreSQL)."""

from typing import Any, Dict, List, Optional
import httpx

from app.core.config import get_settings


class SupabaseClient:
    """Cliente HTTP desacoplado para operações diretas com o Supabase."""

    url: str = ""
    anon_key: str = ""
    service_key: str = ""
    is_configured: bool = False

    def __init__(
        self,
        url: Optional[str] = None,
        anon_key: Optional[str] = None,
        service_key: Optional[str] = None,
    ):
        settings = get_settings()
        self.url = (url or settings.SUPABASE_URL).rstrip("/")
        self.anon_key = anon_key or settings.SUPABASE_ANON_KEY
        self.service_key = service_key or settings.SUPABASE_SERVICE_ROLE_KEY
        self.is_configured = bool(self.url and self.anon_key)

    def _ensure_configured(self) -> None:
        """Verifica se o cliente possui as credenciais mínimas configuradas."""
        if not self.is_configured:
            raise RuntimeError(
                "SupabaseClient não está configurado. Defina SUPABASE_URL e SUPABASE_ANON_KEY no arquivo .env."
            )

    def _get_headers(self, use_service_key: bool = False) -> Dict[str, str]:
        key = self.service_key if use_service_key else self.anon_key
        return {
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    async def sign_up(self, email: str, password: str, metadata: Dict[str, Any]) -> Dict[str, Any]:
        """Solicita criação de conta real ao Supabase Auth."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self.url}/auth/v1/signup",
                headers=self._get_headers(use_service_key=False),
                json={"email": email, "password": password, "data": metadata},
            )
            if resp.status_code >= 400:
                raise ValueError(
                    resp.json().get("msg")
                    or resp.json().get("error_description")
                    or "Falha ao registrar usuário no Supabase Auth"
                )
            return resp.json()

    async def sign_in(self, email: str, password: str) -> Dict[str, Any]:
        """Autentica usuário real junto ao Supabase Auth."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self.url}/auth/v1/token?grant_type=password",
                headers=self._get_headers(use_service_key=False),
                json={"email": email, "password": password},
            )
            if resp.status_code >= 400:
                raise ValueError("Credenciais inválidas ou e-mail corporativo não confirmado.")
            return resp.json()

    async def recover_password(self, email: str) -> Dict[str, Any]:
        """Solicita redefinição de senha real junto ao Supabase Auth."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self.url}/auth/v1/recover",
                headers=self._get_headers(use_service_key=False),
                json={"email": email},
            )
            if resp.status_code >= 400:
                raise ValueError("Erro ao solicitar recuperação de senha no Supabase.")
            return resp.json()

    async def get_profile(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Busca o perfil do usuário na tabela public.profiles via PostgREST."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{self.url}/rest/v1/profiles?id=eq.{user_id}&select=*",
                headers=self._get_headers(use_service_key=True),
            )
            if resp.status_code == 200 and resp.json():
                return resp.json()[0]
            return None

    async def update_profile(self, user_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Atualiza campos do perfil do usuário na tabela public.profiles."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.patch(
                f"{self.url}/rest/v1/profiles?id=eq.{user_id}",
                headers=self._get_headers(use_service_key=True),
                json=updates,
            )
            if resp.status_code >= 400 or not resp.json():
                raise ValueError("Falha ao atualizar perfil no banco de dados.")
            return resp.json()[0]

    async def list_profiles(
        self, page: int = 1, page_size: int = 20, role: Optional[str] = None, status: Optional[str] = None
    ) -> Dict[str, Any]:
        """Lista perfis de colaboradores (restrito a administradores)."""
        self._ensure_configured()
        params = f"select=*&order=created_at.desc&limit={page_size}&offset={(page - 1) * page_size}"
        if role:
            params += f"&role=eq.{role}"
        if status:
            params += f"&status=eq.{status}"

        async with httpx.AsyncClient(timeout=10.0) as client:
            headers = self._get_headers(use_service_key=True)
            headers["Prefer"] = "count=exact"
            resp = await client.get(f"{self.url}/rest/v1/profiles?{params}", headers=headers)
            content_range = resp.headers.get("content-range", "0-0/0")
            total = int(content_range.split("/")[-1]) if "/" in content_range else len(resp.json())
            return {"total": total, "items": resp.json() if resp.status_code == 200 else []}

    async def create_admin_invite(
        self, email: str, invited_by: str, token_hash: str, expires_at: str
    ) -> Dict[str, Any]:
        """Registra um convite administrativo no Supabase."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self.url}/rest/v1/admin_invites",
                headers=self._get_headers(use_service_key=True),
                json={"email": email, "invited_by": invited_by, "token_hash": token_hash, "expires_at": expires_at},
            )
            if resp.status_code >= 400 or not resp.json():
                raise ValueError("Erro ao registrar convite administrativo no Supabase.")
            return resp.json()[0]

    async def insert_audit_log(
        self, admin_id: str, action: str, target_user_id: Optional[str], details: Dict[str, Any], ip_address: Optional[str]
    ) -> Dict[str, Any]:
        """Insere um log na tabela append-only public.admin_audit_logs."""
        self._ensure_configured()
        record = {
            "admin_id": admin_id,
            "action": action,
            "target_user_id": target_user_id,
            "details": details,
            "ip_address": ip_address,
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self.url}/rest/v1/admin_audit_logs",
                headers=self._get_headers(use_service_key=True),
                json=record,
            )
            if resp.status_code >= 400 or not resp.json():
                raise ValueError("Erro ao gravar log de auditoria no Supabase.")
            return resp.json()[0]

    async def list_audit_logs(self, limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
        """Lista os registros de auditoria administrativa."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{self.url}/rest/v1/admin_audit_logs?select=*&order=created_at.desc&limit={limit}&offset={offset}",
                headers=self._get_headers(use_service_key=True),
            )
            return resp.json() if resp.status_code == 200 else []

    async def count_active_admins(self, exclude_id: Optional[str] = None) -> int:
        """Conta quantos administradores ativos existem no banco de dados."""
        self._ensure_configured()
        query = f"{self.url}/rest/v1/profiles?role=eq.admin&status=eq.active&select=id"
        if exclude_id:
            query += f"&id=neq.{exclude_id}"

        async with httpx.AsyncClient(timeout=10.0) as client:
            headers = self._get_headers(use_service_key=True)
            headers["Prefer"] = "count=exact"
            resp = await client.get(query, headers=headers)
            content_range = resp.headers.get("content-range", "0-0/0")
            return int(content_range.split("/")[-1]) if "/" in content_range else len(resp.json())

    async def insert_curation_item(self, item_data: Dict[str, Any]) -> Dict[str, Any]:
        """Insere um registro na tabela public.curation_queue."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self.url}/rest/v1/curation_queue",
                headers=self._get_headers(use_service_key=True),
                json=item_data,
            )
            if resp.status_code >= 400 or not resp.json():
                raise ValueError(f"Erro ao inserir item na fila de curadoria: {resp.text}")
            return resp.json()[0]

    async def list_curation_items(
        self, status: Optional[str] = None, limit: int = 50, offset: int = 0
    ) -> Dict[str, Any]:
        """Lista registros da fila de curadoria com suporte a filtro por status e paginação."""
        self._ensure_configured()
        query = f"{self.url}/rest/v1/curation_queue?select=*&order=created_at.desc&limit={limit}&offset={offset}"
        if status:
            query += f"&status=eq.{status}"

        async with httpx.AsyncClient(timeout=10.0) as client:
            headers = self._get_headers(use_service_key=True)
            headers["Prefer"] = "count=exact"
            resp = await client.get(query, headers=headers)
            content_range = resp.headers.get("content-range", "0-0/0")
            is_success = 200 <= resp.status_code < 300
            payload = resp.json() if is_success else []
            total = int(content_range.split("/")[-1]) if "/" in content_range else len(payload)
            return {"total": total, "items": payload}

    async def get_curation_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        """Busca um item específico da fila de curadoria."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{self.url}/rest/v1/curation_queue?id=eq.{item_id}&select=*",
                headers=self._get_headers(use_service_key=True),
            )
            if resp.status_code == 200 and resp.json():
                return resp.json()[0]
            return None

    async def update_curation_item(self, item_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Atualiza campos de um item na fila de curadoria."""
        self._ensure_configured()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.patch(
                f"{self.url}/rest/v1/curation_queue?id=eq.{item_id}",
                headers=self._get_headers(use_service_key=True),
                json=updates,
            )
            if resp.status_code >= 400 or not resp.json():
                raise ValueError(f"Erro ao atualizar item de curadoria: {resp.text}")
            return resp.json()[0]


_default_supabase_client: Optional[SupabaseClient] = None


def get_supabase_client() -> SupabaseClient:
    """Provedor singleton/fábrica do cliente Supabase."""
    global _default_supabase_client
    if _default_supabase_client is None:
        _default_supabase_client = SupabaseClient()
    return _default_supabase_client
