# Imagem base Python slim
FROM python:3.12-slim

# Evita geração de arquivos .pyc e ativa buffer imediato de stdout/stderr
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Instalação de pacotes do sistema para OCR com suporte a português
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-por \
    && rm -rf /var/lib/apt/lists/*

# Instalação das dependências mínimas (Torch CPU otimizado para container)
COPY requirements.txt .
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install --no-cache-dir -r requirements.txt

# Cópia do código-fonte do backend
COPY app/ ./app

# Porta padrão de execução
EXPOSE 8000

# Execução do servidor ASGI
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
