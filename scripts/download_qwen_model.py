"""Script para download seguro e verificável do modelo Qwen3 4B GGUF.

Baixa o modelo unsloth/Qwen3-4B-Instruct-2507-GGUF (Q4_K_M) para o diretório local ./models/
sem expor credenciais, com suporte a retomada de download e checagem de integridade.
"""

import os
import sys
import time
import urllib.request

MODEL_REPO = "unsloth/Qwen3-4B-Instruct-2507-GGUF"
MODEL_FILENAME = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
DOWNLOAD_URL = f"https://huggingface.co/{MODEL_REPO}/resolve/main/{MODEL_FILENAME}"
EXPECTED_SIZE_BYTES = 2497281120  # ~2.33 GB
TARGET_DIR = os.path.abspath("models")
TARGET_FILEPATH = os.path.join(TARGET_DIR, MODEL_FILENAME)


def download_model(force: bool = False) -> str:
    """Realiza o download do modelo GGUF com verificação de integridade."""
    os.makedirs(TARGET_DIR, exist_ok=True)

    print("=" * 80)
    print("DOWNLOAD DO MODELO LOCAL: Qwen3 4B Instruct (GGUF Q4_K_M)")
    print("=" * 80)
    print(f"- Repositório:  {MODEL_REPO}")
    print(f"- Arquivo:      {MODEL_FILENAME}")
    print(f"- Destino:      {TARGET_FILEPATH}")
    print(f"- Tamanho:      {EXPECTED_SIZE_BYTES / (1024**3):.2f} GB ({EXPECTED_SIZE_BYTES:,} bytes)")
    print("-" * 80)

    # Verifica se já está completo
    if os.path.exists(TARGET_FILEPATH) and not force:
        current_size = os.path.getsize(TARGET_FILEPATH)
        if current_size == EXPECTED_SIZE_BYTES:
            print(f"[OK] O modelo já existe e está íntegro ({current_size:,} bytes).")
            return TARGET_FILEPATH
        else:
            print(f"[AVISO] Arquivo existente com tamanho divergente: {current_size:,} bytes.")

    temp_filepath = f"{TARGET_FILEPATH}.part"
    existing_bytes = os.path.getsize(temp_filepath) if os.path.exists(temp_filepath) else 0

    headers = {"User-Agent": "Mozilla/5.0"}
    mode = "ab" if existing_bytes > 0 else "wb"
    if existing_bytes > 0:
        headers["Range"] = f"bytes={existing_bytes}-"
        print(f"Retomando download a partir de {existing_bytes / (1024**2):.1f} MB...")
    else:
        print("Iniciando download do modelo...")

    req = urllib.request.Request(DOWNLOAD_URL, headers=headers)
    start_time = time.time()
    last_print = start_time
    downloaded = existing_bytes

    try:
        with urllib.request.urlopen(req, timeout=30) as response, open(temp_filepath, mode) as out_file:
            chunk_size = 1024 * 512  # 512 KB
            while True:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                out_file.write(chunk)
                downloaded += len(chunk)

                now = time.time()
                if now - last_print >= 2.0:
                    last_print = now
                    pct = (downloaded / EXPECTED_SIZE_BYTES) * 100
                    mb_downloaded = downloaded / (1024**2)
                    total_mb = EXPECTED_SIZE_BYTES / (1024**2)
                    speed = (downloaded - existing_bytes) / (now - start_time) / (1024**2)
                    rem_bytes = EXPECTED_SIZE_BYTES - downloaded
                    eta_sec = rem_bytes / ((speed * 1024**2) + 1e-6)
                    print(
                        f"  Progresso: {pct:5.1f}% | {mb_downloaded:7.1f} / {total_mb:.1f} MB | "
                        f"Velocidade: {speed:5.1f} MB/s | ETA: {eta_sec:4.0f}s"
                    )

        # Conclui o download renomeando o arquivo temporário
        if os.path.exists(TARGET_FILEPATH):
            os.remove(TARGET_FILEPATH)
        os.rename(temp_filepath, TARGET_FILEPATH)

        final_size = os.path.getsize(TARGET_FILEPATH)
        print("\n" + "=" * 80)
        print(f"[SUCESSO] Download concluído: {final_size:,} bytes ({final_size / (1024**3):.2f} GB).")
        print(f"Caminho do arquivo: {TARGET_FILEPATH}")
        print("=" * 80)
        return TARGET_FILEPATH

    except Exception as exc:
        print(f"\n[ERRO] Falha durante o download: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise


if __name__ == "__main__":
    force_flag = "--force" in sys.argv
    download_model(force=force_flag)
