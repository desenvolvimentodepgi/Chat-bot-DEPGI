-- ==============================================================================
-- Migration: 007_harden_is_admin_security.sql (PROPOSTA - NÃO APLICADA)
-- Descrição: Endurecimento de segurança da função pública public.is_admin().
--            Fixação explícita de search_path seguro para mitigar vulnerabilidade
--            de resolução arbitrária de objetos em funções SECURITY DEFINER.
-- Contexto:  Originalmente criada em 001_create_profiles.sql sem search_path.
-- Assinatura real: public.is_admin() RETURNS boolean
-- ==============================================================================

BEGIN;

-- 1. Fixação de search_path na assinatura exata public.is_admin()
-- Garante que pg_catalog e public precedam qualquer outro schema durante a execução
ALTER FUNCTION public.is_admin() SET search_path = pg_catalog, public, pg_temp;

-- 2. Re-declaração atômica da função com search_path seguro
CREATE OR REPLACE FUNCTION public.is_admin()
RETURNS boolean 
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    RETURN EXISTS (
        SELECT 1 FROM public.profiles
        WHERE id = auth.uid()
          AND role = 'admin'
          AND status = 'active'
    );
END;
$$;

-- 3. Restrição de grants para execução controlada
-- Revoga privilégio de público geral e concede estritamente para roles autenticadas e de serviço
REVOKE ALL ON FUNCTION public.is_admin() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.is_admin() TO authenticated, service_role;

COMMIT;
