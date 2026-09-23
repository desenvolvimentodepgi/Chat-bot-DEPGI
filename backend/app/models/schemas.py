"""Schemas de validação e serialização de dados (Pydantic v2)."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from app.models.retrieval import EvidenceConflict, QueryType, RetrievalDiagnostics
from app.models.attribution import AttributionDiagnostics


def validate_emserh_domain(v: str) -> str:
    """Valida se o endereço de e-mail pertence estritamente ao domínio @emserh.ma.gov.br."""
    normalized = v.strip().lower()
    if not normalized.endswith("@emserh.ma.gov.br"):
        raise ValueError("Somente e-mails corporativos com domínio @emserh.ma.gov.br são autorizados.")
    return normalized


# ------------------------------------------------------------------------------
# Schemas de Autenticação e Cadastro
# ------------------------------------------------------------------------------

class SignupRequest(BaseModel):
    """Payload para solicitação de novo cadastro institucional."""

    email: EmailStr
    password: str = Field(..., min_length=8, description="Senha com no mínimo 8 caracteres")
    nome: str = Field(..., min_length=2, max_length=255)
    setor: str = Field(..., min_length=2, max_length=150)
    cargo: str = Field(..., min_length=2, max_length=150)

    @field_validator("email")
    @classmethod
    def check_emserh_domain(cls, v: str) -> str:
        return validate_emserh_domain(v)


class SignupResponse(BaseModel):
    """Resposta após recebimento do cadastro."""

    id: str
    email: str
    status: str = "pending"
    message: str = "Cadastro recebido com sucesso. Verifique seu e-mail institucional para confirmar a conta em até 24 horas."


class LoginRequest(BaseModel):
    """Payload de autenticação."""

    email: EmailStr
    password: str

    @field_validator("email")
    @classmethod
    def check_emserh_domain(cls, v: str) -> str:
        return validate_emserh_domain(v)


class TokenResponse(BaseModel):
    """Resposta com JWT de acesso emitido."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int = 3600
    user: "UserProfile"


class RecoverPasswordRequest(BaseModel):
    """Payload para solicitação de redefinição de senha."""

    email: EmailStr

    @field_validator("email")
    @classmethod
    def check_emserh_domain(cls, v: str) -> str:
        return validate_emserh_domain(v)


class MessageResponse(BaseModel):
    """Resposta genérica com mensagem informativa."""

    message: str


# ------------------------------------------------------------------------------
# Schemas de Perfis de Usuário
# ------------------------------------------------------------------------------

class UserProfile(BaseModel):
    """Representação completa do perfil corporativo do colaborador."""

    id: str
    email: str
    nome: str
    setor: str
    cargo: str
    role: Literal["user", "admin"]
    status: Literal["active", "pending", "deactivated"]
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class UpdateProfileRequest(BaseModel):
    """Campos permitidos para atualização pessoal pelo próprio usuário."""

    nome: Optional[str] = Field(None, min_length=2, max_length=255)
    setor: Optional[str] = Field(None, min_length=2, max_length=150)
    cargo: Optional[str] = Field(None, min_length=2, max_length=150)


# ------------------------------------------------------------------------------
# Schemas Administrativos e Auditoria
# ------------------------------------------------------------------------------

class AdminInviteRequest(BaseModel):
    """Payload para convite de novo administrador."""

    email: EmailStr

    @field_validator("email")
    @classmethod
    def check_emserh_domain(cls, v: str) -> str:
        return validate_emserh_domain(v)


class AdminInviteResponse(BaseModel):
    """Resposta com dados do convite administrativo emitido."""

    id: str
    email: str
    expires_at: str
    message: str = "Convite emitido com sucesso e válido por 24 horas."


class ChangeRoleRequest(BaseModel):
    """Payload para alteração de papel."""

    role: Literal["user", "admin"]


class ChangeStatusRequest(BaseModel):
    """Payload para alteração de status da conta."""

    status: Literal["active", "deactivated"]


class UserListResponse(BaseModel):
    """Resposta paginada de listagem de colaboradores."""

    total: int
    items: List[UserProfile]


class AuditLogEntry(BaseModel):
    """Registro de trilha de auditoria administrativa."""

    id: str
    admin_id: str
    action: str
    target_user_id: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)
    ip_address: Optional[str] = None
    created_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------------------
# Schemas de Curadoria Institucional (Fila de Perguntas Sem Evidência)
# ------------------------------------------------------------------------------

CurationStatus = Literal["pending", "approved", "rejected", "published"]
EscalationReason = Literal["no_evidence", "low_confidence", "processing_error", "conflicting_sources", "manual_review", "user_reported_incorrect"]


class CurationItemCreate(BaseModel):
    """Payload para registro automático ou manual de pendência de curadoria."""

    user_question: str = Field(..., min_length=2, max_length=2000)
    generated_answer: Optional[str] = None
    escalation_reason: EscalationReason = "no_evidence"
    retrieved_sources: List[Dict[str, Any]] = Field(default_factory=list)
    status: CurationStatus = "pending"


class CurationItemResponse(BaseModel):
    """Representação completa e auditável de uma pendência na fila de curadoria."""

    id: str
    user_question: str
    generated_answer: Optional[str] = None
    status: CurationStatus
    escalation_reason: EscalationReason
    retrieved_sources: List[Dict[str, Any]] = Field(default_factory=list)
    validated_answer: Optional[str] = None
    reviewer_id: Optional[str] = None
    reviewed_at: Optional[str] = None
    created_at: str
    published_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class CurationListResponse(BaseModel):
    """Resposta paginada da listagem de itens da fila de curadoria."""

    total: int
    items: List[CurationItemResponse]
    limit: int = 50
    offset: int = 0


class CurationEditAnswerRequest(BaseModel):
    """Payload para redação ou atualização da resposta validada pelo curador."""

    validated_answer: str = Field(..., min_length=2, description="Texto da resposta validada institucionalmente")
    reviewer_notes: Optional[str] = Field(None, description="Anotações internas do curador")


class CurationApproveRequest(BaseModel):
    """Payload para aprovação de resposta com opção de incluir resposta validada."""

    validated_answer: Optional[str] = Field(None, description="Resposta validada opcional se já redigida")
    reviewer_notes: Optional[str] = Field(None, description="Anotações internas do curador")


class CurationRejectRequest(BaseModel):
    """Payload para rejeição motivada de uma dúvida na curadoria."""

    reason: Optional[str] = Field(None, description="Justificativa institucional para a rejeição da pergunta")
    reviewer_notes: Optional[str] = Field(None, description="Anotações internas do curador")


class ChatQueryRequest(BaseModel):
    """Requisição de pergunta para o assistente RAG."""

    query: str = Field(..., min_length=2, description="Pergunta do colaborador")
    session_id: Optional[str] = Field(None, description="Identificador da sessão de chat")


class ChatQueryResponse(BaseModel):
    """Resposta do assistente RAG com metadados de fundamentação e auditoria."""

    query: str
    answer: str
    grounding_status: str
    sources: List[Dict[str, Any]] = Field(default_factory=list)
    similarity_scores: List[float] = Field(default_factory=list)
    model_name: str
    latency_ms: Optional[float] = None
    escalation_status: Optional[str] = None
    curation_item_id: Optional[str] = None
    curation_reviewer_name: Optional[str] = None
    curation_reviewer_sector: Optional[str] = None
    query_type: QueryType = "unknown"
    retrieval: RetrievalDiagnostics = Field(default_factory=RetrievalDiagnostics)
    conflicts: List[EvidenceConflict] = Field(default_factory=list)
    consulted_sources: List[Dict[str, Any]] = Field(default_factory=list)
    attribution: AttributionDiagnostics = Field(default_factory=AttributionDiagnostics)


class ChatFlagRequest(BaseModel):
    """Requisição de sinalização voluntária de resposta incorreta por colaborador."""

    user_question: str = Field(..., min_length=2, max_length=2000, description="Pergunta realizada pelo colaborador")
    generated_answer: Optional[str] = Field(None, description="Resposta gerada que foi considerada incorreta")
    session_id: Optional[str] = Field(None, description="Identificador da sessão de chat")


class ChatFlagResponse(BaseModel):
    """Confirmação do registro de sinalização de curadoria."""

    id: Optional[str] = None
    status: str = "pending"
    escalation_reason: str = "user_reported_incorrect"
    message: str = "Resposta sinalizada para revisão pela equipe de curadoria institucional."

