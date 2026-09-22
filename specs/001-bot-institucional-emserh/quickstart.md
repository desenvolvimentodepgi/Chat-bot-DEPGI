# Quickstart & Guia de Validação: Etapa 1 — Banco de Dados e Autenticação

**Feature**: `001-bot-institucional-emserh`  
**Date**: 2026-09-15  
**Objetivo**: Roteiro executável para validação dos fluxos de banco de dados, autenticação, controle de papéis (RBAC) e regras de segurança da Etapa 1.

---

## 1. Pré-requisitos e Configuração

1. **Variáveis de Ambiente**:
   Copie o arquivo [.env.example](file:///c:/Users/alicio.souza/Documents/Chat-bot-DEPGI/.env.example) para `.env` e preencha as variáveis de conexão com o projeto Supabase:
   ```dotenv
   SUPABASE_URL=https://<seu-projeto>.supabase.co
   SUPABASE_ANON_KEY=<sua-anon-key>
   SUPABASE_SERVICE_ROLE_KEY=<sua-service-role-key>
   ```

2. **Aplicação das Migrations no Supabase**:
   Execute os scripts SQL na ordem de versionamento através do SQL Editor do Supabase ou CLI:
   - `001_create_profiles.sql` (Criação de `public.profiles`, trigger de criação e RLS)
   - `002_create_admin_invites_and_audit.sql` (Tabelas `admin_invites`, `admin_audit_logs` e RLS)
   - `003_admin_guard_rules.sql` (Regra de integridade impedindo remoção do último administrador ativo)

---

## 2. Execução dos Testes Automatizados

Os testes automatizados foram projetados para rodar de forma isolada, sem dependência obrigatória de conexão ativa com a internet ou chaves secretas em produção:

```bash
cd backend
.venv\Scripts\Activate.ps1
python -m pytest tests/test_auth.py tests/test_rbac.py -v
```

### Resultados Esperados nos Testes:
- `test_signup_valid_domain_succeeds`: E-mail com `@emserh.ma.gov.br` aceito (HTTP 201).
- `test_signup_invalid_domain_fails`: E-mail `@gmail.com` rejeitado (HTTP 400 com erro descritivo).
- `test_unauthenticated_request_rejected`: Requisições sem cabeçalho `Authorization` retornam HTTP 401.
- `test_user_cannot_access_admin_routes`: Usuário com papel `user` tentando acessar `/admin/users` recebe HTTP 403.
- `test_admin_can_access_admin_routes`: Administrador autenticado recebe HTTP 200.
- `test_user_cannot_escalate_own_role`: Tentativa de alterar `role` próprio via PATCH é bloqueada pelo banco/API.
- `test_last_admin_deactivation_blocked`: Tentativa de desativar o único administrador ativo dispara exceção de integridade.

---

## 3. Roteiro de Validação Manual dos Fluxos

### 3.1 Fluxo de Cadastro e Validação de Domínio
1. **Cadastro Inválido (Domínio Externo)**:
   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/auth/signup \
     -H "Content-Type: application/json" \
     -d '{"email": "teste@gmail.com", "password": "SenhaForte123!", "nome": "Fulano", "setor": "RH", "cargo": "Analista"}'
   ```
   *Resultado Esperado*: `HTTP 400 Bad Request` com a mensagem `"Somente e-mails corporativos @emserh.ma.gov.br são autorizados."`

2. **Cadastro Válido (Domínio Institucional)**:
   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/auth/signup \
     -H "Content-Type: application/json" \
     -d '{"email": "servidor@emserh.ma.gov.br", "password": "SenhaForte123!", "nome": "Maria Silva", "setor": "DEPGI", "cargo": "Especialista"}'
   ```
   *Resultado Esperado*: `HTTP 201 Created`. E-mail de confirmação é despachado com link válido por 24 horas.

---

### 3.2 Fluxo de Autenticação e Consulta de Perfil Próprio
1. **Login de Colaborador**:
   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/auth/login \
     -H "Content-Type: application/json" \
     -d '{"email": "servidor@emserh.ma.gov.br", "password": "SenhaForte123!"}'
   ```
   *Resultado Esperado*: `HTTP 200 OK` contendo o `access_token` JWT.

2. **Consulta do Próprio Perfil (`/auth/me`)**:
   ```bash
   curl -X GET http://127.0.0.1:8000/api/v1/auth/me \
     -H "Authorization: Bearer <TOKEN_OBTIDO>"
   ```
   *Resultado Esperado*: `HTTP 200 OK` com os dados de Maria Silva, setor DEPGI e `role: "user"`.

---

### 3.3 Fluxo de Proteção RBAC e Convite Administrativo
1. **Tentativa de Acesso Admin por Usuário Comum**:
   ```bash
   curl -X GET http://127.0.0.1:8000/api/v1/admin/users \
     -H "Authorization: Bearer <TOKEN_USUARIO_COMUM>"
   ```
   *Resultado Esperado*: `HTTP 403 Forbidden` (`"Acesso restrito a administradores."`).

2. **Convite de Novo Administrador (Emitido por Admin Ativo)**:
   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/admin/invites \
     -H "Authorization: Bearer <TOKEN_ADMIN>" \
     -H "Content-Type: application/json" \
     -d '{"email": "novo.admin@emserh.ma.gov.br"}'
   ```
   *Resultado Esperado*: `HTTP 201 Created` contendo data de expiração exatamente calculada para `now() + 24 horas`.

---

### 3.4 Fluxo do Administrador Inicial (`alicio.souza@emserh.ma.gov.br`)
1. Realizar o cadastro de primeiro acesso com o e-mail `alicio.souza@emserh.ma.gov.br` através do Supabase Auth (via dashboard seguro ou formulário).
2. O trigger `handle_new_user()` identifica o e-mail do administrador inicial e atribui automaticamente `role: "admin"` e `status: "active"`.
3. Nenhuma senha pré-fixada reside no código, repositório ou banco. A senha é definida estritamente pelo próprio administrador através de link seguro.
