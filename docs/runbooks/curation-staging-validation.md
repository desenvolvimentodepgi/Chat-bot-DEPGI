# Runbook Oficial: Validação das Migrations 006 e 007 e Smoke Tests (Staging)

**Documento:** `docs/runbooks/curation-staging-validation.md`  
**Data da Consolidação:** 21/09/2026  
**Classificação:** Homologação Técnica e Governança de Banco de Dados  
**Ambiente:** Supabase Staging/Desenvolvimento (PostgreSQL 15 Real)  
**Status:** **HOMOLOGADO COM LIMITAÇÕES EM STAGING (PRODUÇÃO PENDENTE)**  

---

## 1. Objetivo

Consolidar o registro técnico, probatório e auditável da validação das migrations:
- **`006_create_curation_queue.sql`**: Tabela da esteira de curadoria institucional, auditoria, RLS e salvaguardas de imutabilidade.
- **`007_harden_is_admin_security.sql`**: Endurecimento de segurança da função `public.is_admin()`, fixação de `search_path` e revogação de acessos anônimos.

O documento sintetiza a bateria dinâmica de 53 testes reais contra o PostgreSQL, a suíte local de testes automatizados (166 testes), duas rodadas de smoke tests ponta a ponta com inferência do LLM principal (`Qwen3 4B`) e fallback (`Qwen3 1.7B`), além da criação e validação funcional de identidade sintética corporativa.

---

## 2. Escopo

- **Banco de Dados:** Tabelas `public.curation_queue`, `public.profiles`, views e funções RPC associadas.
- **Segurança & RBAC:** Políticas de Row Level Security (RLS), segurança da função `public.is_admin()`, diferenciação entre papéis `anon`, `authenticated (user)`, `authenticated (admin)` e `service_role`.
- **Integridade Estrutural:** Triggers de integridade de inserção, validações de transição de estado, imutabilidade estrita pós-publicação e bloqueio irrestrito de exclusão física (`DELETE`).
- **Pipeline RAG & Modelos:** Execução orquestrada via Docker Compose (`emserh-bot-backend`, `emserh-bot-llm`, `emserh-bot-llm17`), recuperação semântica no `pgvector` e fundamentação de respostas.
- **Ciclo de Vida de Autenticação:** Validação de login real corporativo e autorizações de endpoints.

---

## 3. Ambiente Staging / Desenvolvimento

Toda a bateria de testes foi conduzida exclusivamente no ambiente de homologação:

- **Host Supabase:** `https://vozrsstbzprnyuheujpy.supabase.co` (PostgreSQL 15 real com PostgREST e GoTrue Auth).
- **Backend API:** FastAPI v1 em container Docker (`emserh-bot-backend`) escutando na porta 8000.
- **Servidores LLM Locais:**
  - Principal: `ghcr.io/ggml-org/llama.cpp:server` na porta 8080 (`/models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf`).
  - Fallback: `ghcr.io/ggml-org/llama.cpp:server` na porta 8081 (`/models/Qwen3-1.7B-Q4_K_M.gguf`).
- **Modelo de Embedding:** `sentence-transformers` com `intfloat/multilingual-e5-small` (vetores de dimensão 384).
- **Declaração de Isolamento:** O ambiente de produção **não foi conectado, não recebeu comandos e não está aprovado por este documento**.

---

## 4. Migrations Aplicadas no Staging

As migrações ativas no ambiente staging seguem a cronologia oficial:

1. `001_create_profiles.sql`: Perfis de colaboradores, RLS base e sincronização via trigger `handle_new_user`.
2. `002_create_admin_invites_and_audit.sql`: Convites administrativos temporários de 24h e tabela append-only `admin_audit_logs`.
3. `003_admin_guard_rules.sql`: Salvaguarda anti-bloqueio que impede rebaixamento do último admin ativo.
4. `004_create_documents_and_vectors.sql`: Extensão `pgvector`, tabela `document_chunks` (384 dimensões), índice HNSW e RPC `match_documents`.
5. `005_fix_match_documents_security.sql`: Endurecimento da RPC vetorial (`SECURITY INVOKER` e fixação de search_path).
6. `006_create_curation_queue.sql`: Esteira de curadoria, auditoria temporal e RLS granular.
7. `007_harden_is_admin_security.sql`: Endurecimento de privilégios e search_path seguro para `public.is_admin()`.

---

## 5. Estrutura da Tabela `public.curation_queue`

```sql
CREATE TABLE public.curation_queue (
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
            'no_evidence', 'low_confidence', 'processing_error',
            'conflicting_sources', 'manual_review', 'user_reported_incorrect'
        )),
    retrieved_sources JSONB NOT NULL DEFAULT '[]'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    validated_answer TEXT,
    reviewer_id UUID REFERENCES public.profiles(id) ON DELETE RESTRICT,
    reviewer_notes TEXT,
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at TIMESTAMPTZ
);
```

### Constraints Validadas
- **Integridade JSONB:** `check_retrieved_sources_is_array` e `check_metadata_is_object`.
- **Integridade de Publicação:**
  - `check_published_has_validated_answer`: exige resposta preenchida.
  - `check_published_has_reviewer`: exige `reviewer_id`.
  - `check_published_has_reviewed_at`: exige timestamp de revisão.
  - `check_published_has_published_at`: exige timestamp de publicação.
  - `check_published_temporal_consistency`: garante `published_at >= reviewed_at`.
- **Integridade de Estados Intermediários:**
  - `check_pending_has_no_publication_data`: `published_at IS NULL` para `pending`.
  - `check_rejected_has_reviewer` e `check_rejected_has_no_publication_data`.
  - `check_approved_has_reviewer` e `check_approved_has_no_publication_data`.

### Índices Operacionais
- B-Tree: `status`, `user_id`, `reviewer_id`, `created_at` e composto `(status, created_at DESC)`.
- GIN: `retrieved_sources` (`jsonb_path_ops`) e `metadata` (`jsonb_path_ops`).
- Parcial / Unicidade: `idx_curation_queue_session_pending` em `(session_id)` onde `status = 'pending'`.

---

## 6. Função `public.is_admin()` e Migration 007

A migration 007 corrigiu a superfície de ataque em funções `SECURITY DEFINER`:

```sql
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
$$ LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp;

REVOKE ALL ON FUNCTION public.is_admin() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.is_admin() TO authenticated, service_role;
```

### Resultados Comprovados em Staging
1. **Anon:** Tentativa de execução direta da RPC bloqueada com `HTTP 401/403` (permissão negada no schema).
2. **Usuário Comum Ativo:** Retorna `false`.
3. **Administrador Ativo:** Retorna `true`.
4. **Administrador Desativado (`status = 'deactivated'`):** Retorna `false`.
5. **Mitigação de Search Path:** Proteção contra sequestro de esquema (`search_path` fixado estritamente).

---

## 7. Matriz de Permissões (RBAC / RLS)

| Papel / Role | `SELECT` | `INSERT` | `UPDATE` | `DELETE` |
|---|---|---|---|---|
| **Anônimo (`anon`)** | Bloqueado (0 rows / 403) | Bloqueado por RLS | Bloqueado | Bloqueado |
| **Colaborador Comum (`user`)** | Bloqueado (Sigilo da fila) | Permitido **somente** própria sinalização (`user_reported_incorrect`, `pending`, sem injetar resposta ou fontes) | Bloqueado | Bloqueado |
| **Administrador Ativo (`admin`)** | Total na fila | Permitido (triagem/pendências) | Permitido em itens **não publicados** (`status != 'published'`) | Bloqueado (Trigger) |
| **Administrador Desativado** | Bloqueado | Bloqueado | Bloqueado | Bloqueado |
| **`service_role` (Backend)** | Acesso Irrestrito | Acesso Irrestrito (auto-escalonamento RAG) | Acesso Irrestrito | Acesso elevado, sujeito aos triggers de integridade,
à imutabilidade pós-publicação e ao bloqueio físico de DELETE |

---

## 8. Máquina de Estados

O fluxo de homologação segue a máquina de estados validada por triggers:

```mermaid
stateDiagram-v2
    [*] --> pending: Inserção Automática (RAG) ou Manual (Usuário)
    pending --> approved: Admin valida e aprova
    pending --> rejected: Admin rejeita
    approved --> published: Admin homologa e publica
    approved --> rejected: Admin rejeita item aprovado
    
    published --> [*]: Imutável (Somente Leitura)
    rejected --> [*]: Retido para auditoria
```
Itens rejeitados não são arquivados logicamente neste estágio.
Eles permanecem retidos na tabela para fins de auditoria.
A implementação de archived_at/status = 'archived' permanece pendente
e está prevista como evolução futura do esquema.

### Regras Estritas de Transição
1. **Publicação Direta Proibida:** Transição `pending -> published` é barrada com erro `P0001` pelo trigger `trg_curation_queue_immutability`. O item deve passar obrigatoriamente por `approved`.
2. **Revisão Explícita:** Ao transitar para `published`, `reviewed_at` deve estar preenchido; o banco não gera data fictícia de revisão.
3. **Imutabilidade Pós-Publicação:** Itens com `status = 'published'` têm 14 colunas congeladas contra qualquer modificação posterior.

---

## 9. Bateria de Testes Dinâmicos Reais (PostgreSQL Staging)

A suite de validação automatizada contra o cluster Supabase staging (`scratch/dynamic_validation_suite.py`) obteve aprovação unânime em **53 de 53 casos de teste** (100% de sucesso):

- **Introspecção Estrutural:** 17 colunas verificadas, 12 constraints de tabela ativas, 8 índices confirmados, 3 triggers operacionais.
- **Segurança da RPC `public.is_admin()`:** 5 verificações aprovadas (anon revogado, admin ativo=true, user=false, admin desativado=false, search_path fixado).
- **Políticas RLS em `curation_queue`:** 11 verificações aprovadas (bloqueio de anon, inserção de sinalização própria por user com `Prefer: return=minimal`, bloqueio de forjamento de `user_id`, motivo indevido, `generated_answer`, metadados ou fontes).
- **Transições de Máquina de Estados:** 8 verificações aprovadas (validação de transições válidas e bloqueio de transições inválidas/diretas).
- **Imutabilidade de Itens Publicados:** 14 verificações em coluna única aprovadas (tentativa de adulteração em cada uma das 14 colunas funcionais rejeitada).
- **Bloqueio de Exclusão Física:** 3 verificações aprovadas (tentativas de `DELETE` por anon, user e admin rejeitadas incondicionalmente pelo trigger `trg_prevent_curation_deletion`).

---

## 10. Suíte de Testes Locais

Baterias executadas com o ambiente de testes unitários e de integração:

```text
pytest tests/test_curation_migration_rules.py -q  --> 21 passed (0.36s)
pytest tests/test_curation.py -q                  --> 16 passed (0.34s)
pytest tests/ -q                                  --> 166 passed (11.56s)
```

---

## 11. Smoke Test com LLM Principal (Qwen3 4B)

Executado através da API oficial (`POST /api/v1/chat/query`):

- **Pergunta Submetida:** `[SMOKE-STAGING-LLM-2026-09-21] Qual é o objetivo do Sistema de Gestão da Qualidade (SGQ) segundo o manual institucional?`
- **Resultado HTTP:** `HTTP 200 OK`
- **Status de Fundamentação (`grounding_status`):** `answered`
- **Escalonamento Automático:** `null` (não acionado; resposta fundamentada nos documentos)
- **Modelo Efetivo:** `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` (Container `emserh-bot-llm`)
- **Provedor Fallback (`emserh-bot-llm17`):** Saudável em prontidão (não precisou ser acionado).
- **Fontes Documentais Auditadas:**
  1. `MAN-0001-Manual do SGQ_Rev04.pdf` | **Pág 12** | Similaridade: `0.8808`
  2. `MAN-0001-Manual do SGQ_Rev04.pdf` | **Pág 4** | Similaridade: `0.8704`
  3. `MAN-0001-Manual do SGQ_Rev04.pdf` | **Pág 20** | Similaridade: `0.8701`
- **Síntese da Resposta:** Resposta institucional rigorosa, concisa e com citação explícita do manual e páginas correspondentes.

---

## 12. Criação e Login Real do Usuário Sintético

Para eliminar o uso de JWTs forjados em simulações, foi instanciada uma identidade sintética corporativa:

- **E-mail:** `smoke.user@…` — conta exclusiva de staging.
- **Mecanismo:** Supabase Auth Admin API (GoTrue) com `email_confirm: true`.
- **Armazenamento de Senha:** Gerada criptograficamente e mantida estritamente em variáveis de ambiente (`SMOKE_USER_PASSWORD` no `.env` do servidor), sem qualquer exposição em logs.
- **ID Vinculado:** `8d44ffaf...-...c12b` (idêntico em `auth.users` e `public.profiles`).
- **Validação de Login (`POST /api/v1/auth/login`):** `HTTP 200 OK`, emitindo token Bearer legítimo (`expires_in = 3600s`).
- **Perfil Verificado (`GET /api/v1/auth/me`):** `HTTP 200 OK` com `role = 'user'`, `status = 'active'`, `setor = 'DEPGI'`, `cargo = 'Analista de Qualidade'`.

---

## 13. Resultado do Fluxo do Usuário Comum

Com o token legítimo do colaborador obtido no login real:

1. **Consulta ao Chat:** `POST /api/v1/chat/query` responde com `HTTP 200 OK`, permitindo interação com o RAG.
2. **Sinalização Manual:** Submissão direta a `POST /rest/v1/curation_queue` com motivo `user_reported_incorrect` aceita com `HTTP 201 Created` (utilizando header `Prefer: return=minimal`).
3. **Bloqueio de Leitura:** Tentativa de listar itens em `/api/v1/curation` rejeitada com `HTTP 403 Forbidden` (`detail: 'Acesso restrito a administradores ativos da EMSERH.'`).
4. **Bloqueio de Ações:** Tentativas de aprovação (`/approve`) e publicação (`/publish`) rejeitadas com `HTTP 403 Forbidden`.

---

## 14. Resultado do Fluxo do Administrador

Com a identidade do administrador homologado (`88331138...-...c4b1`):

1. **Listagem:** `GET /api/v1/curation` retornou `HTTP 200 OK` com todos os itens da fila e metadados.
2. **Triagem e Edição:** Item aberto (`HTTP 200`) e resposta validada registrada via `PATCH /api/v1/curation/{id}/answer` (`HTTP 200`).
3. **Aprovação:** `POST /api/v1/curation/{id}/approve` transitou o status para `approved` (`HTTP 200`).
4. **Publicação:** `POST /api/v1/curation/{id}/publish` transitou o status para `published` (`HTTP 200`).
5. **Auditoria em Banco:** Registros de `reviewer_id`, `reviewed_at` e `published_at` preenchidos e validados pela constraint temporal.

---

## 15. Imutabilidade e Bloqueio de DELETE

- **API de Curadoria:** Chamada `PATCH /api/v1/curation/{id}/answer` em item com status `published` retorna `HTTP 400 Bad Request` com a mensagem `"Não é possível alterar resposta de item já publicado."`.
- **PostgREST / Banco de Dados:** Política `curation_update_admin` impede UPDATE em itens publicados (`status != 'published'`). Adicionalmente, o trigger `trg_curation_queue_immutability` impede alteração em qualquer uma das 14 colunas de negócio.
- **Bloqueio Físico de Exclusão:** O trigger `trg_prevent_curation_deletion` rejeitou 100% das tentativas de `DELETE` físico (`RAISE EXCEPTION` com código `P0001`).

---

## 16. Registros de Teste Preservados no Staging

Em conformidade com a proibição de `DELETE` físico e desligamento de triggers, os registros criados nas validações permanecem preservados e rastreáveis na tabela `public.curation_queue`:

| ID Mascarado | Prefixo / Tag | Papel do Registro | Status Atual |
|---|---|---|---|
| `5558fd87...-...fbef` | `[SMOKE-STAGING-LLM-2026-09-21]` | Sinalização manual homologada e publicada | `published` |
| `d9dcea5b...-...3619` | `[SMOKE-STAGING-LLM-2026-09-21]` | Sinalização de teste do fluxo | `pending` |
| `6cdd280a...-...21e1` | `[SMOKE-STAGING-LLM-2026-09-21]` | Validação de payload com PostgREST minimal | `pending` |
| `c847bb94...-...310b` | `[SMOKE-STAGING-2026-09-21]` | Sinalização manual round 1 | `published` |
| `1ba52c65...-...04cb` | `[SMOKE-STAGING-2026-09-21]` | Auto-escalonamento RAG round 1 | `pending` |
| Vários (Lote) | `[TESTE-VALIDACAO-STAGING]` | 12 itens gerados na suite dinâmica de 53 testes | `pending` / `approved` / `rejected` / `published` |

---

## 17. Limitações Identificadas

1. **Latência de Inferência do LLM em CPU:**
   - A geração local do modelo Qwen3 4B em CPU sem aceleração por GPU resultou em latências entre 97 e 277 segundos para contextos documentais com múltiplas fontes. Em produção, será mandatório suporte a GPU ou provisionamento dedicado.
2. **Respostas Publicadas Sem Reindexação no RAG (Classe B):**
   - Itens publicados na `curation_queue` **não são inseridos automaticamente** na tabela vetorial `document_chunks`. Quando submetida pergunta semelhante, o RAG consulta apenas as fontes estáticas originais.
3. **Ausência de Arquivamento Lógico (Soft-Delete):**
   - Como a exclusão física é terminantemente proibida pelo trigger, registros de homologação e itens descartados permanecem na fila ativa sem um mecanismo de expurgo lógico (`archived_at` ou status `archived`).

---

## 18. Critérios Obrigatórios Antes da Aplicação em Produção

A aplicação das migrations 006 e 007 em produção depende do cumprimento estrito dos seguintes pré-requisitos:

- [ ] **Aprovação Formal de Governança:** Homologação assinada pela liderança da DEPGI e comitê técnico EMSERH.
- [ ] **Janela de Manutenção Programada:** Execução em horário de baixo tráfego com backup lógico integral prévio (`pg_dump` dos schemas `public` e `auth`).
- [ ] **Ambiente de Produção Sanitizado:** Garantir ausência de registros de teste no banco produtivo antes da ativação do trigger bloqueador de `DELETE`.
- [ ] **Ajuste de Hardware do LLM:** Disponibilidade de aceleração por GPU ou endpoint de inferência corporativa com latência SLA < 5 segundos.
- [ ] **Revisão de Índices:** Análise de cardinalidade da tabela `curation_queue` e confirmação dos índices GIN em produção.

---

## 19. Plano de Rollback

> [!WARNING]
> O rollback da migration 007 não pode restaurar permissões para `anon`, pois isso reabriria a superfície de ataque protegida pela migration.

Caso ocorra anomalia durante ou após a aplicação das migrations, os procedimentos abaixo estabelecem ações de contingência emergenciais e estritamente controladas. Nenhum rollback deve ser executado de forma automática ou sem autorização formal da equipe responsável.

### 19.1 Rollback da Migration 007 (`public.is_admin()`)

Reversão controlada da configuração de segurança da função `public.is_admin()`, preservando o `search_path` seguro e sem conceder execução ao papel `anon`.

Caso seja necessário redefinir a implementação interna da função mantendo o padrão de segurança estabelecido:

```sql
-- Reversão controlada da função public.is_admin()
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

-- Preservação explícita do search_path seguro mitigando vulnerabilidades de resolução
ALTER FUNCTION public.is_admin() SET search_path = pg_catalog, public, pg_temp;

-- Revogação estrita de privilégios públicos e anônimos (não reabrir para anon)
REVOKE ALL ON FUNCTION public.is_admin() FROM PUBLIC, anon;

-- Concessão restrita exclusivamente a papéis autorizados
GRANT EXECUTE ON FUNCTION public.is_admin() TO authenticated, service_role;
```

### 19.2 Rollback da Migration 006 (`public.curation_queue`)

> [!CAUTION]
> **Procedimento Emergencial Excepcional:**  
> A reversão da migration 006 é uma operação de contingência crítica e **não deve ser utilizada como procedimento rotineiro**. A eventual remoção da tabela `public.curation_queue` destruirá de forma irreversível todo o histórico auditável de sinalizações, curadorias e homologações institucionais.  
> - **Obrigatoriedade de Backup Prévio:** É mandatório realizar backup lógico completo (`pg_dump`) antes de qualquer intervenção.  
> - **Validação Prévia:** O procedimento deve ser formalmente validado contra a migration real aplicada antes de qualquer execução em qualquer ambiente.  
> - **Autorização Formal:** Proibida a execução automática ou manual sem aprovação formal e expressa da governança técnica.

A reversão emergencial deve contemplar a revisão ordenada de todos os objetos associados criados pela migration: políticas de RLS, triggers, funções auxiliares, índices, constraints e a própria tabela:

```sql
-- ==============================================================================
-- PROCEDIMENTO EMERGENCIAL DE ROLLBACK - MIGRATION 006
-- ATENÇÃO: Executar somente com aprovação formal e backup prévio confirmado.
-- ==============================================================================

-- 1. Remoção de Políticas de Segurança (Row Level Security)
DROP POLICY IF EXISTS "curation_insert_policy" ON public.curation_queue;
DROP POLICY IF EXISTS "curation_select_admin" ON public.curation_queue;
DROP POLICY IF EXISTS "curation_update_admin" ON public.curation_queue;
DROP POLICY IF EXISTS "curation_delete_admin" ON public.curation_queue;
-- Observação: Confirmar o nome e a existência de cada policy na migration aplicada antes da execução.

-- 2. Remoção de Triggers Associados
DROP TRIGGER IF EXISTS trg_prevent_curation_deletion ON public.curation_queue;
DROP TRIGGER IF EXISTS trg_curation_queue_immutability ON public.curation_queue;
DROP TRIGGER IF EXISTS trg_curation_queue_insert_integrity ON public.curation_queue;
DROP TRIGGER IF EXISTS trg_curation_queue_updated_at ON public.curation_queue;
-- Observação: Confirmar o nome e a existência de cada trigger na migration aplicada antes da execução.

-- 3. Remoção das Funções de Suporte e Auditoria dos Triggers
DROP FUNCTION IF EXISTS public.check_curation_queue_prevent_delete();
DROP FUNCTION IF EXISTS public.check_curation_queue_immutability();
DROP FUNCTION IF EXISTS public.check_curation_queue_insert_integrity();
DROP FUNCTION IF EXISTS public.handle_curation_queue_updated_at();
-- Observação: Confirmar a assinatura e a existência de cada função na migration aplicada antes da execução.

-- 4. Remoção de Índices Específicos
DROP INDEX IF EXISTS public.idx_curation_queue_status;
DROP INDEX IF EXISTS public.idx_curation_queue_user_id;
DROP INDEX IF EXISTS public.idx_curation_queue_reviewer_id;
DROP INDEX IF EXISTS public.idx_curation_queue_created_at;
DROP INDEX IF EXISTS public.idx_curation_queue_status_created;
DROP INDEX IF EXISTS public.idx_curation_queue_sources_gin;
DROP INDEX IF EXISTS public.idx_curation_queue_metadata_gin;
DROP INDEX IF EXISTS public.idx_curation_queue_session_pending;
-- Observação: Confirmar o nome e a existência de cada índice na migration aplicada antes da execução.

-- 5. Revisão de Constraints de Tabela
-- Constraints de integridade estrutural (como check_retrieved_sources_is_array,
-- check_published_temporal_consistency, etc.) são descartadas automaticamente
-- no eventual drop da tabela, mas devem ser avaliadas caso a tabela seja mantida.
-- Observação: Confirmar o nome e a existência de cada constraint na migration aplicada antes da execução.

-- 6. Revisão de Grants, Revokes e Permissões de Tabela
-- Confirmar se permissões explícitas adicionais foram atribuídas à tabela antes de eventual drop.

-- 7. Remoção da Tabela public.curation_queue
-- AVISO CRÍTICO: Executar a linha abaixo apenas se a tabela foi recém-criada sem dados
-- institucionais legítimos ou se o descarte total for formalmente homologado com backup confirmado.
-- DROP TABLE IF EXISTS public.curation_queue CASCADE;
```

---

## 20. Próximos Passos Recomendados

1. **Pipeline Assíncrono de Reindexação (Worker RAG):** Desenvolver serviço em background que monitore itens com `status = 'published'` na `curation_queue`, extraia o par `(user_question, validated_answer)` e insira como novo chunk vetorial em `public.document_chunks`.
2. **Evolução de Esquema para Arquivamento Lógico (Migration 008):** Adicionar coluna `archived_at TIMESTAMPTZ` e status `archived` para permitir a saída visual de itens desnecessários da fila de triagem sem violar a retenção auditável de dados.
3. **Interface Administrativa (Frontend):** Integrar a esteira de curadoria aos componentes do painel administrativo no frontend Next.js.
4. **Automação de CI/CD para Staging:** Incluir a execução automática da suíte dinâmica de testes como gate em pipelines de homologação.

---

## 21. Reindexação Controlada do Protótipo (MVP)

> [!IMPORTANT]
> **Status Operacional:** Procedimento **manual e operacionalmente controlado**, concebido para demonstração funcional do protótipo em ambiente de homologação.
> **Isolamento de Ambiente:** Validado **estritamente em Staging / Desenvolvimento** (`https://vozrsstbzprnyuheujpy.supabase.co`). O ambiente de produção **não foi conectado nem modificado**.
> **Declaração de Escopo Reduzido:** O worker assíncrono permanente em background, a tabela de Transactional Outbox e o container dedicado **não foram implementados nesta etapa** e permanecem previstos como hardening futuro. **Não afirmar que o worker assíncrono está pronto**.

### 21.1 Arquitetura Operacional do MVP
Para viabilizar a recuperação de respostas homologadas pelo RAG sem quebrar as travas de imutabilidade da migration 006:
1. **Documento Contêiner:** Foi instanciado em `public.documents` o contêiner virtual:
   - `file_id`: `'curation_knowledge_base'`
   - `name`: `'Base de Conhecimento Curada - DEPGI'`
   - `mime_type`: `'application/vnd.emserh.curation'`
   - `folder_path`: `'/Curadoria'`
   - `status`: `'active'`
2. **Fragmento Canônico:** Cada resposta homologada é montada com marcador institucional e metadados de rastreabilidade:
   ```text
   [CONTEÚDO CURADO - BASE DE CONHECIMENTO DEPGI/EMSERH]
   Origem: Curadoria Institucional | Item: {curation_id} | Hash: {content_hash}
   Dúvida do Colaborador: {user_question}
   Resposta Validada: {validated_answer}
   ```
3. **Embeddings Locais:** Utiliza o modelo `intfloat/multilingual-e5-small` (dimensão 384, prefixo assimétrico `passage: `).
4. **Persistência Vetorial:** Gravado em `public.document_chunks` com `method = 'native'`, `confidence = 1.0` e `document_id` apontando para o contêiner institucional.
5. **Idempotência Estrita:** O cálculo SHA-256 do par `user_question||validated_answer` e a assinatura de rastreabilidade impedem qualquer duplicação de fragmentos no banco.

### 21.2 Guia de Execução

#### 1. Simulação Segura (Dry-Run)
Inspeciona todos os itens com `status = 'published'` e projeta os chunks e embeddings em memória sem realizar escritas no banco:
```powershell
python scripts/reindex_curation_cli.py --dry-run
```

#### 2. Reindexação de um Único Item Específico
Reindexa pontualmente um registro homologado de staging através do seu UUID:
```powershell
python scripts/reindex_curation_cli.py --execute --item-id 5558fd87-5ce0-4fe0-8664-02c63f65fbef
```

#### 3. Reindexação Controlada em Lote com Limite
```powershell
python scripts/reindex_curation_cli.py --execute --limit 5
```

### 21.3 Verificação dos Resultados

1. **Inspeção na Base Vetorial (`public.document_chunks`):**
   - Confirmar a existência do documento contêiner com `total_chunks >= 1`.
   - Confirmar o chunk com `method = 'native'`, dimensão 384 e o marcador `[CONTEÚDO CURADO - BASE DE CONHECIMENTO DEPGI/EMSERH]`.
2. **Validação de Idempotência:**
   - Ao reexecutar o comando com o mesmo `--item-id`, o relatório deve indicar `skipped_already_indexed` com `Total Indexado: 0` e `Total Ignorado: 1`.
3. **Validação Ponta a Ponta via Endpoint Oficial (`POST /api/v1/chat/query`):**
   - Submeter pergunta correlata: *"Qual é o objetivo do SGQ segundo a curadoria institucional da DEPGI?"*
   - O RAG recupera a fonte `'Base de Conhecimento Curada - DEPGI'` com alta similaridade (> 0.90) e localização `'Geral'`.
   - O LLM local gera resposta fundamentada citando explicitamente a fonte curada e seu hash de conformidade.

### 21.4 Limitações Operacionais Identificadas
1. **Procedimento Manual/Disparado via CLI:** A reindexação depende do acionamento do script operacional ou rotina externa agendada, inexistindo ainda escuta automática em tempo real de novos itens publicados.
2. **Ausência de Transactional Outbox:** As alterações de curadoria e reindexação ainda não possuem tabela desacoplada de eventos transacionais (Migration 008 pendente).
3. **Latência de Inferência do LLM em CPU:** A inferência local com `Qwen3 4B` sem aceleração por GPU requer timeouts de cliente estendidos (~240-360 segundos) durante os testes de homologação.

### 21.5 Plano Futuro para Hardening
1. **Migration 008 (`008_create_curation_reindexing_outbox.sql`):** Criação da tabela de outbox com trigger automático pós-publicação.
2. **Worker Assíncrono Permanente:** Serviço em background (daemon ou task lifespan desacoplada) consumindo a outbox com backoff exponencial e recuperação automática pós-falha.

### 21.6 Procedimento de Rollback Lógico (Sem DELETE Físico)
Em respeito estrito à política institucional de não exclusão física (`DELETE`/`TRUNCATE` proibidos):
1. **Desativação Lógica do Contêiner:** Para revogar a recuperação de todas as respostas curadas pelo RAG, atualiza-se o status do documento contêiner em `public.documents`:
   ```sql
   UPDATE public.documents 
   SET status = 'deprecated', updated_at = now() 
   WHERE file_id = 'curation_knowledge_base';
   ```
2. **Efeito Imediato:** A RPC `match_documents` filtra estritamente por `d.status = 'active'`. Com isso, todos os chunks vinculados ao contêiner deixam de ser retornados nas buscas semânticas instantaneamente, sem necessidade de exclusão física dos fragmentos.

---

## 22. Frontend MVP - Guia de Execução e Validação Operacional

Esta seção documenta a camada de interface web (Frontend MVP) desenvolvida para apresentação e homologação visual do **Chat-bot-DEPGI**, com fidelidade aos padrões, tokens e componentes do Design System institucional (`C:\Users\alicio.souza\Documents\DS\assets\design_system.html`).

### 22.1 Como Iniciar o Frontend

1. **Pré-requisitos:**
   - Backend FastAPI em execução na porta 8000 (`docker-compose up -d backend` ou container `emserh-bot-backend`).
   - Node.js 18+ e npm instalados.
2. **Comandos de Execução:**
   ```bash
   # Acessar a pasta do frontend
   cd frontend

   # Instalar dependências (caso ainda não realizado)
   npm install

   # Iniciar servidor de desenvolvimento (Porta 3000)
   npm run dev
   ```
3. **Acesso no Navegador:**
   - URL: `http://localhost:3000`
   - O servidor Vite possui proxy reverso configurado para repassar requisições `/api` diretamente ao backend em `http://localhost:8000`.

### 22.2 Telas e Componentes Disponíveis

1. **Tela 1: Login Institucional (`LoginScreen`):**
   - Campos de e-mail institucional (validação estrita do domínio `@emserh.ma.gov.br`) e senha.
   - Feedback visual de carregamento (`loading`) e banner de erro amigável em caso de credenciais inválidas.
   - Redirecionamento condicional baseado no papel retornado pela API (`user` vs `admin`).
2. **Tela 2: Chat do Usuário (`ChatScreen`):**
   - Hero institucional estilizado conforme `design_system.html` (badge chip com brilho, título monumental com gradiente EMSERH e subtítulo explicativo).
   - Campo de pergunta em pílula (`.pill-form-container`) com botão de envio integrado.
   - Renderização da resposta do RAG acompanhada de badges de fundamentação (`grounding_status`) e pontuação de similaridade semântica.
   - Citações documentais sanfonadas exibindo nome do arquivo, página/slide/planilha e trecho do documento.
   - Botão **"Sinalizar Resposta"** com modal de confirmação e alerta de sucesso pós-envio.
3. **Tela 3: Curadoria Administrativa (`CurationScreen`):**
   - Acesso estritamente restrito a colaboradores com papel `admin`.
   - Filtro de itens por abas de status: *Todas*, *Pendentes* (`pending`), *Aprovadas* (`approved`), *Rejeitadas* (`rejected`) e *Publicadas* (`published`).
   - Painel de revisão exibindo pergunta original, resposta da IA e fontes recuperadas.
   - Editor de **Resposta Validada** e anotações do curador.
   - Ações de **Aprovar**, **Rejeitar** e **Publicar no Acervo**.
   - **Imutabilidade e Bloqueio de Publicados:** Itens publicados são estritamente marcados como somente leitura (`readOnly`), bloqueando qualquer tentativa de alteração na interface.
4. **Barra de Navegação Global (`Navbar`):**
   - Formato em pílula flutuante (`.ds-navbar`), emblema oficial da EMSERH e indicação de versão.
   - Links de alternância de tela (*Chat* e *Curadoria* — a aba de curadoria só é renderizada para administradores).
   - Alternador de tema (*Modo Claro* / *Modo Escuro*) persistido no navegador.
   - Pill de perfil do usuário e botão **Sair** (encerra a sessão e limpa credenciais locais).

### 22.3 Fluxo Operacional do Usuário Comum

1. O colaborador acessa `http://localhost:3000` e autentica-se com suas credenciais corporativas (`@emserh.ma.gov.br`).
2. O sistema valida o token JWT e direciona o usuário para a tela de Chat. A aba de Curadoria é omitida da navegação e seu acesso direto é bloqueado por guarda de rota.
3. O colaborador submete perguntas institucionais e visualiza as fontes normativas consultadas.
4. Caso a resposta gerada pareça imprecisa, o colaborador clica em **"Sinalizar Resposta"**, acionando o endpoint `POST /api/v1/chat/flag`.
5. Uma pendência com motivo `user_reported_incorrect` é registrada na fila de curadoria sem expor dados internos ao colaborador.

### 22.4 Fluxo Operacional do Administrador

1. O administrador homologado efetua login com e-mail administrativo.
2. O sistema reconhece o papel `admin` e disponibiliza a aba **"Curadoria"** na navbar.
3. Na esteira de curadoria, o administrador visualiza perguntas escaladas automaticamente pelo RAG ou sinalizadas voluntariamente por colaboradores.
4. O curador redige a resposta oficial definitiva no campo **Resposta Validada**.
5. O curador pode:
   - **Salvar Rascunho:** Mantém o item em edição.
   - **Aprovar:** Transita o status para `approved`.
   - **Rejeitar:** Transita o status para `rejected` com justificativa auditável.
   - **Publicar no Acervo:** Transita o status para `published`, tornando o registro imutável na esteira.

### 22.5 Limitações e Escopo desta Etapa

1. **Ausência de Worker Assíncrono:** A publicação no frontend não aciona reindexação automática em tempo real por processo em background.
2. **Reindexação Manual via CLI:** A inclusão das respostas publicadas no banco vetorial (`public.document_chunks`) continua sendo realizada pela CLI operacional homologada:
   ```bash
   python scripts/reindex_curation_cli.py --execute
   ```
3. **Ausência de Status Archived:** Não há status `archived` nem recursos de exclusão, preservando a imutabilidade estrita definida na Migration 006.
