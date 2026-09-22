# Data Model: Etapa 1 — Banco de Dados e Autenticação

**Feature**: `001-bot-institucional-emserh`  
**Date**: 2026-09-15  
**Database**: Supabase (PostgreSQL 15+)

---

## 1. Diagrama de Entidades e Relacionamentos

```mermaid
erDiagram
    AUTH_USERS ||--|| PROFILES : "possui (id = id)"
    PROFILES ||--o{ ADMIN_INVITES : "convidado por (invited_by)"
    PROFILES ||--o{ ADMIN_AUDIT_LOGS : "executou acao (admin_id)"
    PROFILES ||--o{ ADMIN_AUDIT_LOGS : "alvo da acao (target_user_id)"

    AUTH_USERS {
        uuid id PK
        string email
        string encrypted_password
        timestamp confirmed_at
    }

    PROFILES {
        uuid id PK,FK "auth.users.id"
        string email UK "@emserh.ma.gov.br"
        string nome
        string setor
        string cargo
        string role "user | admin"
        string status "active | pending | deactivated"
        timestamptz created_at
        timestamptz updated_at
    }

    ADMIN_INVITES {
        uuid id PK
        string email UK "@emserh.ma.gov.br"
        uuid invited_by FK
        string token_hash UK
        string status "pending | accepted | expired | revoked"
        timestamptz expires_at "default: now() + 24h"
        timestamptz created_at
        timestamptz accepted_at
    }

    ADMIN_AUDIT_LOGS {
        uuid id PK
        uuid admin_id FK
        string action "invite_admin | deactivate_admin | change_role | change_status"
        uuid target_user_id FK
        jsonb details
        string ip_address
        timestamptz created_at
    }
```

---

## 2. Dicionário de Dados

### 2.1 Tabela `public.profiles`
Armazena as informações corporativas e o perfil de acesso de cada servidor autenticado na EMSERH.

| Coluna | Tipo | Nulo | Padrão | Restrições / Validações |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `UUID` | NÃO | - | Chave primária. FK `auth.users(id)` ON DELETE CASCADE |
| `email` | `VARCHAR(255)` | NÃO | - | Único. `CHECK (email LIKE '%@emserh.ma.gov.br')` |
| `nome` | `VARCHAR(255)` | NÃO | - | Nome completo do servidor |
| `setor` | `VARCHAR(150)` | NÃO | - | Unidade/departamento na EMSERH |
| `cargo` | `VARCHAR(150)` | NÃO | - | Função/cargo do servidor |
| `role` | `VARCHAR(20)` | NÃO | `'user'` | `CHECK (role IN ('user', 'admin'))` |
| `status` | `VARCHAR(20)` | NÃO | `'active'` | `CHECK (status IN ('active', 'pending', 'deactivated'))` |
| `created_at` | `TIMESTAMPTZ` | NÃO | `now()` | Data/hora de registro |
| `updated_at` | `TIMESTAMPTZ` | NÃO | `now()` | Data/hora da última alteração |

### 2.2 Tabela `public.admin_invites`
Controla os convites emitidos para concessão de acesso administrativo com expiração estrita de 24 horas.

| Coluna | Tipo | Nulo | Padrão | Restrições / Validações |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `UUID` | NÃO | `gen_random_uuid()` | Chave primária |
| `email` | `VARCHAR(255)` | NÃO | - | `CHECK (email LIKE '%@emserh.ma.gov.br')` |
| `invited_by` | `UUID` | NÃO | - | FK `public.profiles(id)` |
| `token_hash` | `VARCHAR(255)` | NÃO | - | Hash criptográfico do token único |
| `status` | `VARCHAR(20)` | NÃO | `'pending'` | `CHECK (status IN ('pending', 'accepted', 'expired', 'revoked'))` |
| `expires_at` | `TIMESTAMPTZ` | NÃO | `now() + interval '24 hours'` | Validade máxima de 24h |
| `created_at` | `TIMESTAMPTZ` | NÃO | `now()` | Data de envio do convite |
| `accepted_at`| `TIMESTAMPTZ` | SIM | `NULL` | Data de aceite do convite |

### 2.3 Tabela `public.admin_audit_logs`
Trilha de auditoria imutável (append-only) para todas as ações administrativas realizadas.

| Coluna | Tipo | Nulo | Padrão | Descrição |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `UUID` | NÃO | `gen_random_uuid()` | Chave primária |
| `admin_id` | `UUID` | NÃO | - | FK `public.profiles(id)` (autor da ação) |
| `action` | `VARCHAR(50)` | NÃO | - | Tipo da ação (ex: `invite_admin`, `deactivate_admin`) |
| `target_user_id`| `UUID` | SIM | `NULL` | FK `public.profiles(id)` (usuário afetado) |
| `details` | `JSONB` | NÃO | `'{}'::jsonb` | Metadados antes/depois da alteração |
| `ip_address` | `VARCHAR(45)` | SIM | `NULL` | IP de origem da requisição |
| `created_at` | `TIMESTAMPTZ` | NÃO | `now()` | Data/hora do evento |

---

## 3. Migrations SQL Versionadas

### Migration `001_create_profiles.sql`
```sql
-- 1. Criação da tabela de perfis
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

-- 2. Habilitação de RLS
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

-- 3. Função auxiliar de verificação de admin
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

-- 4. Políticas RLS para profiles
CREATE POLICY "profiles_select_own_or_admin" ON public.profiles
    FOR SELECT USING (
        auth.uid() = id OR public.is_admin()
    );

CREATE POLICY "profiles_update_own_fields" ON public.profiles
    FOR UPDATE USING (
        auth.uid() = id
    ) WITH CHECK (
        auth.uid() = id
        -- Impede auto-promoção: se o usuário comum atualiza seu perfil, role e status devem permanecer inalterados
        AND role = (SELECT role FROM public.profiles WHERE id = auth.uid())
        AND status = (SELECT status FROM public.profiles WHERE id = auth.uid())
    );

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
    -- Se o e-mail cadastrado for o administrador inicial designado, atribui papel de admin automaticamente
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

CREATE OR REPLACE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();
```

---

### Migration `002_create_admin_invites_and_audit.sql`
```sql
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

CREATE POLICY "admin_invites_admin_only" ON public.admin_invites
    FOR ALL USING (public.is_admin());

-- 2. Tabela de logs de auditoria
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

-- Inserção de auditoria via admin ou funções do sistema
CREATE POLICY "audit_logs_insert_admin" ON public.admin_audit_logs
    FOR INSERT WITH CHECK (public.is_admin());
```

---

### Migration `003_admin_guard_rules.sql`
```sql
-- Regra de integridade: Impede a desativação do último administrador ativo da instituição
CREATE OR REPLACE FUNCTION public.check_last_admin_integrity()
RETURNS TRIGGER AS $$
DECLARE
    active_admins_count INT;
BEGIN
    IF OLD.role = 'admin' AND (NEW.status = 'deactivated' OR NEW.role <> 'admin') THEN
        SELECT COUNT(*) INTO active_admins_count
        FROM public.profiles
        WHERE role = 'admin' AND status = 'active' AND id <> OLD.id;

        IF active_admins_count < 1 THEN
            RAISE EXCEPTION 'Operação negada: não é permitido desativar ou rebaixar o único administrador ativo da EMSERH.';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE TRIGGER trg_prevent_last_admin_removal
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.check_last_admin_integrity();
```

---

## 4. Matriz de Permissões (RBAC)

| Recurso / Operação | Usuário Anônimo | Usuário Comum (`user`) | Administrador (`admin`) |
| :--- | :--- | :--- | :--- |
| Criar conta (`signup` c/ `@emserh.ma.gov.br`) | SIM | NÃO (já autenticado) | NÃO |
| Ler próprio perfil (`GET /auth/me`) | NÃO (401) | SIM (apenas o próprio) | SIM (o próprio) |
| Atualizar nome/setor/cargo próprio | NÃO (401) | SIM (bloqueado p/ role) | SIM |
| Listar outros usuários (`GET /admin/users`) | NÃO (401) | NÃO (403 Forbidden) | SIM |
| Convidar novo administrador | NÃO (401) | NÃO (403 Forbidden) | SIM (link expira 24h) |
| Alterar papel/status de usuário | NÃO (401) | NÃO (403 Forbidden) | SIM (exceto último admin) |
| Visualizar logs de auditoria | NÃO (401) | NÃO (403 Forbidden) | SIM |
