"""Protocolo simulado para testes de recuperação/metadados, sem avaliação semântica real."""

import json
import re


def protocol_response(messages, answer=None):
    if messages[0]["content"].startswith("Você verifica suporte documental"):
        payload = json.loads(messages[1]["content"])
        return json.dumps({"checks": [{"citation_id": pair["citation_id"], "supported": True}
                                       for pair in payload["pairs"]]})
    if answer == "Não encontrei informação suficiente nos documentos consultados.":
        return '{"claims":[]}'
    context = messages[1]["content"].split("CONTEXTO DOCUMENTAL RECUPERADO:\n")[1].split("\n\nPERGUNTA DO COLABORADOR:")[0]
    blocks = re.findall(r"--- FONTE \[(\d+)\] ---\n[^\n]+\nTrecho:\n(.*?)(?=\n--- FONTE|\Z)", context, re.S)
    return json.dumps({"claims": [
        {"text": answer if answer and len(blocks) == 1 else content[:500].strip(),
         "citations": [{"evidence_id": source_id, "quote": content[:500].strip().removesuffix(" [...]")}]}
        for source_id, content in blocks
    ]})
