# Walkthrough Consolidado — Bot Institucional EMSERH (`Chat-bot-DEPGI`)

Este documento consolida o histórico de evolução técnica, decisões arquiteturais e marcos de entrega registrados nas sessões de desenvolvimento do projeto no workspace `Chat-bot-DEPGI`.

---

## Etapa 1 — Autenticação, RBAC e Governança (Commits `4690385` a `6562960`)

- **Isolamento de Domínio Corporativo**: Validação estrita para e-mails `@emserh.ma.gov.br` no cadastro e fluxo de autenticação via Supabase.
- **Controle de Acesso Baseado em Papéis (RBAC)**: Separação entre usuários padrão (`user`) e administradores (`admin`), com acesso restrito às rotas de curadoria, convites e auditoria.
- **Convites e Proteção Administrativa**: Convites administrativos com expiração de 24h, proteção contra remoção/rebaixamento do último administrador ativo (`003_admin_guard_rules.sql`) e trilha de auditoria imutável no banco de dados.

---

## Etapa 2 — Motor RAG, Inventário Determinístico e Saídas Estruturadas (Commits `b2715c5` e `6f8f9d9`)

- **Provedor LLM e Saídas Estruturadas**: Adaptação do provedor Gemini (`backend/app/services/llm_provider.py`) com suporte a schemas estruturados e validação automatizada (`backend/tests/test_gemini_structured.py`).
- **Inventário Determinístico de Indicadores**: Implementação de consulta determinística para indicadores (`backend/app/services/indicator_inventory.py`), evitando omissões ou alucinações em listagens.
- **Atribuição Estrita e Recuperação Híbrida**: Refinamento da atribuição de fontes (`backend/app/services/attribution.py`), recuperação documental (`backend/app/services/retrieval.py`) com `comparison_evidences` para comparações conceituais e preservação da fonte documental mais relevante.
- **Reindexação da Esteira de Curadoria**: Pipeline de atualização e reindexação de respostas homologadas (`backend/app/services/curation_reindexer.py`).

---

## Etapa 3 — Interfaces Institucionais EMSERH e Esteira de Curadoria (Sessão Brain `f33c03c8-45fd-45fc-9d28-088f034ff01b` / Commit `a91eb6b`)

- **Tela de Login Institucional (`frontend/src/pages/LoginScreen.tsx` e `frontend/src/pages/login.css`)**:
  - Integração do layout institucional responsivo preservando classes, proporções, acessibilidade (`id`, `for`, `name="login"`, `name="password"` e alternância de visibilidade de senha) e assets oficiais (`emserh-logo.png`, `emserh-logo-transparent.png`, `emserh-mascote-acenando.png`).
- **Tela de Chat (`frontend/src/pages/ChatScreen.tsx` e `frontend/src/pages/chat.css`)**:
  - Reconstrução no padrão **Opção 8** com layout responsivo não esticado, indicador animado `"Pensando..."` durante consultas à API, modal pop-up para sinalização de respostas à curadoria e desduplicação de fontes documentais repetidas (`frontend/src/utils/sources.ts`).
- **Tela de Curadoria (`frontend/src/pages/CurationScreen.tsx` e `frontend/src/pages/curation.css`)**:
  - Fila administrativa restrita ao perfil `admin` para revisão, edição e homologação de respostas sinalizadas.
- **Validação Automatizada (Frontend)**:
  - **27 testes unitários aprovados em 5 suítes** no Vitest (`Login.test.tsx`, `AccessControl.test.tsx`, `ChatAttribution.test.tsx`, `Curation.test.tsx`, `Chat.test.tsx`).
  - Build de produção validado com sucesso (`tsc && vite build`).
