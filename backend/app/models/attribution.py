"""Contrato de geração e auditoria de suporte por afirmação."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class EvidenceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    evidence_id: str = Field(min_length=1, max_length=12)
    quote: str = Field(min_length=1, max_length=1500)


class AttributedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=2000)
    citations: list[EvidenceReference] = Field(min_length=1, max_length=4)


class AnswerDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claims: list[AttributedClaim] = Field(max_length=24)


class SupportCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    citation_id: str
    supported: StrictBool


class SupportVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    checks: list[SupportCheck]


class AttributionDiagnostics(BaseModel):
    status: Literal["not_attempted", "verified", "rejected", "abstained"] = "not_attempted"
    reason: str | None = None
    claims_checked: int = 0
    citations_checked: int = 0
    rejected_citations: int = 0
    # Somente afirmações aprovadas; rascunhos rejeitados não são respostas públicas.
    claims: list[AttributedClaim] = Field(default_factory=list)
