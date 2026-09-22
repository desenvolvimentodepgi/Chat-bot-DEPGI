# Implementation Plan: Etapa 1 — Banco de Dados e Autenticação

**Branch**: `001-bot-institucional-emserh` | **Date**: 2026-09-15 | **Spec**: [specs/001-bot-institucional-emserh/spec.md](specs/001-bot-institucional-emserh/spec.md)

**Input**: Planejamento técnico restrito à Etapa 1 — Banco de Dados e Autenticação, contemplando Supabase Auth, modelo de perfis, RBAC, restrição de domínio `@emserh.ma.gov.br`, inicialização segura do administrador inicial e auditoria.

---

## Summary

Esta etapa estabelece a camada fundamental de segurança, controle de acesso e persistência relacional do **Bot Institucional EMSERH**. 
Adotaremos o **Supabase Auth** como provedor de identidade desacoplado, sem armazenamento direto de senhas na aplicação, associado à tabela `public.profiles` no PostgreSQL com isolamento via **Row Level Security (RLS)**. O backend FastAPI atuará como autorizador de endpoints, validando JWTs, filtrando estritamente e-mails do domínio institucional `@emserh.ma.gov.br`, aplicando políticas de expiração de 24 horas para tokens de convite e recuperação, e viabilizando a inicialização do administrador `alicio.souza@emserh.ma.gov.br` sem nenhuma senha hardcoded no código ou repositório.

---

## Technical Context

**Language/Version**: Python 3.12+ (executado localmente em Python 3.13)  
**Primary Dependencies**: FastAPI (v0.115+), Uvicorn, Pydantic v2, Pydantic-Settings, PyJWT / Supabase-py, pytest, httpx  
**Storage**: Supabase Remoto (PostgreSQL 15+ com Row Level Security e Supabase Auth)  
**Testing**: pytest + httpx (TestClient com injeção de dependências para testes isolados de RBAC e autenticação sem credenciais de produção)  
**Target Platform**: Containers Docker (Linux) e execução de desenvolvimento local no Windows  
**Project Type**: Web Service REST API (Backend estruturado em camadas)  
**Performance Goals**: Latência < 100ms para validação de JWT e autorização de endpoints; < 300ms para criação de perfil  
**Constraints**:
- Zero senhas trafegadas ou armazenadas pela base da aplicação (Supabase Auth nativo);
- E-mails restritos estritamente ao domínio `@emserh.ma.gov.br`;
- Expiração rígida de 24 horas para convites, confirmação e recuperação;
- Isolamento total: usuário comum não vê dados de terceiros nem tabelas administrativas;
- YAGNI estrito: não implementar ainda Google Drive, RAG, embeddings, IA, chat, curadoria, dashboard ou WhatsApp.  
**Scale/Scope**: Etapa 1 restrita a autenticação, perfis e governança administrativa (100% desacoplada dos módulos posteriores).

---

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Princípio Constitucional | Requisito da Constituição | Status no Design da Etapa 1 |
| :--- | :--- | :--- |
| **I. Groundedness / Respostas Baseadas em Evidências** | Proibição de alucinação e escopo restrito a fontes autorizadas | **Aprovado (N/A)**: Chat e geração de respostas não estão no escopo da Etapa 1. |
| **II. Rastreabilidade de Fontes** | Não envio de arquivos físicos, apenas links do Drive | **Aprovado (N/A)**: Integração com arquivos fora de escopo. |
| **III. Autenticação, RBAC e Privacidade** | Supabase Auth, `@emserh.ma.gov.br`, 24h para links, sem acesso de admin a conversas privadas | **Aprovado**: Pilares centrais da Etapa 1 atendidos via RLS, validação Pydantic, triggers e tokens de 24h. |
| **IV. Ingestão Incremental Resiliente** | Sincronização Google Drive e OCR | **Aprovado (N/A)**: Fora de escopo da Etapa 1. |
| **V. Modularidade e Provedores** | Backend Python em Docker, separação de componentes, Supabase Postgres | **Aprovado**: Camadas `api/`, `services/`, `models/`, `db/` isoladas, migrations versionadas. |
| **VI. Curadoria Administrativa** | Taxonomia e ciclo de respostas | **Aprovado (N/A)**: Fora de escopo da Etapa 1. |
| **VII. Isolamento de Credenciais** | Zero senhas ou chaves no Git; admin inicial sem senha exposta | **Aprovado**: `.gitignore` ativo, `.env.example` sem segredos, admin inicial definido via trigger seguro sem senha. |

*Resultado do Gate*: **PASS (100% de conformidade constitucional)**.

---

## Project Structure

### Documentation (this feature)

```text
specs/001-bot-institucional-emserh/
├── spec.md                  # Especificação funcional completa
├── plan.md                  # Este plano técnico (/speckit-plan)
├── research.md              # Decisões de arquitetura e segurança (Fase 0)
├── data-model.md            # Entidades, migrations SQL e RLS (Fase 1)
├── quickstart.md            # Roteiro de validação ponta a ponta (Fase 1)
├── checklists/
│   └── requirements.md      # Checklist de qualidade dos requisitos
└── contracts/
    └── auth-api.yaml        # Contrato OpenAPI dos endpoints de Auth & RBAC
```

### Source Code Layout (Etapa 1 Target)

```text
backend/
├── app/
│   ├── __init__.py
│   ├── main.py                      # Ponto de entrada FastAPI e registro de rotas
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py                # Configurações com Pydantic Settings (.env)
│   │   └── security.py              # Validação de JWT, hash e dependências de segurança
│   ├── api/
│   │   ├── __init__.py
│   │   └── v1/
│   │       ├── __init__.py
│   │       ├── auth.py              # Endpoints: signup, login, recover, me
│   │       └── admin.py             # Endpoints: invites, users, role/status, audit-logs
│   ├── models/
│   │   ├── __init__.py
│   │   └── schemas.py               # Schemas Pydantic de entrada e saída
│   ├── services/
│   │   ├── __init__.py
│   │   ├── auth_service.py          # Regras de negócio de autenticação e perfil
│   │   └── admin_service.py         # Regras de governança administrativa e auditoria
│   └── db/
│       ├── __init__.py
│       ├── supabase_client.py       # Conexão desacoplada com o Supabase
│       └── migrations/              # Scripts SQL versionados para o Supabase
│           ├── 001_create_profiles.sql
│           ├── 002_create_admin_invites_and_audit.sql
│           └── 003_admin_guard_rules.sql
├── tests/
│   ├── __init__.py
│   ├── test_health.py               # Teste de integridade (Etapa 0)
│   ├── test_auth.py                 # Testes de cadastro, login, domínio e validação
│   └── test_rbac.py                 # Testes de permissões (user vs admin e RLS)
├── Dockerfile
└── requirements.txt
```

---

## Fluxos Operacionais Detalhados

### 1. Fluxo de Cadastro de Usuário
1. O usuário envia `nome`, `email`, `password`, `setor` e `cargo` para `POST /api/v1/auth/signup`.
2. O validador Pydantic bloqueia imediatamente e-mails que não terminem com `@emserh.ma.gov.br` (retornando HTTP 400).
3. O backend invoca o método de cadastro do Supabase Auth repassando os metadados cadastrais.
4. O Supabase Auth cria o registro na tabela `auth.users` e dispara o gatilho PostgreSQL `on_auth_user_created`.
5. A função `handle_new_user()` cria a linha correspondente em `public.profiles` com `status = 'pending'` (ou `active` se confirmação estiver desabilitada) e `role = 'user'`.
6. Um e-mail com link de confirmação de 24 horas é enviado para o colaborador.

### 2. Fluxo de Login
1. O usuário envia `email` e `password` para `POST /api/v1/auth/login`.
2. O Supabase Auth valida as credenciais criptografadas.
3. Se a conta for válida e o e-mail confirmado, o Supabase emite um JWT de acesso contendo o `sub` (UUID do usuário).
4. O backend recupera os dados de `public.profiles` e retorna o token juntamente com os dados do perfil (incluindo se o colaborador é `user` ou `admin`).

### 3. Fluxo de Recuperação de Senha
1. O usuário submete seu e-mail corporativo em `POST /api/v1/auth/recover-password`.
2. O sistema aciona o Supabase Auth para emitir link com hash temporário cuja validade no servidor é de 24 horas.
3. O usuário recebe o e-mail institucional, clica no link e submete a nova senha, que é redefinida sem nunca ter sido conhecida pela aplicação.

### 4. Fluxo de Convite e Gestão de Administradores
1. Um administrador ativo autenticado envia `POST /api/v1/admin/invites` com o e-mail do futuro admin (`@emserh.ma.gov.br`).
2. A dependência `get_current_active_admin` valida o JWT e confirma que o requisitante tem `role = 'admin'` e `status = 'active'`.
3. O convite é registrado em `public.admin_invites` com token criptográfico e `expires_at = now() + 24 hours`.
4. Uma entrada imutável é gravada em `public.admin_audit_logs` com os dados da operação.
5. Quando o novo administrador ativa seu cadastro, o sistema o promove a `role = 'admin'`.

### 5. Fluxo do Administrador Inicial (`alicio.souza@emserh.ma.gov.br`)
1. O administrador inicial é cadastrado via Supabase Auth ou auto-cadastro seguro com o e-mail oficial `alicio.souza@emserh.ma.gov.br`.
2. A função do trigger `handle_new_user()` verifica se o e-mail corresponde a `alicio.souza@emserh.ma.gov.br` e atribui automaticamente `role = 'admin'` e `status = 'active'`.
3. Nenhuma senha pré-estabelecida ou default é fixada no código. A senha é definida por link transacional seguro enviado à sua caixa corporativa ou definida pelo administrador no primeiro acesso.

---

## Estratégia de Testes Automatizados

1. **Testes de Validação de Domínio (Unitários)**:
   - Casos válidos: `nome.sobrenome@emserh.ma.gov.br`, `usuario@emserh.ma.gov.br`.
   - Casos inválidos: `usuario@gmail.com`, `usuario@emserh.com.br`, `usuario@ma.gov.br` (retornam HTTP 400).
2. **Testes de Autenticação e JWT (Integração sem nuvem)**:
   - Emissão de tokens JWT de teste com chave mock para simular cenários de token expirado, token adulterado e token válido.
   - Verificação do endpoint `GET /api/v1/auth/me` retornando o perfil correto do usuário autenticado.
3. **Testes de RBAC e Autorização (Matriz de Permissões)**:
   - Usuário `user` tentando acessar `/api/v1/admin/users` recebe HTTP 403.
   - Usuário `admin` acessando `/api/v1/admin/users` recebe HTTP 200.
   - Usuário `user` tentando atualizar seu próprio `role` para `admin` via PATCH tem a operação negada.
4. **Testes de Integridade Administrativa**:
   - Tentativa de desativar o último administrador ativo deve falhar com erro 400 / exceção de integridade.

---

## Critérios de Aceite da Etapa 1

- [ ] Arquivo de migração `001_create_profiles.sql` cria `public.profiles`, trigger de criação automática e políticas RLS;
- [ ] Arquivo de migração `002_create_admin_invites_and_audit.sql` cria `admin_invites`, `admin_audit_logs` e políticas RLS;
- [ ] Arquivo de migração `003_admin_guard_rules.sql` protege a integridade do último administrador ativo;
- [ ] Endpoints `/auth/signup`, `/auth/login`, `/auth/recover-password` e `/auth/me` funcionam de acordo com o contrato OpenAPI;
- [ ] Apenas e-mails terminados em `@emserh.ma.gov.br` têm permissão de cadastro;
- [ ] Usuários comuns não conseguem acessar rotas nem tabelas administrativas (HTTP 403);
- [ ] Administrador inicial `alicio.souza@emserh.ma.gov.br` recebe privilégio de admin sem nenhuma senha no código;
- [ ] Convites e links temporários possuem validade estrita de 24 horas;
- [ ] Todas as ações de governança de administradores são registradas na tabela de auditoria;
- [ ] Testes automatizados executam e passam 100% sem exigir credenciais secretas reais em produção.

---

## Riscos e Pendências

1. **Dependência do Projeto Remoto Supabase**: Para a execução real ponta a ponta em homologação, o desenvolvedor/administrador precisará aplicar as 3 migrations no console do Supabase e configurar `SUPABASE_URL`, `SUPABASE_ANON_KEY` e `SUPABASE_SERVICE_ROLE_KEY` no `.env` local.
2. **Configuração de SMTP/Resend no Supabase**: A entrega real dos e-mails de confirmação e recuperação de senha requer a configuração do provedor de e-mail (Resend) dentro do painel do Supabase Auth (Auth Settings > SMTP / Email Provider).
3. **Aderência ao Escopo**: Conforme determinado, a implementação de código só iniciará após aprovação deste plano. Módulos de arquivos, Google Drive, RAG, IA e Chat permanecem intocados.

---

## Complexity Tracking

*Nenhuma violação identificada. O design utiliza os recursos nativos do Supabase Auth e PostgreSQL RLS, minimizando código customizado de segurança e eliminando pontos de falha.*
