-- ==============================================================================
-- Migration: 008_allow_curation_document_chunks.sql
-- Descrição: Permite identificar chunks gerados a partir da curadoria institucional.
-- Aplicar primeiro em staging; produção permanece inalterada até validação.
-- ==============================================================================

ALTER TABLE public.document_chunks
    DROP CONSTRAINT IF EXISTS document_chunks_method_check;

ALTER TABLE public.document_chunks
    ADD CONSTRAINT document_chunks_method_check
    CHECK (method IN ('native', 'ocr', 'curation'));
