-- Migration: 005_fix_match_documents_security.sql
-- Descrição: Correção da vulnerabilidade P0 (Bypass de RLS) na função match_documents
-- Alteração de SECURITY DEFINER para SECURITY INVOKER e revogação de acessos públicos.

BEGIN;

-- 1. Revogar acesso de todos os roles padrão para garantir o "default deny"
REVOKE EXECUTE ON FUNCTION public.match_documents(vector(384), float, int) FROM PUBLIC, anon, authenticated;

-- 2. Conceder acesso somente à role de serviço do backend (que necessita do acesso para RAG)
GRANT EXECUTE ON FUNCTION public.match_documents(vector(384), float, int) TO service_role;

-- 3. Alterar a função para SECURITY INVOKER (menor privilégio) e fixar search_path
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
SECURITY INVOKER
SET search_path = pg_catalog, public, pg_temp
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

COMMIT;
