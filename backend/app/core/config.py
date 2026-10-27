"""Configurações centralizadas da aplicação utilizando Pydantic Settings."""

from functools import lru_cache
from typing import Any, Optional
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configurações da aplicação carregadas a partir de variáveis de ambiente ou arquivo .env."""

    # Aplicação
    APP_ENV: str = "development"
    APP_NAME: str = "bot-institucional-emserh"
    LOG_LEVEL: str = "INFO"

    # Backend
    BACKEND_PORT: int = 8000
    CORS_ORIGINS: str = "http://localhost:3000"

    # Supabase (sempre lido de ambiente seguro, sem valores reais em código)
    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_JWT_SECRET: str

    @field_validator("SUPABASE_JWT_SECRET", mode="before")
    @classmethod
    def validate_jwt_secret(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            raise ValueError("SUPABASE_JWT_SECRET é obrigatório e não pode ser vazio.")
        return v

    # Google Drive
    GOOGLE_SERVICE_ACCOUNT_HOST_PATH: str = ""
    GOOGLE_SERVICE_ACCOUNT_JSON_PATH: str = "/run/secrets/google-service-account.json"
    GOOGLE_DRIVE_FOLDER_IDS: str = ""

    # Regras de Negócio e Governança EMSERH
    EMSERH_EMAIL_DOMAIN: str = "@emserh.ma.gov.br"
    INITIAL_ADMIN_EMAIL: str = "alicio.souza@emserh.ma.gov.br"
    INVITE_EXPIRATION_HOURS: int = 24
    PASSWORD_RESET_EXPIRATION_HOURS: int = 24

    # Provedor LLM Genérico (Compatível com OpenAI ou Local)
    LLM_PROVIDER: str = "openai_compatible"
    LLM_BASE_URL: Optional[str] = "https://api.groq.com/openai/v1"
    LLM_API_KEY: Optional[str] = None
    LLM_MODEL: Optional[str] = "openai/gpt-oss-120b"
    LLM_TIMEOUT_SECONDS: float = 30.0
    LLM_FALLBACK_ENABLED: bool = False

    # LLM Local (Qwen3 4B via llama-server)
    LLM_API_BASE_URL: str = "http://localhost:8080/v1"
    LLM_MODEL_NAME: str = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
    LLM_TEMPERATURE: float = 0.2
    LLM_MAX_TOKENS: int = 350
    LLM_CONTEXT_WINDOW: int = 4096
    LLM_LOCAL_TIMEOUT_SECONDS: float = 240.0
    LLM_TOP_K: int = 3
    LLM_SIMILARITY_THRESHOLD: float = 0.4

    # Inventário completo do painel vigente no piloto. A revisão é uma decisão
    # editorial explícita; não deve ser inferida do ranking vetorial.
    INDICATOR_PANEL_FILE_NAME: str = "Anexo II – Painel de Indicadores da Diretoria.xlsx"
    INDICATOR_PANEL_ACTIVE_SHEET: str = "INDICADORES - 2026_rev02"
    INDICATOR_PANEL_EXPECTED_COUNT: int = 28

    # LLM Fallback Local (Qwen3 1.7B via llama-server)
    LLM_FALLBACK_API_BASE_URL: str = "http://localhost:8081/v1"
    LLM_FALLBACK_MODEL_NAME: str = "Qwen3-1.7B-Q4_K_M.gguf"
    LLM_FALLBACK_TIMEOUT_SECONDS: float = 15.0

    # Provedor Groq (Legado / Compatibilidade retroativa)
    GROQ_API_KEY: Optional[str] = None
    GROQ_MODEL: Optional[str] = None
    GROQ_TIMEOUT_SECONDS: float = 30.0

    # Provedor Gemini (Opcional - interface futura)
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-flash-latest"
    GEMINI_TIMEOUT_SECONDS: float = 60.0

    @property
    def effective_llm_api_key(self) -> Optional[str]:
        """Retorna a chave ativa do LLM, aceitando LLM_API_KEY ou GROQ_API_KEY."""
        return self.LLM_API_KEY or self.GROQ_API_KEY

    @property
    def effective_llm_base_url(self) -> str:
        """Retorna a base_url ativa do LLM."""
        if self.LLM_BASE_URL and self.LLM_BASE_URL.strip():
            return self.LLM_BASE_URL.rstrip("/")
        return "https://api.groq.com/openai/v1"

    @property
    def effective_llm_model(self) -> str:
        """Retorna o modelo configurado, aceitando LLM_MODEL ou GROQ_MODEL."""
        return self.LLM_MODEL or self.GROQ_MODEL or "openai/gpt-oss-120b"

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
        hide_input_in_errors=True,
    )


@lru_cache
def get_settings() -> Settings:
    """Retorna uma instância singleton com as configurações ativas."""
    return Settings()
