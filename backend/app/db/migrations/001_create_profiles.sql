-- ==============================================================================
-- Migration: 001_create_profiles.sql
-- Descrição: Criação da tabela de perfis de usuário, trigger para sincronização
--            automática a partir do auth.users do Supabase e políticas RLS.
-- ==============================================================================

-- 1. Criação da tabela public.profiles
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email VARCHAR(255) NOT NULL UNIQUE,
    nome VARCHAR(255) NOT NULL,
    setor VARCHAR(150) NOT NULL,
    cargo VARCHAR(150) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    status VARCHAR(20) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'pending', 'deactivated')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT emserh_email_domain CHECK (email LIKE '%@emserh.ma.gov.br')
);

-- 2. Habilitação de Row Level Security (RLS)
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

-- 3. Função de verificação se o usuário requisitante é administrador ativo
CREATE OR REPLACE FUNCTION public.is_admin()
RETURNS boolean AS $$
BEGIN
    RETURN EXISTS (
        SELECT 1 FROM public.profiles
        WHERE id = auth.uid()
          AND role = 'admin'
          AND status = 'active'
    );
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;

-- 4. Políticas de Row Level Security
-- Usuário pode consultar o próprio perfil OU administradores consultam todos
CREATE POLICY "profiles_select_own_or_admin" ON public.profiles
    FOR SELECT USING (
        auth.uid() = id OR public.is_admin()
    );

-- Usuário comum pode atualizar apenas seus dados cadastrais (nome, setor, cargo).
-- Bloqueio estrito de auto-promoção: role e status não podem ser alterados pelo usuário comum.
CREATE POLICY "profiles_update_own_fields" ON public.profiles
    FOR UPDATE USING (
        auth.uid() = id
    ) WITH CHECK (
        auth.uid() = id
        AND role = (SELECT role FROM public.profiles WHERE id = auth.uid())
        AND status = (SELECT status FROM public.profiles WHERE id = auth.uid())
    );

-- Administradores ativos têm permissão de atualização total de perfis
CREATE POLICY "profiles_admin_full_update" ON public.profiles
    FOR UPDATE USING (
        public.is_admin()
    );

-- 5. Trigger para criar perfil automaticamente na criação do usuário no Supabase Auth
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER AS $$
DECLARE
    v_role VARCHAR(20) := 'user';
    v_initial_admin VARCHAR(255) := 'alicio.souza@emserh.ma.gov.br';
BEGIN
    -- Se o e-mail for o administrador inicial designado, atribui papel de admin automaticamente
    IF LOWER(NEW.email) = LOWER(v_initial_admin) THEN
        v_role := 'admin';
    END IF;

    INSERT INTO public.profiles (id, email, nome, setor, cargo, role, status)
    VALUES (
        NEW.id,
        NEW.email,
        COALESCE(NEW.raw_user_meta_data->>'nome', split_part(NEW.email, '@', 1)),
        COALESCE(NEW.raw_user_meta_data->>'setor', 'Não Informado'),
        COALESCE(NEW.raw_user_meta_data->>'cargo', 'Não Informado'),
        v_role,
        'active'
    )
    ON CONFLICT (id) DO NOTHING;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;

-- Remove o trigger se já existir para recriar de forma limpa
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;

CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();
