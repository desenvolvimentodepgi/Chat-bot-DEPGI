# Guia de Implementação: Etapa 1 — Banco de Dados e Autenticação

Este documento detalha o funcionamento técnico, o esquema de dados, as regras de segurança e o procedimento para deploy das migrações e configuração do Supabase para o **Bot Institucional EMSERH**.

---

## 1. Visão Geral da Arquitetura de Autenticação

- **Provedor de Identidade (IdP)**: Supabase Auth gerenciado para guarda segura de credenciais criptografadas e emissão de JWTs. A aplicação **nunca armazena ou manipula senhas diretamente**.
- **Perfis Corporativos**: Tabela `public.profiles` sincronizada automaticamente com `auth.users` através do trigger PostgreSQL `handle_new_user`.
- **Isolamento via RLS**: Todas as tabelas possuem Row Level Security (RLS) ativo. Usuários comuns leem apenas seu próprio perfil e não têm visibilidade sobre convites ou auditoria administrativa.
- **Domínio Institucional Obrigatório**: Apenas e-mails terminados estritamente em `@emserh.ma.gov.br` podem registrar contas.
- **Expiração Rígida de 24 Horas**: Links de confirmação de cadastro, recuperação de senha e convite de administrador expiram em 24 horas.

---

## 2. Passo a Passo para Configuração no Supabase

### 2.1 Configurações no Painel do Supabase
1. Acesse o console do seu projeto em [https://supabase.com](https://supabase.com).
2. Vá em **Authentication > Providers > Email**:
   - Ative **Enable Email Provider**;
   - Ative **Confirm Email** (para exigir confirmação antes do primeiro acesso);
   - Configure o **Mailer OTP/Link Expiry** para `86400` segundos (24 horas).
3. Vá em **Authentication > URL Configuration**:
   - Defina a **Site URL** para `http://localhost:3000` (ou domínio de homologação);
   - Em **Redirect URLs**, adicione as rotas de confirmação e redefinição de senha.
4. Em **Settings > API**, colete os valores de:
   - `Project URL` (`SUPABASE_URL`)
   - `anon public` key (`SUPABASE_ANON_KEY`)
   - `service_role` secret (`SUPABASE_SERVICE_ROLE_KEY` - **USO EXCLUSIVO DO BACKEND**)

---

### 2.2 Aplicação das Migrations SQL

No painel do Supabase, acesse o **SQL Editor** e execute os scripts na pasta [`backend/app/db/migrations/`](file:///c:/Users/alicio.souza/Documents/Chat-bot-DEPGI/backend/app/db/migrations):

1. **`001_create_profiles.sql`**:
   - Cria a tabela `public.profiles`;
   - Cria a função `public.is_admin()`;
   - Cria as políticas de Row Level Security (RLS);
   - Instala o trigger `handle_new_user()`.
2. **`002_create_admin_invites_and_audit.sql`**:
   - Cria a tabela `public.admin_invites` com validade de 24 horas;
   - Cria a tabela `public.admin_audit_logs` (imutável / append-only);
   - Habilita RLS restrito a administradores.
3. **`003_admin_guard_rules.sql`**:
   - Instala o trigger `check_last_admin_integrity()` que impede que o único administrador ativo seja desativado ou rebaixado.

---

### 2.3 Inicialização do Primeiro Administrador

O administrador inicial foi parametrizado formalmente como:
**`alicio.souza@emserh.ma.gov.br`**

> [!CAUTION]
> Nenhuma senha foi gerada ou escrita em nenhum arquivo de código, banco de dados ou documentação.

**Como ativar a conta do administrador inicial:**
1. **Opção A (Recomendada via Painel Supabase)**:
   - No Supabase, vá em **Authentication > Users** e clique em **Invite User** informando `alicio.souza@emserh.ma.gov.br`.
   - O administrador receberá um e-mail transacional e definirá sua senha pessoal através do link seguro.
   - O trigger `handle_new_user()` atribuirá automaticamente `role = 'admin'` e `status = 'active'`.
2. **Opção B (Via Auto-Cadastro)**:
   - Realize a chamada `POST /api/v1/auth/signup` com o e-mail `alicio.souza@emserh.ma.gov.br` e uma senha forte.
   - Confirme o e-mail em sua caixa postal institucional em até 24 horas.

---

## 3. Endpoints Disponíveis (Etapa 1)

| Método | Endpoint | Papel Mínimo | Descrição |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Público | Verificação de integridade da API |
| `POST` | `/api/v1/auth/signup` | Público | Cadastro com validação de `@emserh.ma.gov.br` |
| `POST` | `/api/v1/auth/login` | Público | Autenticação via Supabase e emissão de JWT |
| `POST` | `/api/v1/auth/recover-password` | Público | Disparo de link de recuperação (24h) |
| `GET` | `/api/v1/auth/me` | Autenticado | Leitura do próprio perfil |
| `PATCH` | `/api/v1/auth/me` | Autenticado | Atualização de dados pessoais (bloqueado para role) |
| `POST` | `/api/v1/admin/invites` | Admin | Envio de convite para novo administrador (24h) |
| `GET` | `/api/v1/admin/users` | Admin | Listagem paginada de colaboradores |
| `PATCH` | `/api/v1/admin/users/{id}/role` | Admin | Promoção ou rebaixamento de usuário |
| `PATCH` | `/api/v1/admin/users/{id}/status` | Admin | Ativação ou desativação de conta |
| `GET` | `/api/v1/admin/audit-logs` | Admin | Consulta de trilha de auditoria administrativa |

---

## 4. Dependências do Backend (`requirements.txt`)

As dependências da Etapa 1 são gerenciadas via `backend/requirements.txt`:
- `fastapi>=0.115.0`: Framework web assíncrono de alta performance;
- `uvicorn>=0.30.0`: Servidor ASGI para execução local e em produção;
- `pydantic>=2.8.0` e `pydantic-settings>=2.4.0`: Validação tipada de modelos e configurações;
- `email-validator>=2.0.0`: **Obrigatório** para o tipo `EmailStr` do Pydantic, viabilizando a validação sintática e de domínio institucional (`@emserh.ma.gov.br`);
- `pyjwt[crypto]>=2.8.0`: Decodificação e verificação criptográfica de tokens JWT;
- `httpx>=0.27.0` e `pytest>=8.0.0`: Cliente assíncrono para testes de integração e suíte de testes automatizados.

