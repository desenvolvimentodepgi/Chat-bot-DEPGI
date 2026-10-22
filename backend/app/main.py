from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.admin import router as admin_router
from app.api.v1.auth import router as auth_router
from app.api.v1.chat import router as chat_router
from app.api.v1.curation import router as curation_router
from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Inicialização controlada com pré-aquecimento do modelo de embeddings."""
    logger.info("Aquecendo modelo de embeddings local na memória RAM...")
    try:
        from app.ingestion.embedding_provider import get_embedding_provider
        provider = get_embedding_provider()
        if hasattr(provider, "_get_model"):
            provider._get_model()
        logger.info("Modelo de embeddings carregado com sucesso na RAM. Consultas prontas para resposta instantânea.")
    except Exception as exc:
        logger.warning("Aviso durante o aquecimento de embeddings: %s", exc)
    yield


app = FastAPI(
    title="Bot Institucional EMSERH - Backend API",
    version="1.0.1",
    description="API do assistente institucional da EMSERH (Etapa 1 - Banco de dados e autenticação).",
    lifespan=lifespan,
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
