# Recuperação RAG genérica

## Inventário do painel de indicadores no piloto

Para perguntas diretas sobre a lista completa de indicadores (por exemplo,
`Quais indicadores temos?` ou `Quais são os indicadores da DEPGI?`), o serviço lê
todos os chunks da aba configurada em
`INDICATOR_PANEL_ACTIVE_SHEET` no documento ativo
`INDICATOR_PANEL_FILE_NAME`. No piloto, a aba vigente confirmada é
`INDICADORES - 2026_rev02`, com 28 indicadores esperados. A leitura não usa o
limiar vetorial nem envia o conteúdo ao LLM: extrai os nomes `INDICADOR:` dos
chunks, elimina nomes repetidos e associa cada nome ao chunk de origem.
Se o total de nomes distintos diferir de `INDICATOR_PANEL_EXPECTED_COUNT`,
retorna erro de processamento em vez de uma lista parcial. A resposta informa
`model_name=deterministic_inventory` e traz citações da planilha com
`attribution.reason=deterministic_inventory`. Quando uma nova revisão se tornar
vigente, a aba e o total esperado precisam ser atualizados explicitamente.
Essa rota não altera os limites nem o limiar da busca RAG para outras perguntas.

O serviço ativo é `backend/app/services/rag_service.py`, importado pelo endpoint
de chat. O arquivo legado `backend/app/rag_service.py` não participa desse fluxo.

`services/retrieval.py` implementa funções puras para intenção, normalização,
deduplicação e seleção. `models/retrieval.py` concentra os contratos, incluindo
`SourceCitation` reutilizado e ainda importável pelo serviço RAG.

## Limites

| Intenção | candidate_limit | evidence_limit | context_limit |
| --- | --- | --- | --- |
| fact / unknown | LLM_TOP_K (atualmente 3) | LLM_TOP_K | LLM_TOP_K |
| inventory / comparison / summary | 128 (ou LLM_TOP_K se maior) | 48 | 12 |

O limiar da busca continua vindo de `LLM_SIMILARITY_THRESHOLD` (0.4). O parâmetro
`threshold` já existente permanece compatível; esta camada não altera seu valor.
Um `top_k` explicitamente passado também limita a quantidade de contexto amplo.
Para outros limites, o chamador interno pode passar `RetrievalPlan` a
`answer_query(retrieval_plan=...)`. Não há mudança no request público do chat.

O contexto documental completo, incluindo cabeçalhos, tem teto de 9.000
caracteres. Evidências comuns têm excerto de até 2.500 caracteres, marcado com
`[...]`; evidências em conflito não são truncadas. Se o conjunto de variantes não
cabe inteiro nos limites de grupos, quantidade ou caracteres, ele fica fora do
prompt e continua disponível em `conflicts`. Caracteres não são tokens: esses
limites não garantem encaixe de perguntas arbitrariamente longas na janela do LLM.

## Normalização e proveniência

São aceitos metadados do RPC atual ou um objeto `metadata`. IDs de documento e
chunk, arquivo, seção, página, slide, aba, método, similaridade, revisão e auditoria
de curadoria são preservados. IDs ausentes permanecem nulos.

O prefixo `Arquivo / Aba / Registros` do serializador XLSX é removido somente do
corpo usado para comparação; permanece nas citações. Registros legados separados
por `---` são individualizados, preservando o chunk de origem. Campos como
INDICADOR, META, REAL, RESPONSÁVEL e UNID. permanecem no conteúdo. As chaves de
valores com TIPO são qualificadas (META/REAL), inclusive datas com horário.

A identidade usa `entity_key` explícita ou rótulos extensíveis como indicador,
política, procedimento, métrica, título e nome. Conteúdo sem identidade explícita
usa uma assinatura textual conservadora. Não se infere uma entidade inexistente.

Só conteúdo equivalente após normalização de espaços e do prefixo documental é
deduplicado. Todas as ocorrências alternativas conservam suas citações em
`alternative_sources`. Nenhuma revisão é automaticamente considerada vigente.
Valores divergentes em campos comuns da mesma entidade geram `possible_conflict`.
Períodos, setores e seções explicitamente diferentes permanecem separados, sem
ser tratados automaticamente como conflito. Texto livre diferente permanece em
grupos distintos; a detecção determinística não interpreta contradições semânticas
em prosa nem resolve sinônimos de nomes. A instrução do LLM de expor divergências
permanece ativa.

## Contrato e contagens

O chat adiciona `query_type`, `retrieval` e `conflicts`, com defaults para respostas
antigas. Preserva os nomes públicos `answered`, `unanswered`, `conflicted`,
`processing_error` e `conversational`. `retrieval_count` interno continua contando
as evidências efetivamente enviadas. `consulted_sources` corresponde a essas
evidências; `sources` contém somente fontes com suporte validado para a resposta.
Fontes de variantes omitidas ficam em `conflicts[].variants`.

- `candidates_found`: chunks recebidos dentro do limite, antes do filtro de curadoria.
- `normalized_evidences`: registros não vazios após esse filtro e a normalização.
- `evidence_groups`: grupos antes dos limites de evidência/contexto.
- `omitted_as_duplicate`: registros equivalentes agrupados.
- `omitted_by_evidence_limit`: grupos excluídos pelo limite intermediário.
- `omitted_by_context_limit`: grupos restantes excluídos por quantidade/caracteres.
- `evidences_used`, `context_chars`, `truncated_evidences`: uso real no prompt.

Os contadores de registros não precisam somar ao número de chunks: um chunk legado
pode conter vários registros. A busca é limitada, sem paginação de todo o corpus;
inventários e resumos não prometem cobertura completa. O ranking continua sendo
por similaridade, sem reranker, modelo classificador ou reindexação.

## Validação isolada

`backend/tests/test_retrieval.py` usa banco e LLM simulados. O cenário de 106
chunks é uma fixture sintética, não uma nova medição da base real. Testes de
integração do handler usam serviços simulados; testes existentes com TestClient
usam Supabase em memória. Não usar `/chat/query` de um servidor real para
diagnóstico read-only: ele pode criar pendências.

Validação executada em 22/09/2026:

- Antes da implementação: RAG/curadoria/reindexador/regras de migração, 56 aprovados
  e 1 falha em `test_chat_query_unanswered_creates_curation_item`. A alteração local
  anterior retorna o ID da fonte curada; o teste espera o ID da pendência criada.
- Após a implementação: recuperação/RAG/chat/curadoria/reindexador/regras de
  migração/chunking/XLSX/provedores, 137 aprovados e a mesma falha anterior.
  Os testes de migração apenas inspecionam SQL; não executam migrações. O
  reindexador é testado com clientes e embeddings simulados.
- Frontend (Chat e Curation): 10 aprovados e 1 falha em
  `envia pergunta ao assistente RAG e exibe resposta fundamentada com fontes`.
  O teste procura o trecho Markdown em um elemento separado; a remoção de
  asteriscos já estava presente nas alterações locais do frontend, que não foi
  editado nesta implementação.

Essas falhas anteriores não foram corrigidas para preservar o escopo solicitado.
Não houve avaliação online da qualidade das respostas ou da cobertura do corpus.

## Atribuição de fontes por afirmação

`services/attribution.py` separa seleção para contexto de suporte à resposta.
Os contratos de geração e auditoria ficam em `models/attribution.py`.

1. A geração produz JSON com `claims[].text` e `claims[].citations`, contendo
   `evidence_id` (número de FONTE no contexto) e `quote` literal. A resposta pública
   é composta exclusivamente pelos textos dessas afirmações após validação.
2. O backend valida o schema, o ID e a presença do trecho no excerto efetivamente
   enviado, não no nome do arquivo ou numa parte omitida do chunk. Só diferenças
   de espaços/quebras são normalizadas, preservando palavras, números e negações.
3. Uma segunda chamada ao MESMO provedor verifica cada par afirmação/citação.
   Recebe pergunta, afirmação, trecho e conteúdo completo da evidência citada para
   avaliar relevância, suporte integral, sujeitos, períodos, condições e negações.
   Não há novo modelo ou serviço de classificação. Cada citação precisa sustentar
   a afirmação inteira; afirmações compostas devem ser divididas na geração.
4. Apenas pares aprovados integram `attribution.claims`, `sources` e seus
   `supporting_quotes`. Uma citação temática rejeitada pode ser retirada se outra
   sustenta integralmente a mesma afirmação. Se qualquer afirmação ficar sem
   suporte, toda a resposta é retida e retorna abstinência, sem fontes atribuídas.
5. JSON inválido, IDs/trechos inválidos, decisões ausentes/duplicadas, limite de
   verificação excedido ou falha do provedor nunca promovem documentos consultados
   a fontes. Falha operacional retorna `processing_error`; as demais rejeições
   retornam `unanswered`, ou `conflicted` quando há conflitos detectados.
6. Conflitos detectados exigem cobertura das variantes incluídas no contexto;
   escolher só uma variante impede publicação da resposta. Conflitos omitidos
   continuam no diagnóstico, sem fabricar citações.

`sources[].support_status="verified"` indica aprovação nesse processo, não uma
garantia matemática de correção. A checagem semântica depende do LLM e pode errar.
Os testes simulam decisões de suporte para validar orquestração e rejeição segura;
não medem a precisão do verificador no corpus real. Antes de avaliar qualidade
online, usar o serviço RAG diretamente, sem o endpoint que cria curadoria.

O frontend exige atribuição aprovada e fontes com `support_status="verified"`.
Não filtra autoria por similaridade nem mostra documentos meramente consultados
como fontes. Respostas antigas sem esse contrato não recebem fontes atribuídas.
Textos validados são renderizados sem o pós-processamento legado que removia
partes da resposta, mantendo correspondência com as afirmações verificadas.
Fontes validadas também aparecem em respostas conflitantes. `similarity_scores`
acompanha somente as fontes aprovadas e continua sendo similaridade, não confiança.

Limites de geração: até 24 afirmações, 4 referências por afirmação e 32 pares
totais; 1.200 tokens de saída solicitados para geração e 1.024 para verificação.
O payload de verificação tem teto de 20.000 caracteres; acima disso há abstinência,
sem recortar condições do documento. Esses limites de caracteres não equivalem
à tokenização de cada provedor: janelas pequenas podem exigir ajuste após
avaliação. JSON truncado é rejeitado. A segunda chamada aumenta latência e consumo;
abstinência na geração ou falha de validação literal evita essa chamada.

Na curadoria, uma resposta retida conserva os documentos consultados com
`support_status` nulo, IDs de rastreio e o motivo de rejeição em `metadata.attribution`.
Isso não modifica a publicação ou reindexação da curadoria.

Validação após a atribuição (22/09/2026):

- Backend: 168 aprovados, 1 falha preexistente em
  `test_chat_query_unanswered_creates_curation_item`, referente ao ID da pendência.
  Foram executadas as suítes de atribuição, recuperação, RAG, curadoria,
  reindexador simulado, regras SQL, chunking e provedores. O teste de fallback foi
  adaptado ao protocolo JSON das duas chamadas, preservando suas verificações.
- Frontend: 18 aprovados em Chat, ChatAttribution e Curation. O texto com
  atribuição validada agora preserva o Markdown, atendendo também ao teste de
  formatação que falhava anteriormente no caminho legado.
- TypeScript: `tsc --noEmit` aprovado. `git diff --check` sem erros.
- Threshold/configuração de ingestão intactos; sem endpoints reais, commit,
  migrações, reindexação ou alterações em produção.
