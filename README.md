# Bot Institucional EMSERH

> **Status do Projeto**: Em homologação / Etapa 1 (Banco de Dados e Autenticação).

## 1. Objetivo do Projeto

O **Bot Institucional EMSERH** é um assistente interno de inteligência artificial voltado a responder dúvidas dos colaboradores sobre normas, procedimentos e documentos institucionais da Empresa Maranhense de Serviços Hospitalares (EMSERH).

Suas diretrizes fundamentais (definidas na constituição do projeto) estabelecem:
- Respostas estritamente em português do Brasil (pt-BR);
- Base fundamentada exclusivamente em documentos oficiais ativos de pastas autorizadas do Google Drive e respostas homologadas pela administração;
- Citação obrigatória de fontes (documento, página, link do Google Drive);
- Proibição absoluta de alucinações e de envio de arquivos físicos/binários ao usuário;
- Acesso restrito a e-mails corporativos `@emserh.ma.gov.br` e isolamento de privilégios (RBAC).

---

## 2. Configuração de Variáveis de Ambiente

O projeto utiliza um arquivo modelo de variáveis de ambiente chamado `.env.example`.

### Instruções:
1. Copie o arquivo `.env.example` para `.env`:
   ```bash
   # No Windows (PowerShell):
   Copy-Item .env.example .env

   # No Linux/macOS:
   cp .env.example .env
   ```

2. Preencha as variáveis de conexão com o Supabase:
   ```dotenv
   SUPABASE_URL=https://<seu-projeto>.supabase.co
   SUPABASE_ANON_KEY=<sua-anon-key>
   SUPABASE_SERVICE_ROLE_KEY=<sua-service-role-key>
   SUPABASE_JWT_SECRET=<seu-jwt-secret>
   ```

> [!CAUTION]
> **SEGURANÇA**:
> 1. O arquivo `.env` **NUNCA** deve ser versionado ou enviado ao Git.
> 2. A chave `SUPABASE_SERVICE_ROLE_KEY` tem privilégios totais e **NUNCA deve ser inserida no frontend**. Ela é de uso exclusivo do backend para rotas administrativas.
> 3. Nenhuma credencial real ou senha deve ser colocada no repositório.

---

## 3. Configuração do Supabase e Migrations SQL

### 3.1 Aplicar Migrations no Banco de Dados
Acesse o **SQL Editor** no painel do Supabase e execute os scripts localizados em [`backend/app/db/migrations/`](backend/app/db/migrations):
1. `001_create_profiles.sql`: Criação da tabela de perfis, RLS e trigger de sincronização com o Supabase Auth.
2. `002_create_admin_invites_and_audit.sql`: Tabelas de convites administrativos (com expiração de 24h) e logs de auditoria imutáveis.
3. `003_admin_guard_rules.sql`: Regra de integridade que impede a desativação ou rebaixamento do último administrador ativo da instituição.

### 3.2 Inicialização do Primeiro Administrador
O administrador inicial designado é:
**`alicio.souza@emserh.ma.gov.br`**

- **Como ativar com segurança**: No painel do Supabase, envie um convite para esse e-mail em **Authentication > Users > Invite User**, ou realize o auto-cadastro via `POST /api/v1/auth/signup`.
- **Criação de senha**: O administrador definirá sua senha pessoal através do link seguro de ativação enviado para sua caixa postal institucional.
- O trigger `handle_new_user()` atribuirá automaticamente `role = 'admin'` e `status = 'active'` para este e-mail. Nenhuma senha existe ou foi registrada no código.

---

## 4. Execução em Desenvolvimento (Local com Python)

### Pré-requisitos:
- Python 3.12+ (ou 3.13) instalado

### 4.1 Instalação das dependências:
A partir da raiz do projeto:
```bash
# 1. Entrar na pasta backend:
cd backend

# 2. Criar e ativar o ambiente virtual:
python -m venv .venv
# No Windows (PowerShell):
.venv\Scripts\Activate.ps1
# No Linux/macOS:
source .venv/bin/activate

# 3. Instalar as dependências:
pip install -r requirements.txt
```

> [!NOTE]
> O arquivo `requirements.txt` já inclui `email-validator>=2.0.0`, dependência obrigatória utilizada pelos schemas Pydantic (`EmailStr`) para validação estrita do domínio `@emserh.ma.gov.br`.

### 4.2 Executar testes automatizados (100% isolados de segredos reais):
Estando dentro da pasta `backend`:
```bash
python -m pytest tests/ -v
```

### 4.3 Iniciar o backend localmente:
```bash
# Estando dentro da pasta backend:
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 4.4 Endpoints Principais:
- **Health Check**: [http://localhost:8000/health](http://localhost:8000/health)
- **Documentação Swagger**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **Cadastro**: `POST /api/v1/auth/signup` (restrito a `@emserh.ma.gov.br`)
- **Login**: `POST /api/v1/auth/login`
- **Recuperação de Senha (24h)**: `POST /api/v1/auth/recover-password`
- **Perfil Próprio**: `GET /api/v1/auth/me`
- **Convite Admin (24h)**: `POST /api/v1/admin/invites` (apenas admin ativo)
- **Auditoria**: `GET /api/v1/admin/audit-logs` (apenas admin ativo)

### 4.5 Parar o servidor e voltar à raiz:
- **Encerrar**: Pressione `Ctrl + C` no terminal.
- **Voltar à raiz**: `cd ..`.

---

## 5. Governança e Especificações

- **Constituição do Projeto**: [.specify/memory/constitution.md](.specify/memory/constitution.md)
- **Especificação Funcional**: [specs/001-bot-institucional-emserh/spec.md](specs/001-bot-institucional-emserh/spec.md)
- **Plano Técnico da Etapa 1**: [specs/001-bot-institucional-emserh/plan.md](specs/001-bot-institucional-emserh/plan.md)
- **Tarefas da Etapa 1**: [specs/001-bot-institucional-emserh/tasks.md](specs/001-bot-institucional-emserh/tasks.md)
- **Guia Detalhado da Etapa 1**: [docs/etapa-1-auth-banco.md](docs/etapa-1-auth-banco.md)
