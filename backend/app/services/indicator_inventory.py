"""Inventário auditável dos indicadores da aba vigente do painel piloto."""

import re
from typing import Any

from app.models.attribution import AttributedClaim, AttributionDiagnostics, EvidenceReference
from app.models.retrieval import RetrievalDiagnostics, SourceCitation
from app.services.retrieval import canonical


def is_indicator_inventory_query(query: str) -> bool:
    """Aplica o inventário completo somente a perguntas sobre a lista inteira."""
    text = canonical(query).rstrip(" ?!.")
    return bool(re.fullmatch(
        r"(?:quais (?:sao )?(?:os )?indicadores|liste os indicadores|listar indicadores)"
        r"(?: (?:temos|existem|da depgi|da diretoria|do painel|do painel da diretoria))?",
        text,
    ))


def _names_in_chunk(content: str) -> list[str]:
    """Lê INDICADOR e eventuais quebras de linha dentro da célula do Excel."""
    lines = content.splitlines()
    names = []
    for index, line in enumerate(lines):
        match = re.match(r"^\s*INDICADOR\s*:\s*(.+?)\s*$", line, flags=re.IGNORECASE)
        if not match:
            continue
        parts = [match[1].strip()]
        for following in lines[index + 1:]:
            stripped = following.strip()
            if not stripped or re.match(r"^[^:]+:\s+", stripped):
                break
            parts.append(stripped)
        name = " ".join(parts)
        if name:
            names.append(name)
    return names


def build_indicator_inventory(
    chunks: list[dict[str, Any]], expected_count: int,
) -> tuple[list[str], list[SourceCitation], AttributionDiagnostics, RetrievalDiagnostics]:
    """Extrai nomes únicos e comprova cada um por ocorrência literal no chunk."""
    indicators: dict[str, tuple[str, dict[str, Any]]] = {}
    for chunk in chunks:
        content = str(chunk.get("content") or "")
        for name in _names_in_chunk(content):
            key = canonical(name)
            if key not in indicators:
                indicators[key] = (name, chunk)

    if len(indicators) != expected_count:
        raise ValueError(
            f"A aba vigente contém {len(indicators)} nomes de indicadores distintos; "
            f"eram esperados {expected_count}."
        )

    names, sources, claims = [], [], []
    for number, (name, chunk) in enumerate(indicators.values(), start=1):
        evidence_id = str(number)
        names.append(name)
        sources.append(SourceCitation(
            file_name=chunk["file_name"], sheet_name=chunk["sheet_name"],
            method=chunk.get("method") or "native", confidence=chunk.get("confidence"),
            web_view_link=chunk.get("web_view_link"), source_document_id=chunk.get("document_id"),
            chunk_id=chunk.get("id"), evidence_id=evidence_id,
            support_status="verified", supporting_quotes=[name],
        ))
        claims.append(AttributedClaim(
            text=name, citations=[EvidenceReference(evidence_id=evidence_id, quote=name)],
        ))
    attribution = AttributionDiagnostics(
        status="verified", reason="deterministic_inventory",
        claims_checked=len(claims), citations_checked=len(claims), claims=claims,
    )
    diagnostics = RetrievalDiagnostics(
        candidates_found=len(chunks), normalized_evidences=len(names), evidence_groups=len(names),
    )
    return names, sources, attribution, diagnostics
