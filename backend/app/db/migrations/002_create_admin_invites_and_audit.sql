-- ==============================================================================
-- Migration: 002_create_admin_invites_and_audit.sql
-- Descrição: Criação das tabelas de convites administrativos com TTL de 24h
--            e tabela append-only para auditoria de ações administrativas.
-- ==============================================================================

-- 1. Tabela de convites administrativos
CREATE TABLE IF NOT EXISTS public.admin_invites (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) NOT NULL,
    invited_by UUID NOT NULL REFERENCES public.profiles(id),
    token_hash VARCHAR(255) NOT NULL UNIQUE,
    status VARCHAR(20) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'expired', 'revoked')),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT (now() + interval '24 hours'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    accepted_at TIMESTAMPTZ,
    CONSTRAINT invite_email_domain CHECK (email LIKE '%@emserh.ma.gov.br')
);

ALTER TABLE public.admin_invites ENABLE ROW LEVEL SECURITY;

-- Apenas administradores ativos podem visualizar e emitir convites
CREATE POLICY "admin_invites_admin_only" ON public.admin_invites
    FOR ALL USING (public.is_admin());

-- 2. Tabela de logs de auditoria administrativa (append-only)
CREATE TABLE IF NOT EXISTS public.admin_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    admin_id UUID NOT NULL REFERENCES public.profiles(id),
    action VARCHAR(50) NOT NULL,
    target_user_id UUID REFERENCES public.profiles(id),
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip_address VARCHAR(45),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.admin_audit_logs ENABLE ROW LEVEL SECURITY;

-- Usuários comuns não possuem leitura; apenas administradores
CREATE POLICY "audit_logs_select_admin" ON public.admin_audit_logs
    FOR SELECT USING (public.is_admin());

-- Inserções permitidas para administradores ou serviço backend autenticado
CREATE POLICY "audit_logs_insert_admin" ON public.admin_audit_logs
    FOR INSERT WITH CHECK (public.is_admin());
