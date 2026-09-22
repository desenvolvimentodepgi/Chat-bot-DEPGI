-- ==============================================================================
-- Migration: 006_create_curation_queue.sql
-- Descrição: Criação da tabela de fila de curadoria institucional (curation_queue)
--            com suporte a auto-escalonamento do RAG, sinalização de respostas por
--            colaboradores, governança de dados, auditoria institucional imutável
--            e políticas de Row Level Security (RLS) granulares.
-- ==============================================================================

-- 1. Criação da tabela public.curation_queue
CREATE TABLE IF NOT EXISTS public.curation_queue (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id VARCHAR(100),
    user_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    user_question TEXT NOT NULL,
    user_comment TEXT,
    generated_answer TEXT,
    status VARCHAR(50) NOT NULL DEFAULT 'pending' 
        CHECK (status IN ('pending', 'approved', 'rejected', 'published')),
    escalation_reason VARCHAR(50) NOT NULL 
        CHECK (escalation_reason IN (
            'no_evidence',
            'low_confidence',
            'processing_error',
            'conflicting_sources',
            'manual_review',
            'user_reported_incorrect'
        )),
    retrieved_sources JSONB NOT NULL DEFAULT '[]'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    validated_answer TEXT,
    reviewer_id UUID REFERENCES public.profiles(id) ON DELETE RESTRICT,
    reviewer_notes TEXT,
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at TIMESTAMPTZ,
    
    -- 1.1 Validação de estrutura e tipos JSONB
    CONSTRAINT check_retrieved_sources_is_array 
        CHECK (jsonb_typeof(retrieved_sources) = 'array'),
    CONSTRAINT check_metadata_is_object 
        CHECK (jsonb_typeof(metadata) = 'object'),

    -- 1.2 Restrições de integridade institucional para status 'published'
    CONSTRAINT check_published_has_validated_answer 
        CHECK (status != 'published' OR (validated_answer IS NOT NULL AND length(trim(validated_answer)) > 0)),
    CONSTRAINT check_published_has_reviewer 
        CHECK (status != 'published' OR reviewer_id IS NOT NULL),
    CONSTRAINT check_published_has_reviewed_at 
        CHECK (status != 'published' OR reviewed_at IS NOT NULL),
    CONSTRAINT check_published_has_published_at 
        CHECK (status != 'published' OR published_at IS NOT NULL),
    CONSTRAINT check_published_temporal_consistency 
        CHECK (published_at IS NULL OR reviewed_at IS NULL OR published_at >= reviewed_at),

    -- 1.3 Restrições para status 'pending': não pode conter data de publicação
    CONSTRAINT check_pending_has_no_publication_data 
        CHECK (status != 'pending' OR published_at IS NULL),

    -- 1.4 Restrições para status 'rejected': exige auditoria de revisor e bloqueia publicação
    CONSTRAINT check_rejected_audit_integrity 
        CHECK (status != 'rejected' OR (reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND published_at IS NULL)),

    -- 1.5 Restrições para status 'approved' (compatibilidade temporária com backend):
    -- Exige revisor e não pode conter data de publicação
    CONSTRAINT check_approved_audit_integrity 
        CHECK (status != 'approved' OR (reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND published_at IS NULL))
);

-- 2. Índices de performance para busca por status, motivo, autoria e ordenação temporal
CREATE INDEX IF NOT EXISTS idx_curation_queue_status 
    ON public.curation_queue(status);

CREATE INDEX IF NOT EXISTS idx_curation_queue_escalation_reason 
    ON public.curation_queue(escalation_reason);

CREATE INDEX IF NOT EXISTS idx_curation_queue_created_at 
    ON public.curation_queue(created_at DESC);

CREATE INDEX IF NOT EXISTS idx_curation_queue_reviewer_id 
    ON public.curation_queue(reviewer_id);

CREATE INDEX IF NOT EXISTS idx_curation_queue_user_id 
    ON public.curation_queue(user_id);

CREATE INDEX IF NOT EXISTS idx_curation_queue_session_id 
    ON public.curation_queue(session_id);

-- Prevenção de duplicação desnecessária de dúvidas pendentes na mesma sessão de chat
CREATE UNIQUE INDEX IF NOT EXISTS idx_curation_unique_pending_session_query 
    ON public.curation_queue (session_id, md5(user_question)) 
    WHERE status = 'pending' AND session_id IS NOT NULL;

-- 3. Funções e Triggers de Integridade, Auditoria e Imutabilidade

-- 3.1 Atualização automática da coluna updated_at (sem fabricar reviewed_at)
CREATE OR REPLACE FUNCTION public.handle_curation_queue_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_curation_queue_updated_at ON public.curation_queue;
CREATE TRIGGER trg_curation_queue_updated_at
    BEFORE UPDATE ON public.curation_queue
    FOR EACH ROW EXECUTE FUNCTION public.handle_curation_queue_updated_at();

-- 3.2 Integridade estrita de INSERT
-- Exige status = 'pending' e ausência de campos de moderação/publicação para QUALQUER role
-- Protege contra injeção de dados forjados por usuários comuns
CREATE OR REPLACE FUNCTION public.check_curation_queue_insert_integrity()
RETURNS TRIGGER AS $$
BEGIN
    -- 1. Todo novo registro deve entrar obrigatoriamente como 'pending'
    IF NEW.status != 'pending' THEN
        RAISE EXCEPTION 'Operação negada: todo novo item de curadoria deve ser criado com status "pending". Status informado: "%".', NEW.status;
    END IF;

    -- 2. Nenhum INSERT pode conter dados de revisão ou publicação prévia
    IF NEW.reviewer_id IS NOT NULL 
       OR NEW.reviewed_at IS NOT NULL 
       OR NEW.published_at IS NOT NULL 
       OR NEW.validated_answer IS NOT NULL 
    THEN
        RAISE EXCEPTION 'Operação negada: inserção inicial não pode conter reviewer_id, reviewed_at, published_at ou validated_answer. Esses dados devem ser gerados exclusivamente durante a revisão administrativa.';
    END IF;

    -- 3. Proteção adicional para sinalização direta por usuário comum (não administrador)
    IF auth.role() = 'authenticated' AND NOT public.is_admin() THEN
        IF NEW.escalation_reason != 'user_reported_incorrect' THEN
            RAISE EXCEPTION 'Operação negada: usuários comuns só podem inserir itens com motivo "user_reported_incorrect".';
        END IF;
        IF NEW.user_id IS NULL OR NEW.user_id != auth.uid() THEN
            RAISE EXCEPTION 'Operação negada: o campo user_id deve corresponder obrigatoriamente ao usuário autenticado.';
        END IF;
        IF NEW.generated_answer IS NOT NULL THEN
            RAISE EXCEPTION 'Operação negada: usuários comuns não podem injetar generated_answer.';
        END IF;
        IF NEW.reviewer_notes IS NOT NULL THEN
            RAISE EXCEPTION 'Operação negada: usuários comuns não podem fornecer reviewer_notes.';
        END IF;
        IF NEW.retrieved_sources IS DISTINCT FROM '[]'::jsonb THEN
            RAISE EXCEPTION 'Operação negada: usuários comuns não podem injetar retrieved_sources arbitrários.';
        END IF;
        IF NEW.metadata IS DISTINCT FROM '{}'::jsonb THEN
            RAISE EXCEPTION 'Operação negada: usuários comuns não podem injetar metadata arbitrário.';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_curation_queue_insert_integrity ON public.curation_queue;
CREATE TRIGGER trg_curation_queue_insert_integrity
    BEFORE INSERT ON public.curation_queue
    FOR EACH ROW EXECUTE FUNCTION public.check_curation_queue_insert_integrity();

-- 3.3 Imutabilidade estrita de itens homologados e máquina de estados em UPDATE
CREATE OR REPLACE FUNCTION public.check_curation_queue_immutability()
RETURNS TRIGGER AS $$
BEGIN
    -- 1. Se o item já estava publicado (status = 'published'), bloqueia qualquer alteração
    -- em todas as 14 colunas funcionais e de auditoria (apenas updated_at pode mudar)
    IF OLD.status = 'published' THEN
        IF NEW.session_id IS DISTINCT FROM OLD.session_id
            OR NEW.user_id IS DISTINCT FROM OLD.user_id
            OR NEW.user_question IS DISTINCT FROM OLD.user_question
            OR NEW.user_comment IS DISTINCT FROM OLD.user_comment
            OR NEW.generated_answer IS DISTINCT FROM OLD.generated_answer
            OR NEW.status IS DISTINCT FROM OLD.status
            OR NEW.escalation_reason IS DISTINCT FROM OLD.escalation_reason
            OR NEW.retrieved_sources IS DISTINCT FROM OLD.retrieved_sources
            OR NEW.metadata IS DISTINCT FROM OLD.metadata
            OR NEW.validated_answer IS DISTINCT FROM OLD.validated_answer
            OR NEW.reviewer_id IS DISTINCT FROM OLD.reviewer_id
            OR NEW.reviewer_notes IS DISTINCT FROM OLD.reviewer_notes
            OR NEW.reviewed_at IS DISTINCT FROM OLD.reviewed_at
            OR NEW.published_at IS DISTINCT FROM OLD.published_at
        THEN
            RAISE EXCEPTION 'Operação negada: registros com status "published" são estritamente imutáveis para preservação probatória institucional.';
        END IF;
    END IF;

    -- 2. Máquina de Estados: validação estrita de transições de status
    IF OLD.status IS DISTINCT FROM NEW.status THEN
        -- 2.1 Impossível alterar status a partir de 'published'
        IF OLD.status = 'published' THEN
            RAISE EXCEPTION 'Operação negada: não é permitido alterar o status de um item já publicado.';
        END IF;

        -- 2.2 'rejected' é terminal: não pode transitar para pending, approved ou published
        IF OLD.status = 'rejected' THEN
            RAISE EXCEPTION 'Operação negada: itens rejeitados ("rejected") são terminais e não podem transitar para o status "%".', NEW.status;
        END IF;

        -- 2.3 'approved' só pode transitar para 'published' (não pode regredir para pending ou ir para rejected)
        IF OLD.status = 'approved' AND NEW.status != 'published' THEN
            RAISE EXCEPTION 'Operação negada: itens aprovados só podem transitar para "published". Transição para "%" é inválida.', NEW.status;
        END IF;

        -- 2.4 'pending' só pode transitar para 'approved' ou 'rejected' (não pode ir direto para published)
        IF OLD.status = 'pending' AND NEW.status NOT IN ('approved', 'rejected') THEN
            RAISE EXCEPTION 'Operação negada: publicação direta a partir de "pending" é proibida. O item deve passar previamente por aprovação ("approved").';
        END IF;
    END IF;

    -- 3. Validação de publicação: quando transita para 'published', exige reviewed_at explícito
    IF NEW.status = 'published' AND NEW.reviewed_at IS NULL THEN
        RAISE EXCEPTION 'Operação negada: publicação exige reviewed_at explicitamente preenchido.';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_curation_queue_immutability ON public.curation_queue;
CREATE TRIGGER trg_curation_queue_immutability
    BEFORE UPDATE ON public.curation_queue
    FOR EACH ROW EXECUTE FUNCTION public.check_curation_queue_immutability();

-- 3.4 Bloqueio total de exclusão física na fila de curadoria institucional
CREATE OR REPLACE FUNCTION public.check_curation_queue_prevent_delete()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Operação negada: exclusão física não é permitida na fila de curadoria institucional. Registros devem ser preservados para conformidade e auditoria (proposta de arquivamento lógico futuro).';
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_prevent_curation_deletion ON public.curation_queue;
CREATE TRIGGER trg_prevent_curation_deletion
    BEFORE DELETE ON public.curation_queue
    FOR EACH ROW EXECUTE FUNCTION public.check_curation_queue_prevent_delete();

-- 4. Habilitação de Row Level Security (RLS)
ALTER TABLE public.curation_queue ENABLE ROW LEVEL SECURITY;

-- 5. Políticas de Segurança (RLS)

-- 5.1 Inserção:
-- - Administrador ativo pode registrar pendências diretamente (sujeito aos triggers);
-- - Usuário comum autenticado pode inserir APENAS sua própria sinalização de resposta incorreta,
--   exigindo user_id = auth.uid(), escalation_reason = 'user_reported_incorrect', status = 'pending',
--   sem resposta validada, notas ou auditoria, e sem injetar fontes/metadados arbitrários;
-- - Usuários anônimos são bloqueados por padrão.
DROP POLICY IF EXISTS "curation_insert_authenticated" ON public.curation_queue;
DROP POLICY IF EXISTS "curation_insert_policy" ON public.curation_queue;

CREATE POLICY "curation_insert_policy" ON public.curation_queue
    FOR INSERT TO authenticated
    WITH CHECK (
        (SELECT public.is_admin())
        OR (
            user_id = auth.uid()
            AND status = 'pending'
            AND escalation_reason = 'user_reported_incorrect'
            AND generated_answer IS NULL
            AND validated_answer IS NULL
            AND reviewer_id IS NULL
            AND reviewed_at IS NULL
            AND published_at IS NULL
            AND reviewer_notes IS NULL
            AND retrieved_sources = '[]'::jsonb
            AND metadata = '{}'::jsonb
        )
    );

-- 5.2 Leitura: Restrita exclusivamente a administradores ativos da EMSERH.
-- Usuários comuns não possuem permissão de leitura sobre a fila de curadoria.
DROP POLICY IF EXISTS "curation_select_admin" ON public.curation_queue;
CREATE POLICY "curation_select_admin" ON public.curation_queue
    FOR SELECT TO authenticated
    USING ((SELECT public.is_admin()));

-- 5.3 Atualização: Restrita exclusivamente a administradores ativos da EMSERH e
-- limitada a itens NÃO publicados (itens com status != 'published').
DROP POLICY IF EXISTS "curation_update_admin" ON public.curation_queue;
CREATE POLICY "curation_update_admin" ON public.curation_queue
    FOR UPDATE TO authenticated
    USING (
        (SELECT public.is_admin()) 
        AND status != 'published'
    )
    WITH CHECK ((SELECT public.is_admin()));

-- 5.4 Exclusão: Bloqueada para todos os usuários autenticados (inclusive administradores).
-- A remoção de registros via API de clientes é negada por omissão de política de DELETE (default deny).
-- Além disso, o trigger trg_prevent_curation_deletion bloqueia qualquer DELETE físico.
DROP POLICY IF EXISTS "curation_delete_admin" ON public.curation_queue;
