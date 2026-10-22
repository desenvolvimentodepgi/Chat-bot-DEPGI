/**
 * Cliente HTTP desacoplado para comunicação com o backend FastAPI do Bot Institucional EMSERH.
 * Utiliza as rotas oficiais e tipagens exatas do sistema.
 */

export interface UserProfile {
  id: string;
  email: string;
  role: 'user' | 'admin';
  status: 'active' | 'pending' | 'deactivated';
  nome?: string;
  setor?: string;
  cargo?: string;
  created_at?: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: UserProfile;
}

export interface SourceCitation {
  file_name: string;
  similarity?: number;
  page_number?: number;
  slide_number?: number;
  sheet_name?: string;
  snippet?: string;
  url?: string;
  link?: string;
  web_view_link?: string;
  is_curated?: boolean;
  curation_item_id?: string | null;
  curation_reviewer_name?: string | null;
  curation_reviewer_sector?: string | null;
  evidence_id?: string | null;
  support_status?: 'verified' | null;
  supporting_quotes?: string[];
  source_document_id?: string | null;
  chunk_id?: string | null;
}

export interface ChatQueryResponse {
  query: string;
  answer: string;
  grounding_status: 'answered' | 'unanswered' | 'processing_error' | string;
  sources: SourceCitation[];
  consulted_sources?: SourceCitation[];
  attribution?: {
    status: 'not_attempted' | 'verified' | 'rejected' | 'abstained';
    reason?: string | null;
  };
  similarity_scores: number[];
  model_name: string;
  latency_ms?: number;
  escalation_status?: string;
  curation_item_id?: string | null;
  curation_reviewer_name?: string | null;
  curation_reviewer_sector?: string | null;
}

export interface ChatFlagResponse {
  id?: string;
  status: string;
  escalation_reason: string;
  message: string;
}

export type CurationStatus = 'pending' | 'approved' | 'rejected' | 'published';

export interface CurationItem {
  id: string;
  user_question: string;
  generated_answer?: string | null;
  status: CurationStatus;
  escalation_reason: string;
  retrieved_sources: SourceCitation[];
  validated_answer?: string | null;
  reviewer_id?: string | null;
  reviewer_notes?: string | null;
  created_at: string;
  reviewed_at?: string | null;
  published_at?: string | null;
}

export interface CurationListResponse {
  total: number;
  items: CurationItem[];
  limit: number;
  offset: number;
}

class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

const getHeaders = (token?: string | null): HeadersInit => {
  const headers: HeadersInit = {
    'Content-Type': 'application/json',
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
};

const handleResponse = async <T>(res: Response): Promise<T> => {
  if (!res.ok) {
    let errorDetail = 'Falha na requisição';
    try {
      const errJson = await res.json();
      errorDetail = errJson.detail || errJson.message || JSON.stringify(errJson);
    } catch {
      errorDetail = res.statusText || `Erro HTTP ${res.status}`;
    }
    throw new ApiError(errorDetail, res.status);
  }
  return res.json();
};

export const api = {
  // 1. Autenticação
  login: async (email: string, password: string): Promise<LoginResponse> => {
    const res = await fetch('/api/v1/auth/login', {
      method: 'POST',
      headers: getHeaders(),
      body: JSON.stringify({ email, password }),
    });
    return handleResponse<LoginResponse>(res);
  },

  getMe: async (token: string): Promise<UserProfile> => {
    const res = await fetch('/api/v1/auth/me', {
      method: 'GET',
      headers: getHeaders(token),
    });
    return handleResponse<UserProfile>(res);
  },

  // 2. Chat RAG
  queryChat: async (
    query: string,
    token: string,
    sessionId?: string,
    timeoutMs: number = 120000
  ): Promise<ChatQueryResponse> => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);

    try {
      const res = await fetch('/api/v1/chat/query', {
        method: 'POST',
        headers: getHeaders(token),
        body: JSON.stringify({ query, session_id: sessionId }),
        signal: controller.signal,
      });
      return await handleResponse<ChatQueryResponse>(res);
    } catch (err: any) {
      if (err.name === 'AbortError') {
        throw new ApiError(
          'Tempo limite de resposta excedido (120s). O serviço demorou muito para responder.',
          408
        );
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
  },

  flagResponse: async (
    userQuestion: string,
    token: string,
    generatedAnswer?: string,
    sessionId?: string
  ): Promise<ChatFlagResponse> => {
    const res = await fetch('/api/v1/chat/flag', {
      method: 'POST',
      headers: getHeaders(token),
      body: JSON.stringify({
        user_question: userQuestion,
        generated_answer: generatedAnswer,
        session_id: sessionId,
      }),
    });
    return handleResponse<ChatFlagResponse>(res);
  },

  // 3. Esteira de Curadoria (Restrito a Administradores)
  listCuration: async (
    token: string,
    statusFilter?: CurationStatus | null,
    limit = 50,
    offset = 0
  ): Promise<CurationListResponse> => {
    const params = new URLSearchParams();
    if (statusFilter) {
      params.append('status', statusFilter);
    }
    params.append('limit', String(limit));
    params.append('offset', String(offset));

    const res = await fetch(`/api/v1/curation?${params.toString()}`, {
      method: 'GET',
      headers: getHeaders(token),
    });
    return handleResponse<CurationListResponse>(res);
  },

  getCurationItem: async (itemId: string, token: string): Promise<CurationItem> => {
    const res = await fetch(`/api/v1/curation/${itemId}`, {
      method: 'GET',
      headers: getHeaders(token),
    });
    return handleResponse<CurationItem>(res);
  },

  editCurationAnswer: async (
    itemId: string,
    validatedAnswer: string,
    token: string,
    reviewerNotes?: string
  ): Promise<CurationItem> => {
    const res = await fetch(`/api/v1/curation/${itemId}/answer`, {
      method: 'PATCH',
      headers: getHeaders(token),
      body: JSON.stringify({
        validated_answer: validatedAnswer,
        reviewer_notes: reviewerNotes,
      }),
    });
    return handleResponse<CurationItem>(res);
  },

  approveCuration: async (
    itemId: string,
    token: string,
    validatedAnswer?: string,
    reviewerNotes?: string
  ): Promise<CurationItem> => {
    const res = await fetch(`/api/v1/curation/${itemId}/approve`, {
      method: 'POST',
      headers: getHeaders(token),
      body: JSON.stringify({
        validated_answer: validatedAnswer,
        reviewer_notes: reviewerNotes,
      }),
    });
    return handleResponse<CurationItem>(res);
  },

  rejectCuration: async (
    itemId: string,
    token: string,
    reason?: string,
    reviewerNotes?: string
  ): Promise<CurationItem> => {
    const res = await fetch(`/api/v1/curation/${itemId}/reject`, {
      method: 'POST',
      headers: getHeaders(token),
      body: JSON.stringify({
        reason,
        reviewer_notes: reviewerNotes,
      }),
    });
    return handleResponse<CurationItem>(res);
  },

  publishCuration: async (itemId: string, token: string): Promise<CurationItem> => {
    const res = await fetch(`/api/v1/curation/${itemId}/publish`, {
      method: 'POST',
      headers: getHeaders(token),
    });
    return handleResponse<CurationItem>(res);
  },
};
