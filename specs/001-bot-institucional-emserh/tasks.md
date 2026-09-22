# Tasks: Etapa 1 — Banco de Dados e Autenticação

**Feature**: `001-bot-institucional-emserh`  
**Date**: 2026-09-15  
**Spec**: [specs/001-bot-institucional-emserh/spec.md](specs/001-bot-institucional-emserh/spec.md) | **Plan**: [specs/001-bot-institucional-emserh/plan.md](specs/001-bot-institucional-emserh/plan.md)

---

## Phase 1: Setup & Infraestrutura de Banco e Segurança

**Objetivo**: Estabelecer a infraestrutura de configurações, cliente Supabase, migrações SQL e modelagem de dados relacionais com isolamento via RLS.

- [X] T001 Configuração segura de variáveis de ambiente em backend/app/core/config.py
  - **Arquivos envolvidos**: `backend/app/core/config.py`, `.env.example`, `backend/requirements.txt`
  - **Pré-requisitos**: Etapa 0 concluída
  - **Implementação**: Criar classe `Settings` com `pydantic-settings` tipando `APP_ENV`, `APP_NAME`, `LOG_LEVEL`, `BACKEND_PORT`, `CORS_ORIGINS`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` e `EMSERH_EMAIL_DOMAIN` (default `"@emserh.ma.gov.br"`). Nenhuma credencial real hardcoded.
  - **Teste**: Teste unitário verificando leitura das variáveis com valores padrão e variáveis simuladas.
  - **Critério de aceite**: Configurações tipadas e validadas; zero segredos no código; fallback seguro.

- [X] T002 [P] Cliente Supabase desacoplado em backend/app/db/supabase_client.py
  - **Arquivos envolvidos**: `backend/app/db/supabase_client.py`, `backend/requirements.txt`
  - **Pré-requisitos**: T001
  - **Implementação**: Módulo cliente que inicializa a conexão com Supabase via injeção/fábrica (`get_supabase_client`, `get_supabase_admin_client`). Modo tolerante para testes unitários com variáveis vazias.
  - **Teste**: Teste de instanciação e injeção de dependência com cliente mockado.
  - **Critério de aceite**: Módulo singleton/dependência reutilizável sem travar inicialização em testes sem rede.

- [X] T003 [P] Estrutura de migrations SQL versionadas em backend/app/db/migrations/
  - **Arquivos envolvidos**: `backend/app/db/migrations/README.md`, `backend/app/db/migrations/001_create_profiles.sql`, `backend/app/db/migrations/002_create_admin_invites_and_audit.sql`, `backend/app/db/migrations/003_admin_guard_rules.sql`
  - **Pré-requisitos**: T001, T002
  - **Implementação**: Criar diretório e arquivos de migração numerados sequencialmente para execução no PostgreSQL do Supabase, contendo instruções claras de aplicação.
  - **Teste**: Validação sintática dos scripts SQL para PostgreSQL 15+.
  - **Critério de aceite**: Scripts SQL idempotentes (`IF NOT EXISTS`), versionados e documentados.

- [X] T004 Tabela de perfis e sincronização com Supabase Auth em backend/app/db/migrations/001_create_profiles.sql e backend/app/models/schemas.py
  - **Arquivos envolvidos**: `backend/app/db/migrations/001_create_profiles.sql`, `backend/app/models/schemas.py`
  - **Pré-requisitos**: T003
  - **Implementação**: DDL de `public.profiles` (`id` FK `auth.users(id)` ON DELETE CASCADE, `email` CHECK `LIKE '%@emserh.ma.gov.br'`, `nome`, `setor`, `cargo`, `role` enum `'user'|'admin'`, `status` enum `'active'|'pending'|'deactivated'`, timestamps). Trigger `handle_new_user()` associando `alicio.souza@emserh.ma.gov.br` como `admin` e demais como `user`. Schemas Pydantic `UserProfile` e `UpdateProfileRequest`.
  - **Teste**: Teste unitário dos schemas Pydantic de perfil.
  - **Critério de aceite**: DDL completo com constraints, trigger de criação automática e schemas com tipagem estrita.

- [X] T005 [P] Tabela de convites administrativos com expiração de 24h em backend/app/db/migrations/002_create_admin_invites_and_audit.sql e backend/app/models/schemas.py
  - **Arquivos envolvidos**: `backend/app/db/migrations/002_create_admin_invites_and_audit.sql`, `backend/app/models/schemas.py`
  - **Pré-requisitos**: T004
  - **Implementação**: DDL de `public.admin_invites` (`id`, `email`, `invited_by` FK `profiles(id)`, `token_hash`, `status`, `expires_at` default `now() + interval '24 hours'`, timestamps). Schemas Pydantic `AdminInviteRequest` e `AdminInviteResponse`.
  - **Teste**: Teste unitário de validação dos dados do convite e cálculo de expiração de 24 horas.
  - **Critério de aceite**: Tabela modelada com restrição `@emserh.ma.gov.br` e TTL de 24 horas.

- [X] T006 [P] Tabela de auditoria administrativa append-only em backend/app/db/migrations/002_create_admin_invites_and_audit.sql e backend/app/models/schemas.py
  - **Arquivos envolvidos**: `backend/app/db/migrations/002_create_admin_invites_and_audit.sql`, `backend/app/models/schemas.py`, `backend/app/services/admin_service.py`
  - **Pré-requisitos**: T005
  - **Implementação**: DDL de `public.admin_audit_logs` (`id`, `admin_id`, `action`, `target_user_id`, `details` JSONB, `ip_address`, `created_at`). Schema Pydantic `AuditLogEntry`. Serviço para inserção append-only de eventos de governança.
  - **Teste**: Teste unitário de montagem e validação do registro de log de auditoria.
  - **Critério de aceite**: Estrutura imutável para rastreamento de ações administrativas.

- [X] T007 Políticas RLS e regras de guarda do último administrador em backend/app/db/migrations/001_create_profiles.sql e 003_admin_guard_rules.sql
  - **Arquivos envolvidos**: `backend/app/db/migrations/001_create_profiles.sql`, `backend/app/db/migrations/002_create_admin_invites_and_audit.sql`, `backend/app/db/migrations/003_admin_guard_rules.sql`
  - **Pré-requisitos**: T004, T005, T006
  - **Implementação**: Função `public.is_admin()` SECURITY DEFINER. Políticas RLS para auto-leitura de perfis, bloqueio de auto-promoção de role, isolamento de convites/auditoria para admins e trigger `check_last_admin_integrity()` impedindo desativação do único admin ativo.
  - **Teste**: Verificação de sintaxe e cobertura das regras de RLS no PostgreSQL.
  - **Critério de aceite**: Usuário comum restrito a seu próprio registro; tabelas administrativas isoladas; último admin protegido contra remoção.

---

## Phase 2: Serviços de Domínio, Autenticação e RBAC

**Objetivo**: Implementar a lógica de negócios, validação criptográfica de tokens e endpoints da API REST.

- [X] T008 Validação rigorosa do domínio @emserh.ma.gov.br em backend/app/core/security.py e backend/app/models/schemas.py
  - **Arquivos envolvidos**: `backend/app/core/security.py`, `backend/app/models/schemas.py`
  - **Pré-requisitos**: T004
  - **Implementação**: Função utilitária `validate_emserh_email(email: str) -> bool` e validadores `@field_validator('email')` no Pydantic rejeitando qualquer e-mail que não termine estritamente com `@emserh.ma.gov.br`.
  - **Teste**: Teste unitário cobrindo e-mails válidos, e-mails públicos (`@gmail.com`, etc.), tentativas de injeção e normalização de maiúsculas/minúsculas.
  - **Critério de aceite**: 100% de e-mails fora de `@emserh.ma.gov.br` rejeitados com erro 400 amigável e explicativo.

- [X] T009 Validação de JWT e dependência de autenticação em backend/app/core/security.py
  - **Arquivos envolvidos**: `backend/app/core/security.py`, `backend/app/core/config.py`
  - **Pré-requisitos**: T001, T008
  - **Implementação**: Dependência FastAPI `get_current_user` com `OAuth2PasswordBearer` validando assinatura, expiração (`exp`), emissor e extraindo o `sub` (UUID do usuário) e dados de perfil do banco.
  - **Teste**: Teste com JWT válido, JWT expirado, JWT com assinatura corrompida e requisição sem cabeçalho Authorization (HTTP 401).
  - **Critério de aceite**: Tokens inválidos/expirados rejeitados com HTTP 401; tokens válidos injetam o usuário autenticado.

- [X] T010 Autorização de usuário comum e endpoints de perfil próprio em backend/app/api/v1/auth.py e backend/app/services/auth_service.py
  - **Arquivos envolvidos**: `backend/app/api/v1/auth.py`, `backend/app/services/auth_service.py`
  - **Pré-requisitos**: T009
  - **Implementação**: Endpoints `GET /api/v1/auth/me` e `PATCH /api/v1/auth/me`. Permite ao colaborador autenticado visualizar seu perfil e atualizar `nome`, `setor` e `cargo`, bloqueando expressamente alteração de `role` e `status`.
  - **Teste**: Teste de consulta e atualização de perfil garantindo que o usuário comum não altera seu perfil para admin.
  - **Critério de aceite**: Usuário comum visualiza apenas seus dados e não consegue elevar privilégios.

- [X] T011 Autorização de administrador e endpoints de gestão de usuários em backend/app/api/v1/admin.py e backend/app/services/admin_service.py
  - **Arquivos envolvidos**: `backend/app/api/v1/admin.py`, `backend/app/services/admin_service.py`, `backend/app/core/security.py`
  - **Pré-requisitos**: T009, T010
  - **Implementação**: Dependência `get_current_active_admin`. Endpoints `GET /api/v1/admin/users`, `PATCH /api/v1/admin/users/{user_id}/role` e `PATCH /api/v1/admin/users/{user_id}/status`. Bloqueio de rebaixamento ou desativação do último admin.
  - **Teste**: Teste de acesso com perfil `user` (retorna HTTP 403) vs perfil `admin` (retorna HTTP 200). Teste impedindo exclusão do último admin.
  - **Critério de aceite**: Rotas administrativas bloqueadas para usuários comuns; gestão de papéis e status funcional para administradores ativos.

- [X] T012 Fluxo de convite administrativo e registro em auditoria em backend/app/api/v1/admin.py e backend/app/services/admin_service.py
  - **Arquivos envolvidos**: `backend/app/api/v1/admin.py`, `backend/app/services/admin_service.py`
  - **Pré-requisitos**: T005, T006, T011
  - **Implementação**: Endpoint `POST /api/v1/admin/invites`. Valida `@emserh.ma.gov.br`, gera token temporário com expiração em 24h, insere em `admin_invites` e registra a ação em `admin_audit_logs`. Endpoint `GET /api/v1/admin/audit-logs` para consulta administrativa.
  - **Teste**: Teste de emissão de convite por admin, verificação da data de expiração (24h) e persistência na trilha de auditoria.
  - **Critério de aceite**: Convite emitido com validade de 24 horas e ação auditada.

- [X] T013 Endpoint de recuperação de senha com link temporário de 24h em backend/app/api/v1/auth.py e backend/app/services/auth_service.py
  - **Arquivos envolvidos**: `backend/app/api/v1/auth.py`, `backend/app/services/auth_service.py`
  - **Pré-requisitos**: T008, T010
  - **Implementação**: Endpoint `POST /api/v1/auth/recover-password`. Validação de e-mail `@emserh.ma.gov.br` e disparo de fluxo de recuperação do Supabase Auth com link temporário de 24 horas.
  - **Teste**: Teste de chamada com e-mail corporativo válido (retorna 200) e e-mail externo (retorna 400).
  - **Critério de aceite**: Recuperação segura com expiração de 24h sem vazamento de enumeração de usuários.

- [X] T014 Endpoint de cadastro com confirmação de e-mail e login em backend/app/api/v1/auth.py e backend/app/services/auth_service.py
  - **Arquivos envolvidos**: `backend/app/api/v1/auth.py`, `backend/app/services/auth_service.py`
  - **Pré-requisitos**: T008, T010
  - **Implementação**: Endpoint `POST /api/v1/auth/signup` registrando usuário com status `pending` e disparando confirmação de 24h. Endpoint `POST /api/v1/auth/login` validando e-mail confirmado e emitindo JWT com dados do perfil.
  - **Teste**: Teste de cadastro institucional, teste de tentativa de login antes de confirmar o e-mail e teste de login bem-sucedido.
  - **Critério de aceite**: Cadastro restrito a `@emserh.ma.gov.br`; login liberado após confirmação de e-mail.

---

## Phase 3: Validação, Testes Automatizados, Documentação e Segurança

**Objetivo**: Garantir cobertura de testes completa, documentação atualizada e auditoria final de segurança sem credenciais expostas.

- [X] T015 Testes unitários de validações, schemas e segurança em backend/tests/test_auth.py
  - **Arquivos envolvidos**: `backend/tests/test_auth.py`, `backend/tests/test_security.py`
  - **Pré-requisitos**: T008, T009, T010, T013, T014
  - **Implementação**: Testes unitários para regras de validação de domínio `@emserh.ma.gov.br`, decodificação de JWTs, schemas de entrada/saída e tratamento de erros de autenticação sem dependência de rede.
  - **Teste**: Executar `pytest backend/tests/test_auth.py backend/tests/test_security.py -v`.
  - **Critério de aceite**: 100% dos testes unitários aprovados.

- [X] T016 Testes de autorização e matriz RBAC em backend/tests/test_rbac.py
  - **Arquivos envolvidos**: `backend/tests/test_rbac.py`, `backend/tests/conftest.py`
  - **Pré-requisitos**: T010, T011, T012, T015
  - **Implementação**: Testes de matriz RBAC utilizando `dependency_overrides` simulando: Usuário Anônimo (401), Usuário Comum em rotas admin (403), Usuário Comum em `/auth/me` (200), Administrador em rotas admin (200) e bloqueio de desativação do último admin (400).
  - **Teste**: Executar `pytest backend/tests/test_rbac.py -v`.
  - **Critério de aceite**: Matriz RBAC 100% validada nos testes automatizados.

- [X] T017 Documentação técnica da Etapa 1 e guia de migrations em README.md e docs/etapa-1-auth-banco.md
  - **Arquivos envolvidos**: `README.md`, `docs/etapa-1-auth-banco.md`, `backend/app/db/migrations/README.md`
  - **Pré-requisitos**: T003, T015, T016
  - **Implementação**: Elaborar guia com a arquitetura de autenticação, instruções para rodar as migrations no console do Supabase, configuração de variáveis e execução dos testes de autenticação.
  - **Teste**: Verificação de clareza das instruções e conformidade dos links no markdown.
  - **Critério de aceite**: Documentação técnica atualizada e sem exposição de segredos.

- [X] T018 Verificação de segurança e auditoria de segredos em todo o repositório
  - **Arquivos envolvidos**: Todo o repositório, `.gitignore`, `.env.example`
  - **Pré-requisitos**: T001 a T017
  - **Implementação**: Varredura automatizada contra tokens, senhas ou credenciais no repositório. Verificação de integridade do administrador inicial `alicio.souza@emserh.ma.gov.br` (confirmação de que não há senha atribuída no código/migrations). Checagem de conformidade com os princípios da Constituição.
  - **Teste**: Executar scripts de busca por padrões de segredos e `git status`.
  - **Critério de aceite**: 0 credenciais reais expostas; conformidade plena com a Constituição; Etapa 1 concluída com sucesso.

---

## Dependencies & Execution Order

```mermaid
flowchart TD
    T001[T001: Configuração .env] --> T002[T002: Cliente Supabase]
    T001 --> T003[T003: Migrations SQL]
    T003 --> T004[T004: Tabela de Perfis]
    T004 --> T005[T005: Tabela de Convites]
    T005 --> T006[T006: Tabela de Auditoria]
    T004 & T005 & T006 --> T007[T007: Políticas RLS]
    T004 --> T008[T008: Validação Domínio @emserh]
    T001 & T008 --> T009[T009: Validação JWT]
    T009 --> T010[T010: Autorização Usuário Comum]
    T009 & T010 --> T011[T011: Autorização Administrador]
    T005 & T006 & T011 --> T012[T012: Convite Administrativo]
    T008 & T010 --> T013[T013: Recuperação de Senha]
    T008 & T010 --> T014[T014: Confirmação e Login]
    T008 & T009 & T010 & T013 & T014 --> T015[T015: Testes Unitários]
    T010 & T011 & T012 & T015 --> T016[T016: Testes de Autorização RBAC]
    T003 & T015 & T016 --> T017[T017: Documentação]
    T001 & T017 --> T018[T018: Verificação de Segurança]
```

---

## Parallel Opportunities

- **T002, T003, T005, T006**: Podem ser desenvolvidos em paralelo por atuarem em arquivos distintos (configuração de cliente, scripts de migração DDL e schemas).
- **T013 e T014**: Podem ser implementados em paralelo após a conclusão de T008 e T010 (fluxos de recuperação de senha e cadastro/confirmação).
- **T015 e T016**: Podem ter seus casos de teste expandidos em paralelo.

---

## MVP / Escopo Restrito

- A Etapa 1 foca **exclusivamente** em Banco de Dados e Autenticação (T001 a T018).
- Ficam estritamente postergados para etapas futuras: Google Drive, OCR, Embeddings, IA, Chat, Curadoria, Dashboard e WhatsApp.
