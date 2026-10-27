"""Planejamento e redução determinísticos de evidências. Não acessa banco nem LLM.

A equivalência é conservadora: só conteúdo idêntico após normalização de espaços
e remoção do cabeçalho de proveniência é deduplicado. Semelhança de entidade serve
para examinar divergências, nunca para descartar valores ou escolher uma revisão.
"""

import hashlib
import math
import re
import unicodedata
from collections import defaultdict
from typing import Any

from app.models.retrieval import (
    EvidenceConflict, NormalizedEvidence, QueryType, RetrievalDiagnostics,
    RetrievalPlan,
)


def canonical(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    return " ".join("".join(c for c in value if not unicodedata.combining(c)).casefold().split())


def classify_query(query: str) -> QueryType:
    text = canonical(query)
    if re.search(r"\b(compar\w*|diferencas?|versus|vs)\b", text):
        return "comparison"
    if re.search(r"\b(resum\w*|sintese|sumarize|visao geral)\b", text):
        return "summary"
    if re.search(r"\b(liste|listar|enumere|catalogo|inventario)\b", text) or re.search(
        r"\b(quais|que)\b.+\b(temos|existem|disponiveis|disponivel|ha|possui|possuimos)\b", text
    ):
        return "inventory"
    if re.match(r"^(qual|quais|quem|quando|onde|como|quanto|quantos|quantas)\b", text):
        return "fact"
    return "unknown"


def build_retrieval_plan(query: str, top_k: int, context_limit: int | None = None) -> RetrievalPlan:
    intent = classify_query(query)
    if intent in {"inventory", "comparison", "summary"}:
        return RetrievalPlan(query_type=intent, candidate_limit=max(128, top_k),
                             evidence_limit=48, context_limit=context_limit or 12)
    return RetrievalPlan(query_type=intent, candidate_limit=top_k,
                         evidence_limit=top_k, context_limit=top_k)


COMPARISON_STOP_WORDS = {
    "a", "as", "de", "do", "da", "dos", "das", "e", "em", "entre", "o", "os",
    "um", "uma", "qual", "quais", "que", "como", "com", "para", "por", "sobre",
    "diferenca", "diferencas", "comparar", "compare", "comparacao", "versus",
}


def focus_comparison_evidences(query: str, evidences: list[NormalizedEvidence]) -> list[NormalizedEvidence]:
    """Remove assunto incidental quando um trecho cobre quase toda a comparação.

    A busca vetorial pode atribuir scores parecidos a registros que contêm apenas
    uma sigla da pergunta. Sem uma correspondência textual forte, preservamos
    todos os candidatos para não perder comparações entre documentos separados.
    """
    terms = {term for term in re.findall(r"\b\w+\b", canonical(query))
             if (len(term) > 2 or term == "it") and term not in COMPARISON_STOP_WORDS}
    if len(terms) < 4 or not evidences:
        return evidences
    coverage = [len(terms & set(re.findall(r"\b\w+\b", canonical(e.content)))) for e in evidences]
    strongest = max(coverage)
    if strongest < 4 or strongest < math.ceil(len(terms) * 0.7):
        return evidences
    minimum = max(2, math.ceil(strongest * 0.5))
    return [e for e, score in zip(evidences, coverage) if score >= minimum]


# Extensão por vocabulário/metadata, sem ramificações do pipeline por domínio.
ENTITY_LABELS = {
    "indicador": "indicator", "indicator": "indicator",
    "politica": "policy", "policy": "policy",
    "procedimento": "procedure", "procedure": "procedure",
    "metrica": "metric", "metric": "metric",
    "titulo": "unknown", "title": "unknown", "nome": "unknown",
}
VERSION = re.compile(r"(?i)(?<![a-z])rev(?:is[aã]o)?[\s_.:-]*(\d+)")


def _fields(content: str) -> dict[str, list[str]]:
    fields: dict[str, list[str]] = defaultdict(list)
    row_type = ""
    for line in content.splitlines():
        # ': ' permite chaves com horário, como '2026-01-01 00:00:00: 0.85'.
        pair = re.split(r":\s+", line.strip(), maxsplit=1)
        if len(pair) != 2:
            continue
        key, value = canonical(pair[0]), " ".join(pair[1].split())
        if key == "tipo":
            row_type = canonical(value)
        fields[f"{row_type}/{key}" if row_type else key].append(value)
    return dict(fields)


def _entity(content: str) -> tuple[str, str] | None:
    entities = set()
    for line in content.splitlines():
        pair = re.split(r":\s+", line.strip(), maxsplit=1)
        if len(pair) == 2 and canonical(pair[0]) in ENTITY_LABELS:
            entities.add((ENTITY_LABELS[canonical(pair[0])], canonical(pair[1])))
    return next(iter(entities)) if len(entities) == 1 else None


def normalize_candidates(chunks: list[dict[str, Any]]) -> list[NormalizedEvidence]:
    evidences = []
    for chunk in chunks:
        data = {**(chunk.get("metadata") or {}), **chunk}
        text = str(data.get("content") or "").strip()
        if not text:
            continue
        # Só o prefixo do serializador tabular é removido; revisões no corpo são dados.
        header = re.match(r"\AArquivo:\s*([^\n]+)\n(?:Aba:\s*([^\n]+)\n)?Registros:\s*\n", text)
        if header:
            data["file_name"] = data.get("file_name") or header[1]
            data["sheet_name"] = data.get("sheet_name") or header[2]
            text = text[header.end():].strip()
        if not text:
            continue
        # Compatibilidade com chunks legados contendo mais de um registro lógico.
        records = re.split(r"\n\s*---\s*\n", text) if header else [text]
        for record in records:
            record = record.strip()
            if not record:
                continue
            fields = _fields(record)
            identity = _entity(record)
            kind = data.get("entity_type") or (identity[0] if identity else "unknown")
            key = data.get("entity_key") or (f"{kind}:{identity[1]}" if identity else None)
            if not key:
                # Sem identidade explícita, só igualdade textual permite agrupar.
                key = "text:" + hashlib.sha256(" ".join(record.split()).encode()).hexdigest()
            metadata = data.get("_curation_metadata") or {}
            name = data.get("file_name") or "Documento"
            sheet = data.get("sheet_name")
            version_match = VERSION.search(f"{sheet or ''} {name}")
            evidences.append(NormalizedEvidence(
                source_document_id=data.get("source_document_id") or data.get("document_id") or data.get("file_id"),
                chunk_id=data.get("id"), file_name=name,
                section=data.get("section"), page_number=data.get("page_number"),
                slide_number=data.get("slide_number"), sheet_name=sheet,
                method=data.get("method") or "native", confidence=data.get("confidence"),
                web_view_link=data.get("web_view_link"), similarity=data.get("similarity") or 0.0,
                version=str(data["version"]) if data.get("version") is not None else
                        (f"rev{version_match[1]}" if version_match else None),
                entity_type=kind, entity_key=str(key), content=record, attributes=fields,
                is_curated=bool(metadata), curation_item_id=metadata.get("curation_item_id"),
                curation_reviewer_name=metadata.get("curation_reviewer_name"),
                curation_reviewer_sector=metadata.get("curation_reviewer_sector"),
            ))
    return evidences


def group_evidences(evidences: list[NormalizedEvidence]) -> tuple[list[NormalizedEvidence], list[EvidenceConflict]]:
    unique = {}
    for evidence in sorted(evidences, key=lambda item: item.similarity, reverse=True):
        # Corpo case-sensitive: diferenças em valores não são apagadas.
        signature = (evidence.entity_key, " ".join(evidence.content.split()),
                     evidence.section, VERSION.sub("", evidence.sheet_name or ""),
                     evidence.is_curated, evidence.curation_item_id)
        if signature in unique:
            unique[signature].alternative_sources.append(evidence.citation())
        else:
            unique[signature] = evidence.model_copy(deep=True)
    groups = list(unique.values())
    entities = defaultdict(list)
    for evidence in groups:
        entities[evidence.entity_key].append(evidence)
    conflicts = []
    for key, variants in entities.items():
        differing = set()
        for i, left in enumerate(variants):
            for right in variants[i + 1:]:
                # Períodos/setores explicitamente distintos podem diferir legitimamente.
                scope = {"ano", "periodo", "setor", "sigla"}
                if any(set(left.attributes[f]) != set(right.attributes[f])
                       for f in scope & left.attributes.keys() & right.attributes.keys()):
                    continue
                if left.section != right.section:
                    continue
                for field in left.attributes.keys() & right.attributes.keys():
                    if set(left.attributes[field]) != set(right.attributes[field]):
                        differing.add(field)
        if differing:
            conflicts.append(EvidenceConflict(entity_key=key, fields=sorted(differing), variants=variants))
    return groups, conflicts


def render_evidence(evidence: NormalizedEvidence, index: int, excerpt_chars: int) -> str:
    content = evidence.content
    if len(content) > excerpt_chars:
        content = content[:excerpt_chars].rstrip() + " [...]"
    return (f"--- FONTE [{index}] ---\n"
            f"Documento: {evidence.file_name} | Localização: {evidence.location_label}\n"
            f"Trecho:\n{content}\n")


def select_context(groups: list[NormalizedEvidence], conflicts: list[EvidenceConflict], plan: RetrievalPlan,
                   diagnostics: RetrievalDiagnostics) -> tuple[list[NormalizedEvidence], str]:
    """Mantém variantes conflitantes juntas ou omite o conjunto; nunca escolhe a revisão 'certa'."""
    conflict_keys = {c.entity_key for c in conflicts}
    bundles = []
    bundled = set()
    for group in groups:
        if group.entity_key in conflict_keys:
            if group.entity_key in bundled:
                continue
            bundled.add(group.entity_key)
            bundles.append([g for g in groups if g.entity_key == group.entity_key])
        else:
            bundles.append([group])
    eligible = []
    count = 0
    for bundle in bundles:
        if count + len(bundle) <= plan.evidence_limit:
            eligible.append(bundle)
            count += len(bundle)
    diagnostics.omitted_by_evidence_limit = len(groups) - count
    selected, parts = [], []
    for bundle in eligible:
        blocks = [render_evidence(g, len(selected) + i + 1,
                  len(g.content) if g.entity_key in conflict_keys else plan.excerpt_char_limit)
                  for i, g in enumerate(bundle)]
        if len(selected) + len(bundle) > plan.context_limit:
            continue
        if len("\n".join(parts + blocks)) > plan.context_char_limit:
            continue
        for i, evidence in enumerate(bundle):
            evidence.evidence_id = str(len(selected) + i + 1)
            evidence.context_content = (evidence.content if evidence.entity_key in conflict_keys
                                        else evidence.content[:plan.excerpt_char_limit].rstrip())
        selected.extend(bundle)
        parts.extend(blocks)
    context = "\n".join(parts)
    diagnostics.evidences_used = len(selected)
    diagnostics.omitted_by_context_limit = count - len(selected)
    diagnostics.context_chars = len(context)
    diagnostics.truncated_evidences = sum(len(g.content) > plan.excerpt_char_limit
                                         and g.entity_key not in conflict_keys for g in selected)
    return selected, context
