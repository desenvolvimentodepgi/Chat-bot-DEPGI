"""Contratos compartilhados de recuperação e proveniência, sem dependência de serviços."""

from typing import Literal, Optional

from pydantic import BaseModel, Field

QueryType = Literal["fact", "inventory", "comparison", "summary", "unknown"]


class SourceCitation(BaseModel):
    file_name: str
    page_number: Optional[int] = None
    slide_number: Optional[int] = None
    sheet_name: Optional[str] = None
    method: str = "native"
    confidence: Optional[float] = None
    web_view_link: Optional[str] = None
    similarity: float = 0.0
    is_curated: bool = False
    curation_item_id: Optional[str] = None
    curation_reviewer_name: Optional[str] = None
    curation_reviewer_sector: Optional[str] = None
    source_document_id: Optional[str] = None
    chunk_id: Optional[str] = None
    section: Optional[str] = None
    version: Optional[str] = None
    evidence_id: Optional[str] = None
    support_status: Optional[Literal["verified"]] = None
    supporting_quotes: list[str] = Field(default_factory=list)
    alternative_sources: list["SourceCitation"] = Field(default_factory=list)

    @property
    def location_label(self) -> str:
        if self.page_number is not None:
            return f"Página {self.page_number}"
        if self.slide_number is not None:
            return f"Slide {self.slide_number}"
        if self.sheet_name is not None:
            return f"Aba '{self.sheet_name}'"
        return self.section or "Geral"


class NormalizedEvidence(SourceCitation):
    entity_type: str = "unknown"
    entity_key: str
    content: str
    # Chaves incluem TIPO (META/REAL etc.), sem confundir valores de linhas distintas.
    attributes: dict[str, list[str]] = Field(default_factory=dict)
    context_content: Optional[str] = Field(default=None, exclude=True)

    def citation(self) -> SourceCitation:
        return SourceCitation.model_validate(self.model_dump())


class RetrievalPlan(BaseModel):
    query_type: QueryType = "unknown"
    candidate_limit: int = Field(default=3, ge=1)
    evidence_limit: int = Field(default=3, ge=1)
    context_limit: int = Field(default=3, ge=1)
    context_char_limit: int = Field(default=9000, ge=1)
    excerpt_char_limit: int = Field(default=2500, ge=1)


class RetrievalDiagnostics(BaseModel):
    candidates_found: int = 0
    normalized_evidences: int = 0
    evidence_groups: int = 0  # Antes do evidence_limit.
    evidences_used: int = 0
    omitted_as_duplicate: int = 0  # Registros, não necessariamente chunks.
    omitted_by_evidence_limit: int = 0
    omitted_by_context_limit: int = 0
    context_chars: int = 0
    truncated_evidences: int = 0


class EvidenceConflict(BaseModel):
    entity_key: str
    fields: list[str] = Field(default_factory=list)
    # Preserva texto e fontes mesmo quando o par não cabe no contexto.
    variants: list[NormalizedEvidence] = Field(default_factory=list)
    kind: str = "possible_conflict"
