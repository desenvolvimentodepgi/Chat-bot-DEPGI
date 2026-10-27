# Validação documental com Gemini

O RAG solicita dois contratos distintos: `AnswerDraft` na geração e
`SupportVerdict` na verificação de suporte das citações. O provedor Gemini envia
JSON Schema e MIME `application/json` nas duas chamadas. As instruções de sistema
são enviadas em `system_instruction`, separadas dos documentos e da pergunta.
O schema enviado usa o subconjunto aceito pelo endpoint: tipos explícitos,
propriedades, listas e campos obrigatórios, com referências expandidas. Restrições
adicionais do Pydantic, como proibição de campos extras e limites de tamanho,
continuam sendo aplicadas localmente, sem depender da validação do provedor.

Os provedores Groq/OpenAI-compatible (incluindo Ollama) e llama-server continuam
usando o contrato por prompt existente. A interface `generate` permanece
compatível; `generate_structured` tem uma implementação padrão que delega a ela.
O failover encaminha o contrato ao provedor escolhido, inclusive ao alternar
entre Gemini e um provedor local.

## Tokens e rejeição segura

Somente nas chamadas estruturadas Gemini, o teto de saída tem piso de 2.048
tokens por chamada, pois inclui raciocínio e JSON final. É um teto, não consumo
fixo; o valor é maior que os 256 tokens usados na verificação dos demais
provedores. Gemini 3 e o alias `gemini-flash-latest` usam raciocínio `low`;
Gemini 2.5 Flash usa `thinking_budget=0`. Não configure ambos na mesma chamada.

Uma resposta com término `MAX_TOKENS` é rejeitada mesmo que o texto pareça JSON
válido. O failover existente pode tentar o provedor local. As checagens locais
de schema, IDs, trechos literais, decisões booleanas completas e suporte
semântico continuam obrigatórias. JSON Schema garante formato, não veracidade.

O timeout configurado em `GEMINI_TIMEOUT_SECONDS` é aplicado ao transporte e à
espera pela chamada. O timeout total da rota permanece independente.

## Aplicação no backend local

Mantenha uma única definição de cada variável no `.env`, com
`LLM_PROVIDER=gemini`, `GEMINI_MODEL` e `GEMINI_API_KEY` configurados. Um nome de
modelo fixo evita mudanças automáticas do alias `gemini-flash-latest`.

Após modificar código Python, recrie a imagem e o backend:

```powershell
docker compose up -d --build --no-deps backend
```

Os registros do provedor incluem o contrato, motivo de término e contadores de
tokens em nível INFO, quando habilitado no logger da aplicação. Falhas de
contrato e de provedor são registradas em WARNING, sem documentos, rascunhos ou
chaves. Na curadoria, `metadata.attribution.reason` diferencia falha de contrato
de uma afirmação sem suporte.

## Verificação automatizada

Os testes em `tests/test_gemini_structured.py` usam tipos reais do SDK Google e
transporte simulado. Exercitam geração e verificação pelo RAG, rejeição de
afirmações sem suporte, JSON inválido, truncamento, timeout, failover local e
compatibilidade das requisições Groq/Ollama. Não enviam documentos a provedores.

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q tests/test_gemini_structured.py tests/test_llm_provider.py tests/test_attribution.py tests/test_rag_service.py tests/test_retrieval.py
```

Esses testes validam a integração simulada. Qualidade documental, cotas e
comportamento do modelo escolhido precisam ser conferidos em um piloto real.
O endpoint `/api/v1/chat/query` pode criar pendências de curadoria; uma avaliação
sem gravação deve chamar o serviço RAG diretamente, com autorização para enviar
os trechos ao provedor.

Referências: [saída estruturada](https://ai.google.dev/gemini-api/docs/structured-output)
e [raciocínio e orçamento de tokens](https://ai.google.dev/gemini-api/docs/thinking).
