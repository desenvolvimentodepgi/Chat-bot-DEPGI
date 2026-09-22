# Migrations SQL - Supabase (PostgreSQL)

Este diretório contém os scripts de migração SQL versionados para o banco de dados Supabase do **Bot Institucional EMSERH**.

## Ordem de Aplicação

Execute os scripts na seguinte ordem no **SQL Editor** do painel do Supabase (ou via Supabase CLI):

1. **`001_create_profiles.sql`**:
   - Cria a tabela `public.profiles`;
   - Cria a função `public.is_admin()`;
   - Configura as políticas de Row Level Security (RLS);
   - Cria a função e trigger `handle_new_user()` que associa novos cadastros do `auth.users` ao perfil corporativo e concede papel de administrador ao e-mail `alicio.souza@emserh.ma.gov.br`.

2. **`002_create_admin_invites_and_audit.sql`**:
   - Cria a tabela `public.admin_invites` com expiração estrita de 24 horas;
   - Cria a tabela `public.admin_audit_logs` (trilha de auditoria append-only);
   - Habilita RLS restrito a administradores.

3. **`003_admin_guard_rules.sql`**:
   - Instala a regra de salvaguarda que impede a desativação ou rebaixamento do último administrador ativo da EMSERH.

4. **`004_create_documents_and_vectors.sql`**:
   - Habilita a extensão `pgvector`;
   - Cria a tabela `public.documents` para rastreamento de arquivos sincronizados do Google Drive;
   - Cria a tabela `public.document_chunks` com coluna `embedding vector(384)` para o modelo `intfloat/multilingual-e5-small`;
   - Cria índice HNSW (`vector_cosine_ops`) para busca vetorial de alta performance;
   - Cria a função RPC `public.match_documents(query_embedding, match_threshold, match_count)`;
   - Configura políticas RLS (leitura autorizada para usuários autenticados, escrita bloqueada para usuários comuns e exclusiva via service_role/admin).

5. **`005_fix_match_documents_security.sql`**:
   - Correção de segurança da RPC `match_documents` (SECURITY INVOKER e acesso restrito a `service_role`).

6. **`006_create_curation_queue.sql`**:
   - Cria a tabela `public.curation_queue` para a esteira de curadoria institucional (dúvidas sem evidência, conflitos normativos, falhas de IA e sinalizações voluntárias de respostas por colaboradores);
   - Colunas funcionais e de auditoria: `session_id`, `user_id` (relator), `user_comment`, `reviewer_notes`, `metadata`, `updated_at`;
   - Máquina de estados: `pending` (obrigatório na inserção) -> `approved` (compatibilidade temporária com o backend atual) -> `published` (imutável); ou `pending`/`approved` -> `rejected`;
   - Triggers de integridade: bloqueio de inserção direta com status diferente de `pending`, imutabilidade total após publicação (todas as 14 colunas funcionais/auditoria congeladas, exceto `updated_at`), e bloqueio irrestrito de exclusão física para preservação de auditoria institucional (proposta futura de arquivamento lógico);
   - RLS estrito: usuários comuns só inserem pendências próprias (`user_id = auth.uid()`, `escalation_reason = 'user_reported_incorrect'`), administradores têm SELECT e UPDATE restrito a itens não publicados (`status != 'published'`), e DELETE bloqueado por default deny e trigger.

7. **`007_harden_is_admin_security.sql`**:
   - Endurecimento de segurança da função `public.is_admin()`;
   - Fixação explícita de `search_path = pg_catalog, public, pg_temp` na assinatura exata da função (sem parâmetros), mitigando riscos de resolução insegura de objetos em funções `SECURITY DEFINER`;
   - Restrição de privilégios de execução (`REVOKE ALL FROM PUBLIC, anon; GRANT EXECUTE TO authenticated, service_role`).

---

## Status de Aplicação e Homologação

| Migration | Staging / Desenvolvimento | Produção | Documento de Homologação |
|---|---|---|---|
| `001_create_profiles.sql` | **Aplicada** | **Aplicada** | `docs/etapa-1-auth-banco.md` |
| `002_create_admin_invites_and_audit.sql` | **Aplicada** | **Aplicada** | `docs/etapa-1-auth-banco.md` |
| `003_admin_guard_rules.sql` | **Aplicada** | **Aplicada** | `docs/etapa-1-auth-banco.md` |
| `004_create_documents_and_vectors.sql` | **Aplicada** | **Pendente** | `scripts/verify_pgvector_schema.py` |
| `005_fix_match_documents_security.sql` | **Aplicada** | **Pendente** | `scripts/verify_pgvector_schema.py` |
| `006_create_curation_queue.sql` | **Aplicada e Validada** | **Pendente** | [`docs/runbooks/curation-staging-validation.md`](file:///c:/Users/alicio.souza/Documents/Chat-bot-DEPGI/docs/runbooks/curation-staging-validation.md) |
| `007_harden_is_admin_security.sql` | **Aplicada e Validada** | **Pendente** | [`docs/runbooks/curation-staging-validation.md`](file:///c:/Users/alicio.souza/Documents/Chat-bot-DEPGI/docs/runbooks/curation-staging-validation.md) |

---

> [!IMPORTANT]
> Nenhuma senha foi ou deve ser inserida nestes scripts. O administrador inicial é reconhecido unicamente pelo e-mail institucional e definirá sua senha no primeiro acesso através de link seguro.
>
> Para a documentação exaustiva das validações dinâmicas, máquina de estados, regras de imutabilidade e smoke tests das migrations 006 e 007, consulte o [Runbook de Homologação Staging](file:///c:/Users/alicio.souza/Documents/Chat-bot-DEPGI/docs/runbooks/curation-staging-validation.md).

