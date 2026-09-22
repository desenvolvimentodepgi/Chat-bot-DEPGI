# Technical Research: Etapa 1 — Banco de Dados e Autenticação

**Feature**: `001-bot-institucional-emserh`  
**Date**: 2026-09-15  
**Context**: Definição da arquitetura de autenticação, perfis de usuário, governança de acesso (RBAC) e persistência relacional com Supabase (PostgreSQL + Auth) para o Bot Institucional EMSERH.

---

## 1. Integração FastAPI + Supabase Auth

### Decisão
Utilizar o **Supabase Auth** como Provedor de Identidade (IdP) gerenciado e o **FastAPI** como orquestrador e validador de autorização das APIs.

### Rationale
- O Supabase Auth lida nativamente com hashing seguro de senhas (bcrypt/argon2), emissão de JWTs (JSON Web Tokens), links de confirmação e recuperação de senha.
- A aplicação Python não armazena nem manipula senhas diretamente, cumprindo rigorosamente o **Princípio III da Constituição**.
- No backend FastAPI, a validação de sessão ocorre por meio da verificação da assinatura e validade do JWT (via `supabase-py` ou biblioteca `PyJWT` utilizando o segredo JWT do projeto), garantindo que cada requisição autenticada carregue os dados do usuário autenticado no contexto de execução.

### Alternativas Consideradas
1. *Autenticação própria com FastAPI (OAuth2PasswordBearer + Passlib + JWT manual no PostgreSQL)*: Rejeitada pois exigiria gerenciar armazenamento de senhas, rotação de chaves e infraestrutura de e-mails de recuperação na aplicação, violando a regra de utilizar Supabase Auth.
2. *Supabase Auth exclusivamente no frontend sem validação no backend*: Rejeitada pois deixaria as APIs do backend desprotegidas e sem garantia de autorização de papéis (RBAC).

---

## 2. Modelagem de Perfis e Sincronização com `auth.users`

### Decisão
Criar a tabela `public.profiles` vinculada à tabela interna `auth.users(id)` com chave estrangeira `ON DELETE CASCADE`. A criação do perfil inicial será automatizada por uma **função de gatilho (Trigger)** em PostgreSQL que escuta inserções na tabela `auth.users`.

### Rationale
- Separa os metadados de autenticação (gerenciados pelo Supabase no schema `auth`) dos dados de negócio corporativos da EMSERH (schema `public`).
- O trigger `on_auth_user_created` captura metadados enviados no cadastro (`raw_user_meta_data`: nome, setor, cargo) e cria a linha em `public.profiles` imediatamente em uma transação atômica.
- Campos armazenados no perfil: `id` (UUID referenciando `auth.users.id`), `email`, `nome`, `setor`, `cargo`, `role` (`user` ou `admin`), `status` (`active`, `pending`, `deactivated`), `created_at` e `updated_at`.

### Alternativas Consideradas
1. *Inserção do perfil via API do backend após o signup*: Rejeitada por risco de inconsistência (se a chamada de banco falhar após o signup no Auth, o usuário ficaria sem perfil).
2. *Manter dados de setor e cargo apenas no JWT user_metadata*: Rejeitada porque impede consultas relacionais, auditoria e consultas administrativas sobre a base de servidores.

---

## 3. Validação Rigorosa do Domínio `@emserh.ma.gov.br`

### Decisão
Implementar validação em múltiplas camadas (defesa em profundidade):
1. **Camada de Aplicação (FastAPI / Pydantic)**: Validador de modelo no endpoint de cadastro (`POST /api/v1/auth/signup`) que rejeita qualquer e-mail cujo sufixo não seja exatamente `@emserh.ma.gov.br`, retornando erro HTTP 400 descritivo.
2. **Camada de Banco de Dados (PostgreSQL / Constraint)**: `CHECK (email LIKE '%@emserh.ma.gov.br')` na tabela `public.profiles` e validação no gatilho de criação de usuário.
3. **Configuração no Supabase Auth**: Configuração de domínio permitido nas configurações de autenticação do projeto Supabase.

### Rationale
- Garante que mesmo em caso de falha de validação em uma camada, as outras impeçam o registro ou persistência de contas não autorizadas.

---

## 4. Expiração de Links Temporários em 24 Horas

### Decisão
- Configurar o tempo de vida (TTL) dos links de e-mail no Supabase Auth para 86.400 segundos (24 horas).
- Para a tabela de convites administrativos (`public.admin_invites`), definir a coluna `expires_at TIMESTAMP WITH TIME ZONE DEFAULT (now() + interval '24 hours')`.

### Rationale
- Cumpre a exigência explícita da Constituição (Princípio III e Regra 33) de expiração estrita de 24 horas para confirmação, recuperação e convites.

---

## 5. Inicialização do Administrador Inicial sem Exposição de Segredos

### Decisão
- O administrador inicial designado é `alicio.souza@emserh.ma.gov.br`.
- Nenhuma senha será inserida em scripts de migração, código ou variáveis de ambiente.
- Uma migração SQL registrará uma diretriz inicial: caso o usuário `alicio.souza@emserh.ma.gov.br` seja registrado via Supabase Auth, o trigger atribuirá automaticamente `role = 'admin'` e `status = 'active'`.
- O administrador inicial definirá sua senha por meio de fluxo seguro de primeiro acesso (link transacional enviado para sua caixa corporativa) ou convite via Supabase Dashboard.

### Rationale
- Mantém conformidade absoluta com o **Princípio VII (Isolamento de Credenciais e Segredos)**, sem senhas hardcoded em nenhum arquivo.

---

## 6. Governança RBAC e Políticas Row Level Security (RLS)

### Decisão
Habilitar **Row Level Security (RLS)** em todas as tabelas públicas do schema:
- Criar a função auxiliar `public.is_admin()` com `SECURITY DEFINER`:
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
  $$ LANGUAGE plpgsql SECURITY DEFINER;
  ```
- **Políticas para `public.profiles`**:
  - `profiles_select_own`: Usuário autenticado pode ler apenas seu próprio perfil (`id = auth.uid()`), OU administradores podem ler todos os perfis (`is_admin() = true`).
  - `profiles_update_own`: Usuário autenticado pode atualizar apenas seus dados cadastrais (nome, setor, cargo), com restrição estrita impedindo alteração da coluna `role` ou `status`.
  - `profiles_admin_manage`: Apenas administradores ativos podem alterar o `role` ou `status` de usuários.
- **Políticas para `public.admin_invites` e `public.admin_audit_logs`**:
  - Restritas exclusivamente a usuários onde `is_admin() = true`. Usuários comuns não possuem privilégio de leitura nem escrita.

### Rationale
- A segurança é garantida na raiz do banco de dados (PostgreSQL), impedindo qualquer vazamento de dados mesmo se a camada de API sofrer uma falha de lógica.

---

## 7. Estrutura de Auditoria de Ações Administrativas

### Decisão
Criar a tabela `public.admin_audit_logs` para registrar todas as ações sensíveis realizadas por administradores:
- Campos: `id`, `admin_id`, `action` (`invite_admin`, `deactivate_admin`, `change_role`, `activate_user`), `target_user_id`, `details` (JSONB com valores anteriores e novos), `ip_address`, `created_at`.
- Registros nessa tabela são estritamente append-only (sem permissão de `UPDATE` ou `DELETE` para nenhuma role).

### Rationale
- Atende ao item 6 do escopo da Etapa 1 e às exigências de conformidade pública e LGPD.

---

## 8. Estratégia de Testes Automatizados Desacoplados

### Decisão
- Utilizar o mecanismo de **Dependency Injection** do FastAPI (`Depends()`) para os métodos `get_current_user` e `get_current_active_admin`.
- Nos testes com `pytest`:
  - Utilizar a fixture `app.dependency_overrides` para injetar contextos autenticados simulados (usuário comum vs administrador) sem necessidade de bater no Supabase real ou de credenciais externas.
  - Testar a validação de JWTs reais e malformados usando gerador de tokens temporários com chave RSA/HMAC de teste.
  - Testar validações de domínio corporativo (`@emserh.ma.gov.br` vs outros domínios) com 100% de cobertura.

### Rationale
- Garante testes rápidos, confiáveis, determinísticos e independentes de conexão de rede ou cotas de provedores de nuvem.
