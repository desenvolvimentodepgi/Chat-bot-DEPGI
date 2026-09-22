# Relatório Arquitetural: Reindexação Assíncrona de Respostas Homologadas na Curadoria

> **Status:** FASE 1 — INSPEÇÃO E PROPOSTA TÉCNICA (Nenhum código ou banco alterado)  
> **Data de Elaboração:** 21/09/2026  
> **Ambiente Alvo:** Chat-bot-DEPGI (EMSERH)  
> **Documento Oficial de Referência:** `docs/architecture/curation-reindexing-design.md`  

---

## 1. Objetivo

Definir a arquitetura técnica, o contrato de dados, a estratégia de governança, o isolamento operacional e os mecanismos de idempotência e tolerância a falhas para a **reindexação assíncrona no pipeline de RAG das respostas validadas e publicadas pela equipe de curadoria institucional**.

O propósito central é fechar o ciclo de retroalimentação de conhecimento da EMSERH:
1. Dúvidas não respondidas ou incorretas são curadas por administradores;
2. Uma resposta institucional homologada é aprovada e publicada;
3. Um processo assíncrono converte essa resposta em fragmento vetorial (`public.document_chunks`);
4. As próximas consultas dos colaboradores via `/api/v1/chat/query` passam a recuperar essa resposta com alta similaridade semântica e citações auditáveis;
5. Toda a operação ocorre **sem degradação de CPU para os usuários do chat**, **sem risco de duplicidade de chunks** e **sem violar as travas de imutabilidade probatória da migration 006**.

---

## 2. Estado Atual

A inspeção técnica detalhada da base de código e dos schemas do banco revelou o seguinte cenário:

### 2.1 Fatos Confirmados

1. **Estrutura e Governança da Curadoria (`public.curation_queue`):**
   - *Arquivo consultado:* `backend/app/db/migrations/006_create_curation_queue.sql`.
   - A tabela armazena 17 colunas: `id`, `session_id`, `user_id`, `user_question`, `user_comment`, `generated_answer`, `status`, `escalation_reason`, `retrieved_sources`, `metadata`, `validated_answer`, `reviewer_id`, `reviewer_notes`, `reviewed_at`, `created_at`, `updated_at`, `published_at`.
   - **Imutabilidade Estrita em Publicação:** O trigger `trg_curation_queue_immutability` bloqueia qualquer alteração em **todas as 14 colunas funcionais e de auditoria** quando `OLD.status = 'published'` (apenas `updated_at` pode ser atualizado pelo trigger `trg_curation_queue_updated_at`).
   - **Bloqueio Total de DELETE:** O trigger `trg_prevent_curation_deletion` bloqueia incondicionalmente qualquer exclusão física (`P0001`).
   - **Campos de Reindexação:** **Não existem** colunas de controle de reindexação em `public.curation_queue` (ausência de `reindexed_at`, `indexed_at`, `embedding_status`, `document_chunk_id` ou `embedding_error`).

2. **Estrutura de Vetores e Chunks (`public.document_chunks` e `public.documents`):**
   - *Arquivo consultado:* `backend/app/db/migrations/004_create_documents_and_vectors.sql`.
   - `public.document_chunks` possui as colunas: `id` (UUID PK), `document_id` (UUID NOT NULL REFERENCES `public.documents(id)` ON DELETE CASCADE), `chunk_index` (INT NOT NULL), `content` (TEXT NOT NULL), `page_number` (INT), `slide_number` (INT), `sheet_name` (VARCHAR(255)), `method` (VARCHAR(50) DEFAULT 'native'), `confidence` (FLOAT), `embedding` (`vector(384)`), `embedding_model` (VARCHAR(100) DEFAULT 'intfloat/multilingual-e5-small'), `created_at` (TIMESTAMPTZ).
   - Índice vetorial: HNSW com métrica de cosseno (`CREATE INDEX idx_document_chunks_embedding ON public.document_chunks USING hnsw (embedding vector_cosine_ops)`).
   - A tabela `public.documents` possui chave única em `file_id` (VARCHAR(255) NOT NULL UNIQUE), além de `name`, `mime_type`, `folder_path`, `web_view_link`, `status` ('active', 'pending_review', 'deprecated', 'deleted') e `total_chunks`.

3. **Mecanismo de Recuperação Vetorial (`match_documents`):**
   - *Arquivos consultados:* `backend/app/db/migrations/004_create_documents_and_vectors.sql` e `backend/app/db/migrations/005_fix_match_documents_security.sql`.
   - Assinatura: `public.match_documents(query_embedding vector(384), match_threshold float DEFAULT 0.5, match_count int DEFAULT 5)`.
   - Propriedades de segurança: `SECURITY INVOKER`, `search_path = pg_catalog, public, pg_temp`, execução concedida exclusivamente à role `service_role`.
   - **Dependência Estrutural Crítica:** A query da função realiza um `INNER JOIN` obrigatório com `public.documents`:
     ```sql
     FROM public.document_chunks c
     JOIN public.documents d ON c.document_id = d.id
     WHERE d.status = 'active'
       AND (1 - (c.embedding <=> query_embedding)) >= match_threshold
     ```
     *Impacto:* Todo chunk pesquisável pelo RAG **obrigatoriamente deve estar associado a um registro ativo em `public.documents`**, caso contrário nunca será retornado pela RPC.

4. **Provedor de Embeddings Local:**
   - *Arquivo consultado:* `backend/app/ingestion/embedding_provider.py`.
   - Provedor: `SentenceTransformerEmbeddingProvider` operando em CPU (`device="cpu"`).
   - Modelo: `intfloat/multilingual-e5-small`, dimensão 384, com `normalize_embeddings=True`.
   - **Regra de Prefixos Assimétricos do E5:**
     - Indexação de passagens/chunks: exige o prefixo `'passage: '`.
     - Consultas de busca: exige o prefixo `'query: '`.
     - Validação estrita via `validate_vector`: verifica se o vetor tem tamanho 384, se é numérico e se não contém `NaN` ou `+/-Infinity`.

5. **Serviço Backend e Docker Compose:**
   - *Arquivos consultados:* `backend/app/main.py`, `backend/app/services/curation_service.py`, `backend/app/api/v1/curation.py`, `docker-compose.yml`, `backend/Dockerfile`.
   - O backend é FastAPI rodando Uvicorn.
   - O endpoint `POST /api/v1/curation/{item_id}/publish` chama `curation_service.publish_item`, que executa apenas um PATCH em `curation_queue` (`status = 'published'`, `published_at = now()`). Não dispara reindexação.
   - O `docker-compose.yml` provisiona apenas:
     - `backend`: FastAPI Python 3.12 slim com PyTorch CPU e sentence-transformers.
     - `llm`: `ghcr.io/ggml-org/llama.cpp:server` rodando Qwen3-4B na porta 8080 em CPU pura (`--n-gpu-layers 0`, `--threads 6`).
     - `llm17`: `llama.cpp:server` rodando Qwen3-1.7B na porta 8081 em CPU.
   - **Inexistência de Filas/Workers:** Não existe Redis, Celery, RQ, RabbitMQ, nem tarefas em background agendadas.

---

## 3. Fluxo Atual

```mermaid
sequenceDiagram
    autonumber
    actor Admin as Administrador / Curador
    participant API as Backend FastAPI (/api/v1/curation)
    participant CurationSvc as CurationService
    participant PG as PostgreSQL / Supabase
    participant RAG as RAG Service (/chat/query)

    Admin->>API: POST /api/v1/curation/{id}/publish
    API->>CurationSvc: publish_item(item_id, reviewer_id)
    CurationSvc->>PG: PATCH public.curation_queue (status='published', published_at=now())
    Note over PG: Trigger de Imutabilidade ativa.<br/>Registro é congelado permanentemente.
    PG-->>CurationSvc: Registro atualizado
    CurationSvc-->>API: Item publicado
    API-->>Admin: HTTP 200 (CurationItemResponse)

    Note over RAG,PG: O RAG continua consultando apenas document_chunks.<br/>A resposta validada NÃO é encontrada pelo RAG.
```

*Diagnóstico do Fluxo Atual:*
- O item é congelado no banco em estado `published`.
- Nenhuma rotina gera o embedding vetorial da resposta homologada.
- O RAG permanece cego em relação ao novo conhecimento institucional.

---

## 4. Fluxo Desejado (Proposta Segura)

```mermaid
sequenceDiagram
    autonumber
    actor Admin as Administrador / Curador
    participant API as Backend FastAPI
    participant CurationSvc as CurationService
    participant PG as PostgreSQL / Supabase
    participant Worker as Worker Assíncrono (Reindexer)
    participant Emb as SentenceTransformer (E5 CPU)
    participant RAG as RAG Service

    Admin->>API: POST /api/v1/curation/{id}/publish
    API->>CurationSvc: publish_item(item_id, reviewer_id)
    CurationSvc->>PG: PATCH curation_queue (status='published')
    
    rect rgb(240, 248, 255)
    Note over PG: Trigger na curation_queue detecta status='published'<br/>e insere evento atômico na tabela public.curation_reindex_outbox.
    end
    
    PG-->>API: Transação concluída
    API-->>Admin: HTTP 200 (Publicação instantânea, sem atraso de CPU)

    rect rgb(255, 250, 240)
    Note over Worker,Emb: Ciclo Assíncrono Desacoplado (Job Worker)
    Worker->>PG: Claim atômico do próximo job pendente na outbox (status='processing')
    Worker->>Worker: Monta chunk textual (Pergunta + Resposta Homologada)
    Worker->>Emb: embed_documents([content]) com prefixo 'passage: '
    Emb-->>Worker: Vetor de 384 dimensões validado
    Worker->>PG: Garante documento virtual 'curation_knowledge_base' ativo em public.documents
    Worker->>PG: Insere/Atualiza chunk idempotente em public.document_chunks
    Worker->>PG: Atualiza outbox para status='completed' com chunk_id e timestamps
    end

    Note over RAG,PG: Colaborador envia pergunta similar via /chat/query.<br/>A RPC match_documents recupera a resposta homologada imediatamente!
```

---

## 5. Componentes Envolvidos

1. **Painel de Curadoria / API Backend (`app.api.v1.curation`):**
   - Mantém a responsabilidade estrita de validação HTTP e gravação da publicação.
   - Não executa embedding nem bloqueia a requisição administrativa.
2. **PostgreSQL / Supabase (Camada de Dados e Integridade):**
   - `public.curation_queue`: Tabela fonte, rigorosamente imutável após publicação.
   - `public.curation_reindex_outbox` (Proposta de nova tabela): Tabela transacional de controle de reindexação.
   - Trigger `trg_curation_enqueue_reindex` (Proposta): Enfileira o item na outbox no exato instante da transição para `'published'`.
3. **Serviço de Reindexação Assíncrona (`CurationReindexerService` / Worker):**
   - Responsável por ler a outbox, invocar o modelo de embeddings, persistir o chunk em `document_chunks` e atualizar o estado do job.
4. **Provedor de Embeddings (`SentenceTransformerEmbeddingProvider`):**
   - Reutiliza a instância CPU de `intfloat/multilingual-e5-small` existente em `backend/app/ingestion/embedding_provider.py`.
5. **Base Vetorial (`public.document_chunks` e `public.documents`):**
   - Armazena os fragmentos vetorizados com dimensão 384 e índice HNSW.
6. **Pipeline RAG (`RagService` e RPC `public.match_documents`):**
   - Consome os chunks reindexados de forma transparente, integrando respostas curadas ao contexto documental enviado ao LLM local.

---

## 6. Schema Relevante

### 6.1 Objetos Confirmados Atuais
- `public.curation_queue` (`backend/app/db/migrations/006_create_curation_queue.sql`)
- `public.documents` (`backend/app/db/migrations/004_create_documents_and_vectors.sql`)
- `public.document_chunks` (`backend/app/db/migrations/004_create_documents_and_vectors.sql`)
- `public.match_documents` (`backend/app/db/migrations/005_fix_match_documents_security.sql`)

### 6.2 Estrutura da Entidade Documental Virtual (Recomendação)
Como `public.document_chunks.document_id` é `NOT NULL REFERENCES public.documents(id)` e a RPC `match_documents` exige `d.status = 'active'`, a reindexação de curadoria necessita de um registro contêiner em `public.documents`:
- `id`: UUID fixo ou determinístico (ex: gerado ou consultado por `file_id`);
- `file_id`: `'curation_knowledge_base'` (constante institucional);
- `name`: `'Base de Conhecimento Curada - DEPGI'`;
- `mime_type`: `'application/vnd.emserh.curation'`;
- `folder_path`: `'/Curadoria'`;
- `status`: `'active'`;
- `web_view_link`: `NULL` ou link para o painel de governança.

### 6.3 Proposta de Schema da Tabela de Outbox (`public.curation_reindex_outbox`)
Para respeitar a imutabilidade estrita de `curation_queue` imposta pela migration 006, propõe-se uma tabela isolada:
- `id`: UUID PRIMARY KEY DEFAULT `gen_random_uuid()`;
- `curation_id`: UUID NOT NULL REFERENCES `public.curation_queue(id)` ON DELETE RESTRICT;
- `status`: VARCHAR(30) NOT NULL DEFAULT `'pending'` CHECK (`status IN ('pending', 'processing', 'completed', 'failed')`);
- `attempts_count`: INT NOT NULL DEFAULT 0;
- `max_attempts`: INT NOT NULL DEFAULT 5;
- `document_chunk_id`: UUID REFERENCES `public.document_chunks(id)` ON DELETE SET NULL;
- `content_hash`: VARCHAR(64) NOT NULL; -- Hash SHA-256 da pergunta + resposta validada
- `last_error`: TEXT;
- `locked_at`: TIMESTAMPTZ;
- `locked_by`: VARCHAR(100);
- `next_retry_at`: TIMESTAMPTZ NOT NULL DEFAULT `now()`;
- `reindexed_at`: TIMESTAMPTZ;
- `created_at`: TIMESTAMPTZ NOT NULL DEFAULT `now()`;
- `updated_at`: TIMESTAMPTZ NOT NULL DEFAULT `now()`.

---

## 7. Contrato dos Dados

### 7.1 Formato Textual do Chunk a Vetorizar (`content`)
Para garantir máxima recuperação no modelo E5 quando novos colaboradores formularem perguntas correlatas, o fragmento textual deve sintetizar explicitamente a dúvida e a solução homologada:

```text
[RESPOSTA HOMOLOGADA PELA CURADORIA INSTITUCIONAL EMSERH]
Dúvida do Colaborador: {user_question}
Resposta Validada: {validated_answer}
Contexto / Motivo de Origem: {escalation_reason}
```

*Por que este formato?*
1. O modelo `multilingual-e5-small` calcula similaridade semântica de alta densidade entre a query do usuário e o início da passagem. Conter a pergunta original logo no topo maximiza a similaridade de cosseno com variações de perguntas feitas por outros colaboradores.
2. O corpo da resposta validada fornece os tokens de suporte semântico necessários para o LLM gerar a resposta final fundamentada.

### 7.2 Metadados de Citação para o RAG
Ao ser recuperado pela RPC `match_documents`, o chunk preencherá os campos de `SourceCitation`:
- `file_name`: `'Base de Conhecimento Curada - DEPGI'` (derivado de `d.name`);
- `page_number`: `NULL`;
- `slide_number`: `NULL`;
- `sheet_name`: `NULL`;
- `method`: `'curation'` (valor registrado em `document_chunks.method`);
- `location_label`: Gera automaticamente `'Geral'` via propriedade `SourceCitation.location_label` (`backend/app/services/rag_service.py:54-63`);
- `similarity`: Pontuação matemática real calculada pelo pgvector.

---

## 8. Estratégia de Idempotência

A idempotência é o pilar fundamental para assegurar que falhas de rede, reexecuções de jobs ou reinicializações de containers não criem chunks duplicados no banco vetorial.

### Mecanismos de Salvaguarda:

1. **Identificador Determinístico e Hash de Conteúdo:**
   - Calcula-se o hash SHA-256 do payload canônico:
     $$\text{hash} = \text{SHA-256}(\text{user\_question.strip()} + \text{"||"} + \text{validated\_answer.strip()})$$
   - Se o mesmo `curation_id` já foi indexado com o mesmo `content_hash`, a reexecução detecta que o chunk já existe e apenas confirma o estado `completed`, sem reinserir no banco.

2. **Unicidade de Chunk por Item de Curadoria:**
   - Para impedir que múltiplos chunks sejam associados ao mesmo item de curadoria, o campo `chunk_index` pode receber um valor determinístico ou a tabela `document_chunks` pode ser referenciada unicamente pelo `document_chunk_id` gravado na outbox.
   - Em caso de reprocessamento explícito com alteração de embedding, o chunk antigo vinculado ao `curation_id` é substituído (`DELETE` + `INSERT` atômico pelo `document_chunk_id` existente).

3. **Garantia de Deduplicação no RAG:**
   - O `RagService` já possui deduplicação em memória por texto de conteúdo (`backend/app/services/rag_service.py:184-194`):
     ```python
     if c_text in seen_contents:
         continue
     seen_contents.add(c_text)
     ```
     Mesmo em caso anômalo de chunks duplicados, o pipeline de geração não injeta duplicatas no prompt do LLM.

---

## 9. Estratégia de Retry

Para tolerar indisponibilidades transitórias (picos de CPU no host, lentidão temporária do PostgREST, concorrência de I/O), adota-se **Backoff Exponencial com Jitter**:

1. **Intervalo entre Tentativas:**
   - Tentativa 1: Imediata ou após 5 segundos;
   - Tentativa 2: 30 segundos;
   - Tentativa 3: 2 minutos;
   - Tentativa 4: 10 minutos;
   - Tentativa 5 (Final): 30 minutos.
2. **Fórmula:**
   $$\text{delay} = \min(\text{base\_delay} \times 2^{\text{attempts}}, \text{max\_delay}) + \text{jitter}$$
3. **Controle de Estado:**
   - O campo `next_retry_at` na outbox impede que o worker processe novamente um registro antes do tempo de backoff programado.
   - Após atingir `max_attempts` (default: 5), o status é alterado para `'failed'`, exigindo intervenção ou reprocessamento administrativo sob demanda.

---

## 10. Tratamento de Falhas

| Cenário de Falha | Causa Provável | Ação Mitigadora | Estado do Job |
|---|---|---|---|
| **OOM ou Timeout no PyTorch / SentenceTransformer** | Pico de concorrência de CPU com o `llama-server` (Qwen3) | O worker captura a exceção, libera o lock, incrementa `attempts_count`, agenda `next_retry_at` com backoff exponencial. | `pending` (em retry) |
| **Erro de Validação de Vetor (`EmbeddingValidationError`)** | Modelo gerou dimensão diferente de 384, NaN ou Infinito | Falha grave de integridade matemática. Registra em log estruturado e marca como falha sem retry cego se persistir. | `failed` |
| **Timeout de Conexão no PostgREST (Supabase)** | Sobrecarga de rede ou reinício de serviço na nuvem | Tratamento de erro transitório de rede via `httpx.TimeoutException`. Retry automático. | `pending` (em retry) |
| **Violação de Constraint SQL (`400 Bad Request`)** | Violação de chave estrangeira ou schema inconsistente | Erro não recuperável por simples repetição. Registra detalhe em `last_error` e encerra tentativas. | `failed` |
| **Morte Inesperada do Container do Worker (Crash/SIGKILL)** | Reinício forçado do Docker ou encerramento do host | Bloqueio temporizado (`locked_at`). Se um job permanecer em `processing` por mais de 10 minutos (`locked_at < now() - INTERVAL '10 minutes'`), qualquer worker pode reivindicá-lo novamente (*lease timeout*). | `pending` (reivindicado) |

---

## 11. Alternativas Avaliadas

### Alternativa A: Worker por Polling Periódico (Polling Standalone)
- **Descrição:** Um processo assíncrono executa uma query periódica (ex: a cada 30 segundos) consultando itens com `status = 'published'` que ainda não possuem chunk correspondente.
- **Vantagens:** 
  - Simplicidade extrema de implementação;
  - Não exige alterações complexas na transação de escrita da API;
  - Resiliente: se o worker cair, ele retoma o processamento ao subir.
- **Desvantagens:**
  - Gera overhead de *busy-polling* no Supabase mesmo sem novos itens publicados;
  - Se consultar diretamente a `curation_queue`, precisará de colunas de controle nela, o que esbarra na imutabilidade estrita do trigger existente (`trg_curation_queue_immutability`).
- **Impacto no Schema:** Moderado (exigiria alterar o trigger da migration 006 para permitir atualizar colunas de controle).
- **Impacto no Backend:** Mínimo.
- **Risco Operacional:** Baixo.
- **Facilidade de Rollback:** Alta.
- **Recomendação:** Viável, mas tecnicamente subótima se aplicada diretamente sobre a `curation_queue`.

### Alternativa B: Trigger + Outbox no PostgreSQL (Transactional Outbox)
- **Descrição:** A migration cria a tabela `public.curation_reindex_outbox` e um trigger `BEFORE UPDATE` em `curation_queue`. Quando o status muda de qualquer valor para `'published'`, o trigger grava automaticamente um evento na outbox. Um worker leve consome essa outbox.
- **Vantagens:**
  - **Zero Violação da Migration 006:** A tabela `curation_queue` permanece 100% imutável após a publicação. Todas as alterações de reindexação e retry ocorrem na tabela de outbox;
  - **Atomicidade Transacional:** É impossível um item ser publicado sem que o evento de reindexação seja gerado;
  - **Eficiência Operacional:** O worker consulta apenas a tabela de outbox onde `status IN ('pending', 'processing') AND next_retry_at <= now()`, evitando varreduras na fila principal.
- **Desvantagens:**
  - Requer a criação de uma migration específica (ex: migration 008) com a nova tabela e trigger.
- **Impacto no Schema:** Médio (criação de tabela e trigger dedicados).
- **Impacto no Backend:** Baixo (criação do worker leitor da outbox).
- **Risco Operacional:** Mínimo (padrão corporativo consolidado para mensageria transacional).
- **Facilidade de Rollback:** Altíssima (remoção do trigger e drop da tabela de outbox).
- **Recomendação:** **Altamente Recomendada.**

### Alternativa C: Fila / Job Assíncrono em Memória no Backend (FastAPI BackgroundTasks)
- **Descrição:** O endpoint `POST /publish` dispara uma `BackgroundTask` do FastAPI para calcular o embedding e salvar o chunk na mesma instância do Uvicorn.
- **Vantagens:**
  - Reindexação imediata sem intervalo de polling;
  - Nenhuma migration de outbox necessária a princípio.
- **Desvantagens:**
  - **Risco de Perda de Jobs (Volatilidade):** Se o container reiniciar durante o processamento do embedding, a tarefa é perdida para sempre, sem rastreabilidade nem reexecução;
  - **Concorrência de CPU no Processo HTTP:** O cálculo de embeddings em CPU (`sentence-transformers`) consome threads do processo ASGI, podendo causar lentidão e aumento de latência nas rotas de chat e autenticação dos usuários;
  - Não possui mecanismo de retry persistente.
- **Impacto no Schema:** Baixo.
- **Impacto no Backend:** Alto risco de degradação de performance e concorrência descontrolada de CPU.
- **Risco Operacional:** Alto (perda de dados e lentidão na API).
- **Facilidade de Rollback:** Média.
- **Recomendação:** **Desaconselhada.**

### Tabela Comparativa das Alternativas

| Critério | Alternativa A (Polling Direto) | Alternativa B (Transactional Outbox) | Alternativa C (In-Memory BackgroundTasks) |
|---|---|---|---|
| **Consistência Transacional** | Baixa a Média | **Máxima (ACID)** | Baixa (Volátil) |
| **Respeito à Imutabilidade 006** | Viola sem ajuste de trigger | **Totalmente Compatível** | Compatível externamente |
| **Sobrecarga de CPU na API** | Nula (processo isolado) | **Nula (processo isolado)** | Alta (mesmo processo FastAPI) |
| **Garantia de Retry em Crash** | Moderada | **Máxima (persistido no banco)** | Nula (tarefa perdida) |
| **Auditoria e Observabilidade** | Limitada | **Completa (histórico de tentativas)** | Nula |
| **Necessidade de Novas Filas (Redis)** | Não | **Não (PostgreSQL nativo)** | Não |
| **Facilidade de Rollback** | Alta | **Alta** | Média |
| **Classificação Técnica** | Aceitável | **RECOMENDADA** | Insegura |

---

## 12. Arquitetura Recomendada

A arquitetura proposta combina a **Alternativa B (Transactional Outbox no PostgreSQL)** com um **Worker Assíncrono Desacoplado no Backend**, otimizado para Docker local e CPU:

```
[Administrador publica no Painel]
               │
               ▼
[POST /api/v1/curation/{id}/publish]
               │
               ▼
   [UPDATE curation_queue]  ──(Trigger Transacional)──►  [INSERT curation_reindex_outbox]
        (Imutável)                                            (status='pending')
                                                                       │
┌──────────────────────────────────────────────────────────────────────┘
│
▼
[Worker Assíncrono em Python (Task/Daemon ou Lifespan)]
   ├── 1. Claim atômico de registro pendente (SKIP LOCKED ou UPDATE condicional)
   ├── 2. Concatenação textual canônica da Pergunta + Resposta Homologada
   ├── 3. Chamada ao SentenceTransformer (intfloat/multilingual-e5-small) em CPU
   ├── 4. Validação estrita do vetor (384 dimensões, sem NaN/Inf)
   ├── 5. Garantia do contêiner 'curation_knowledge_base' em public.documents
   ├── 6. Inserção idempotente em public.document_chunks
   └── 7. Atualização de status da outbox para 'completed' com chunk_id
```

### Por que esta é a solução mais segura para o projeto?
1. **CPU Amigável:** O worker executa com limite de concorrência unitário (1 embedding por vez), impedindo que a geração vetorial concorra com a inferência do LLM local (`Qwen3-4B` no `llama-server`).
2. **Zero Dependência Externa:** Não exige instalação de Redis, Celery ou RabbitMQ, mantendo o consumo de memória enxuto no Docker Desktop.
3. **Preservação Probatória Institucional:** A tabela `public.curation_queue` e seus triggers da migration 006 permanecem rigorosamente intactos.
4. **Isolamento de Ambientes:** O worker consome exclusivamente a URL configurada no ambiente ativo (`APP_ENV`), garantindo que validações em staging nunca afetem a base documental de produção.

---

## 13. Possíveis Migrations Futuras

Para viabilizar a arquitetura recomendada sem alterar as migrations anteriores (001 a 007), será necessária a criação da **Migration 008**:

### Proposta de Escopo da Migration 008 (`008_create_curation_reindexing_outbox.sql`):
1. **Documento Contêiner em `public.documents`:**
   - Inserção condicional de salvaguarda do documento virtual representativo das respostas homologadas:
     ```sql
     INSERT INTO public.documents (file_id, name, mime_type, folder_path, status)
     VALUES ('curation_knowledge_base', 'Base de Conhecimento Curada - DEPGI', 'application/vnd.emserh.curation', '/Curadoria', 'active')
     ON CONFLICT (file_id) DO NOTHING;
     ```
2. **Criação da Tabela `public.curation_reindex_outbox`:**
   - Contendo chaves estrangeiras, constraints de status e colunas de auditoria de execução.
3. **Trigger de Enfileiramento em `public.curation_queue`:**
   - Função `public.handle_curation_reindex_enqueue()`:
     - Disparada `AFTER UPDATE OF status ON public.curation_queue`.
     - Condição: `WHEN (NEW.status = 'published' AND (OLD.status IS DISTINCT FROM 'published'))`.
     - Ação: Insere linha em `public.curation_reindex_outbox` com `content_hash` e status `'pending'`.
4. **Políticas de RLS na Outbox:**
   - Habilitação de RLS em `curation_reindex_outbox`.
   - SELECT permitido para administradores ativos (`public.is_admin()`).
   - Escrita e atualização restritas à role de serviço do backend (`service_role`).
   - Default deny para usuários anônimos e comuns.

---

## 14. Impacto nos Testes

A futura implementação da reindexação exigirá novos testes e expansão da suíte atual:

1. **Testes Unitários:**
   - Validação da montagem do fragmento canônico de curadoria;
   - Validação de cálculo do hash SHA-256 e detecção de idempotência;
   - Simulação de erros no `SentenceTransformer` com validação de transição para retry;
   - Validação de backoff exponencial e cálculo de `next_retry_at`.
2. **Testes de Integração com Banco Mockado:**
   - Teste do ciclo de vida da outbox: `pending` -> `processing` -> `completed`;
   - Teste de bloqueio de duplicação: inserção repetida com o mesmo hash não gera novo chunk;
   - Teste de persistência de `document_chunk_id` e metadados de citação.
3. **Testes de RAG e Recuperação Semântica:**
   - Garantir que `match_documents` retorna o chunk gerado a partir de curadoria com `method = 'curation'`;
   - Confirmar que o `RagService` formata a citação como `file_name: "Base de Conhecimento Curada - DEPGI"` e `location_label: "Geral"`.
4. **Testes de Concorrência e Lease Timeout:**
   - Garantir que múltiplos workers não peguem o mesmo job em paralelo;
   - Garantir que um job travado em `processing` por tempo superior ao timeout seja liberado com segurança.

---

## 15. Plano de Implementação Incremental

Para mitigar riscos, a execução futura deve ser dividida em quatro fases bem delineadas:

| Fase | Foco Principal | Entregáveis |
|---|---|---|
| **Fase 1 (Atual)** | **Inspeção e Proposta** | Este relatório arquitetural (`curation-reindexing-design.md`), sem modificação de código ou banco. |
| **Fase 2** | **Migration 008 e Schemas** | Criação do arquivo `008_create_curation_reindexing_outbox.sql` e testes de regras estáticas. Aplicação restrita em Staging. |
| **Fase 3** | **Serviço e Worker no Backend** | Implementação do `CurationReindexerService` e do processo assíncrono leitor da outbox. Testes unitários de retry e idempotência. |
| **Fase 4** | **Validação Integrada em Staging** | Publicação de resposta real pelo painel administrativo em staging, verificação da geração do chunk e teste de pergunta no chat comprovando a citação da resposta curada. |

---

## 16. Plano de Rollback

Caso ocorra qualquer inconsistência durante a homologação futura da reindexação:

1. **Rollback da Execução (Parada Imediata do Worker):**
   - Como o worker opera de forma desacoplada da API HTTP, basta desativar a flag de execução do worker (ex: `ENABLE_CURATION_REINDEXER=false` no `.env` ou interrupção do processo/thread).
   - O backend e a esteira de curadoria continuam funcionando perfeitamente (o admin continua aprovando e publicando respostas sem impacto).
2. **Rollback da Migration 008 no Banco:**
   - Remover o trigger da tabela principal:
     ```sql
     DROP TRIGGER IF EXISTS trg_curation_enqueue_reindex ON public.curation_queue;
     DROP FUNCTION IF EXISTS public.handle_curation_reindex_enqueue();
     ```
   - Remover a tabela de outbox:
     ```sql
     DROP TABLE IF EXISTS public.curation_reindex_outbox CASCADE;
     ```
   - Limpeza opcional de chunks sintéticos gerados:
     ```sql
     DELETE FROM public.document_chunks WHERE method = 'curation';
     ```
3. **Preservação dos Dados Históricos:**
   - Nenhuma intervenção de rollback atinge os registros históricos da tabela `public.curation_queue`, preservando integralmente o histórico de auditoria e as decisões tomadas pelos curadores.

---

## 17. Riscos e Limitações

1. **Uso de CPU e Concorrência Local em Docker:**
   - *Risco:* O modelo `intfloat/multilingual-e5-small` roda em CPU via PyTorch. Se o worker processar muitos embeddings simultaneamente enquanto o `llama-server` estiver gerando texto no Qwen3, a CPU pode atingir 100%, elevando a latência do chat.
   - *Mitigação:* O worker deve operar com concorrência estritamente serial (1 item por vez) e intervalo mínimo de repouso entre execuções (*throttling*).
2. **Divergência Semântica de Perguntas Curtas ou Vagas:**
   - *Risco:* Se a dúvida curada for excessivamente genérica (ex: "como funciona?"), o embedding gerado pode recuperar a resposta para perguntas não correlatas.
   - *Mitigação:* O formato canônico do chunk contextualiza explicitamente a pergunta e a resposta homologada institucional, e o limiar de corte de similaridade (`LLM_SIMILARITY_THRESHOLD = 0.4`) descarta correspondências fracas.
3. **Inexistência de Arquivamento Lógico ou Despublicação:**
   - *Limitação Atual:* A máquina de estados da migration 006 não possui transição de volta a partir de `published` (estado terminal imutável). Se uma resposta publicada ficar desatualizada no futuro, será necessária uma nova especificação para despublicação ou substituição normativa.

---

## 18. Critérios de Aceite para Staging

A reindexação assíncrona só será considerada homologada em staging se atender aos seguintes critérios verificáveis:

1. **Publicação Não Bloqueante:** A requisição HTTP `POST /api/v1/curation/{id}/publish` responde em menos de 500ms, sem aguardar o cálculo do embedding.
2. **Enfileiramento Confiável:** A gravação na tabela `public.curation_reindex_outbox` ocorre de forma automática e atômica com status `'pending'`.
3. **Geração e Validação do Vetor:** O worker processa o item, calcula o vetor de 384 dimensões via `SentenceTransformer`, valida a ausência de NaNs/Infinitos e grava em `document_chunks` com `method = 'curation'`.
4. **Idempotência Comprovada:** Execuções repetidas do worker com o mesmo item não geram novos chunks duplicados no banco.
5. **Recuperação Real no Chat:** Uma pergunta submetida via `/api/v1/chat/query` com termos análogos à resposta curada recupera o fragmento através da RPC `match_documents`, gerando resposta fundamentada com status `answered` e citando o documento institucional correspondente.
6. **Integridade da Curation Queue:** Nenhuma linha de `curation_queue` tem seus campos violados ou seu trigger de imutabilidade disparado com erro.

---

## 19. Itens que Dependem de Confirmação

Antes do início da codificação na Fase 2, as seguintes decisões técnicas e de governança devem ser validadas com o usuário/gestor do projeto:

1. **Nome e Metadados do Documento Virtual:**
   - *Proposta:* Utilizar `file_id = 'curation_knowledge_base'` e nome `'Base de Conhecimento Curada - DEPGI'`.
   - *Decisão necessária:* Confirmar se este nome atende às diretrizes de comunicação institucional para exibição de fontes aos colaboradores no chat.
2. **Estratégia de Processamento do Worker:**
   - *Opção 1:* Worker como tarefa em background periódica no próprio container `backend` (FastAPI Lifespan task com `asyncio.sleep(15)`), sem novos containers no Docker.
   - *Opção 2:* Processo CLI independente rodando em um container dedicado no Docker Compose (`curation-worker`).
   - *Recomendação:* Opção 1 para simplicidade e baixo consumo de memória, com chave de liga/desliga via `.env`.
3. **Mecanismo Futuro de Despublicação:**
   - Se uma norma hospitalar mudar e invalidar uma resposta curada anterior, qual procedimento deverá ser adotado (arquivamento lógico, criação de migration de status ou substituição por nova curadoria)?

---

*Relatório emitido em conformidade com as regras da FASE 1 — Nenhuma alteração foi realizada em código, migrations, variáveis de ambiente ou instâncias de banco de dados.*
