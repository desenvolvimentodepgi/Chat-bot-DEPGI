"""Módulo seguro para extrair IDs de pastas do relatório e atualizar o arquivo .env."""

import json
import os
import shutil
from typing import List, Tuple


def extract_folder_ids_from_report(report_path: str) -> List[str]:
    """Lê o relatório JSON de pastas descobertas, extrai e desduplica os IDs.

    Levanta FileNotFoundError se o relatório não existir.
    Levanta ValueError se o JSON for inválido, vazio ou não contiver IDs.
    """
    if not os.path.exists(report_path):
        raise FileNotFoundError(f"Relatório não encontrado em: {report_path}")

    try:
        with open(report_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        raise ValueError("Relatório JSON inválido ou corrompido.") from exc

    if not isinstance(data, list):
        raise ValueError("Estrutura do relatório inválida: esperado uma lista de pastas.")

    if not data:
        raise ValueError("Nenhuma pasta encontrada no relatório. O arquivo .env não será alterado.")

    raw_ids: List[str] = []
    for item in data:
        if isinstance(item, dict):
            fid = item.get("file_id") or item.get("id")
            if fid and isinstance(fid, str) and fid.strip():
                raw_ids.append(fid.strip())

    if not raw_ids:
        raise ValueError("Nenhum ID de pasta válido encontrado no relatório.")

    # Remove duplicados preservando a ordem original
    seen = set()
    unique_ids: List[str] = []
    for fid in raw_ids:
        if fid not in seen:
            seen.add(fid)
            unique_ids.append(fid)

    return unique_ids


def apply_folder_ids_to_env(
    env_path: str,
    folder_ids: List[str],
    backup: bool = True,
) -> Tuple[bool, str]:
    """Aplica a lista de IDs na variável GOOGLE_DRIVE_FOLDER_IDS do arquivo .env.

    - Preserva rigorosamente todas as demais variáveis e comentários.
    - Cria backup (.env.bak) por padrão antes de qualquer escrita.
    - Garante que nenhuma credencial ou valor sensível seja exibido.
    """
    if not folder_ids:
        raise ValueError("Lista de IDs vazia. Nenhuma alteração foi realizada no .env.")

    if not os.path.exists(env_path):
        raise FileNotFoundError(f"Arquivo .env não encontrado em: {env_path}")

    # Cria backup antes da alteração
    if backup:
        backup_path = f"{env_path}.bak"
        shutil.copy2(env_path, backup_path)

    with open(env_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    joined_ids = ",".join(folder_ids)
    target_key = "GOOGLE_DRIVE_FOLDER_IDS"
    found = False
    updated_lines: List[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k == target_key:
                updated_lines.append(f"{target_key}={joined_ids}\n")
                found = True
                continue
        updated_lines.append(line)

    if not found:
        if updated_lines and not updated_lines[-1].endswith("\n"):
            updated_lines.append("\n")
        updated_lines.append(f"{target_key}={joined_ids}\n")

    with open(env_path, "w", encoding="utf-8") as f:
        f.writelines(updated_lines)

    return True, f"Variável {target_key} atualizada com {len(folder_ids)} IDs com sucesso."
