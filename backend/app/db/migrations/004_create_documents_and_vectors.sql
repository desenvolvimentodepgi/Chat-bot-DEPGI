-- ==============================================================================
-- Migration: 004_create_documents_and_vectors.sql
-- Descrição: Habilitação do pgvector, criação das tabelas de documentos e
--            chunks vetoriais (dimensão 384 - intfloat/multilingual-e5-small),
--            índice HNSW, função RPC match_documents e políticas de segurança RLS.
-- ==============================================================================

-- 1. Habilitação da extensão pgvector para suporte a tipos vetoriais
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Tabela de documentos institucionais sincronizados do Google Drive
CREATE TABLE IF NOT EXISTS public.documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    file_id VARCHAR(255) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL,
    mime_type VARCHAR(150) NOT NULL,
    folder_path TEXT NOT NULL DEFAULT '/',
    web_view_link TEXT,
    modified_time TIMESTAMPTZ,
    status VARCHAR(50) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'pending_review', 'deprecated', 'deleted')),
    total_chunks INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 3. Tabela de fragmentos documentais (chunks) com embeddings vetoriais de dimensão 384
CREATE TABLE IF NOT EXISTS public.document_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES public.documents(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    page_number INT,
    slide_number INT,
    sheet_name VARCHAR(255),
    method VARCHAR(50) NOT NULL DEFAULT 'native' CHECK (method IN ('native', 'ocr')),
    confidence FLOAT,
    embedding vector(384),
    embedding_model VARCHAR(100) NOT NULL DEFAULT 'intfloat/multilingual-e5-small',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 4. Índices para performance de consulta relacional e busca vetorial
CREATE INDEX IF NOT EXISTS idx_documents_file_id ON public.documents(file_id);
CREATE INDEX IF NOT EXISTS idx_documents_status ON public.documents(status);
CREATE INDEX IF NOT EXISTS idx_document_chunks_document_id ON public.document_chunks(document_id);

-- Índice vetorial HNSW usando similaridade de cosseno (vector_cosine_ops)
CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding 
    ON public.document_chunks 
    USING hnsw (embedding vector_cosine_ops);

-- 5. Função RPC para busca de similaridade vetorial (match_documents)
CREATE OR REPLACE FUNCTION public.match_documents(
    query_embedding vector(384),
    match_threshold float DEFAULT 0.5,
    match_count int DEFAULT 5
)
RETURNS TABLE (
    id UUID,
    document_id UUID,
    content TEXT,
    page_number INT,
    slide_number INT,
    sheet_name VARCHAR(255),
    method VARCHAR(50),
    confidence FLOAT,
    file_name VARCHAR(255),
    folder_path TEXT,
    web_view_link TEXT,
    similarity float
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    RETURN QUERY
    SELECT
        c.id,
        c.document_id,
        c.content,
        c.page_number,
        c.slide_number,
        c.sheet_name,
        c.method,
        c.confidence,
        d.name AS file_name,
        d.folder_path,
        d.web_view_link,
        (1 - (c.embedding <=> query_embedding))::float AS similarity
    FROM public.document_chunks c
    JOIN public.documents d ON c.document_id = d.id
    WHERE d.status = 'active'
      AND (1 - (c.embedding <=> query_embedding)) >= match_threshold
    ORDER BY c.embedding <=> query_embedding
    LIMIT match_count;
END;
$$;

-- 6. Habilitação de Row Level Security (RLS)
ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY;

-- 7. Políticas de Segurança (RLS)
-- Todos os usuários autenticados podem consultar documentos ativos ou administradores consultam tudo
CREATE POLICY "documents_select_authenticated" ON public.documents
    FOR SELECT TO authenticated
    USING (status = 'active' OR public.is_admin());

-- Todos os usuários autenticados podem consultar chunks pertencentes a documentos ativos
CREATE POLICY "chunks_select_authenticated" ON public.document_chunks
    FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.documents d
            WHERE d.id = document_chunks.document_id
              AND (d.status = 'active' OR public.is_admin())
        )
    );

-- Somente administradores (ou backend via service_role que possui bypass nativo) podem inserir/atualizar/excluir
CREATE POLICY "documents_admin_all" ON public.documents
    FOR ALL TO authenticated
    USING (public.is_admin())
    WITH CHECK (public.is_admin());

CREATE POLICY "chunks_admin_all" ON public.document_chunks
    FOR ALL TO authenticated
    USING (public.is_admin())
    WITH CHECK (public.is_admin());

-- Usuários anônimos (anon) NÃO possuem políticas de acesso, garantindo bloqueio total por padrão.
