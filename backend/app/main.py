"""Ponto de entrada da aplicação FastAPI do Bot Institucional EMSERH."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.admin import router as admin_router
from app.api.v1.auth import router as auth_router
from app.api.v1.chat import router as chat_router
from app.api.v1.curation import router as curation_router
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(
    title="Bot Institucional EMSERH - Backend API",
    version="1.0.1",
    description="API do assistente institucional da EMSERH (Etapa 1 - Banco de dados e autenticação).",
)

# Configuração de CORS
origins = [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["Health"])
def health_check() -> dict:
    """Retorna o estado operacional mínimo da aplicação."""
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "message": "Serviço operacional (Etapa 1 - Banco de dados e autenticação)",
    }


# Inclusão dos roteadores da API v1
app.include_router(auth_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(curation_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
