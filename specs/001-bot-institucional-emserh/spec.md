# Feature Specification: Bot Institucional EMSERH

**Feature Branch**: `001-bot-institucional-emserh`

**Created**: 2026-09-15

**Status**: Draft

**Input**: User description: "Especifique o produto completo do Bot Institucional EMSERH com base na constituição criada. Organize a especificação em 13 módulos: Cadastro e autenticação; Perfis de usuário e administrador; Conexão com Google Drive; Sincronização incremental; Extração de texto e OCR; Indexação e embeddings; Busca semântica; Respostas com fontes; Feedback e curadoria; Histórico das 10 últimas perguntas; E-mails transacionais via Resend; Dashboard administrativo futuro; Preparação para WhatsApp futuro. Para cada módulo, descreva: objetivo, comportamento esperado, entradas, saídas, regras de segurança, critérios de aceite, casos de erro, testes necessários."

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Consulta Institucional com Rastreabilidade Total (Priority: P1)

Como colaborador da EMSERH autenticado, desejo fazer perguntas em linguagem natural sobre normativas, procedimentos e documentos institucionais da empresa, para obter respostas objetivas, confiáveis e acompanhadas dos links oficiais e marcadores de localização das fontes no Google Drive.

**Why this priority**: É o valor central do produto (Core Business). Sem a capacidade de responder confiavelmente com fundamentação documental e citações explícitas, o sistema não cumpre sua função primordial.

**Independent Test**: Um usuário com e-mail corporativo autentica-se, submete a pergunta "Qual o prazo para envio do relatório mensal de atividades?", e o sistema retorna a resposta precisa em português do Brasil acompanhada do nome do documento, link direto no Google Drive e número da página/seção.

**Acceptance Scenarios**:

1. **Given** que o usuário está autenticado e o documento procurado existe no acervo indexado, **When** ele envia uma pergunta em linguagem natural, **Then** o sistema gera uma resposta fundamentada em português do Brasil, citando o nome do documento, link do Google Drive e localização pontual (página, slide ou planilha/célula), sem disponibilizar download do arquivo físico.
2. **Given** que a pergunta do usuário aborda um tema não documentado nas pastas autorizadas, **When** o sistema processa a busca semântica e não encontra evidências suficientes, **Then** o bot informa de forma transparente que não localizou informações suficientes e despacha a dúvida para a fila de curadoria administrativa, sem inventar fatos ou alucinar.

---

### User Story 2 - Cadastro Corporativo e Controle de Acesso (Priority: P2)

Como servidor da EMSERH, desejo me cadastrar na plataforma utilizando meu e-mail corporativo institucional e validar minha conta via link seguro, para que apenas servidores autorizados acessem a base de conhecimento institucional.

**Why this priority**: Garante a conformidade de acesso e proteção das informações internas da empresa, sendo pré-requisito de segurança para qualquer uso do assistente.

**Independent Test**: Pode ser testado tentando criar uma conta com e-mail público (`@gmail.com`), que deve ser rejeitada, e em seguida com `@emserh.ma.gov.br`, recebendo e-mail de confirmação com link temporário de 24 horas.

**Acceptance Scenarios**:

1. **Given** que uma pessoa tenta criar conta com e-mail não pertencente ao domínio `@emserh.ma.gov.br`, **When** o formulário é submetido, **Then** o sistema recusa o cadastro com mensagem explicativa de restrição institucional.
2. **Given** que o usuário cadastra um e-mail `@emserh.ma.gov.br` válido, **When** a solicitação é processada, **Then** o sistema envia e-mail com link de confirmação válido por 24 horas. Ao clicar dentro do prazo, a conta é ativada para login.

---

### User Story 3 - Gestão de Ingestão e Curadoria pelo Administrador (Priority: P3)

Como administrador da base de conhecimento da EMSERH, desejo monitorar a sincronização dos documentos do Google Drive e resolver dúvidas caídas em curadoria ou com feedback negativo, para manter o acervo atualizado e a qualidade das respostas continuamente aprimorada.

**Why this priority**: Permite que o conhecimento do bot evolua organicamente, tratando documentos novos, arquivos removidos e lacunas identificadas pelos colaboradores.

**Independent Test**: O administrador acessa o painel administrativo, visualiza uma dúvida em curadoria, classifica-a na taxonomia oficial, redige a resposta definitiva e a publica, validando que a resposta passa a ser retornada em consultas similares subsequentes.

**Acceptance Scenarios**:

1. **Given** que o administrador aciona a sincronização manual, **When** a varredura identifica arquivos inalterados, **Then** o sistema pula o download e reindexação destes arquivos, processando apenas novidades ou alterações.
2. **Given** que um arquivo institucional foi removido do Google Drive, **When** a sincronização detecta a ausência, **Then** o sistema NÃO apaga o conteúdo da base e cria uma pendência de conferência na fila do administrador.
3. **Given** uma dúvida pendente na fila de curadoria, **When** o administrador seleciona a taxonomia (ex: "Informação ausente"), insere a resposta correta e a publica, **Then** a resposta torna-se imediatamente ativa no acervo prioritário.

---

### User Story 4 - Consulta de Histórico Recente e Privacidade (Priority: P4)

Como colaborador da EMSERH, desejo visualizar minhas últimas 10 perguntas realizadas, para retomar consultas anteriores sem expor minhas dúvidas para outros colaboradores ou administradores.

**Why this priority**: Confere comodidade ao usuário enquanto assegura a estrita conformidade com a LGPD e privacidade pessoal.

**Independent Test**: O usuário realiza 12 perguntas consecutivas; ao acessar seu histórico, são exibidas exatamente as 10 mais recentes. Um administrador acessa a plataforma e verifica que não tem acesso a essa lista nominal.

**Acceptance Scenarios**:

1. **Given** que um usuário realizou mais de 10 perguntas, **When** ele consulta seu histórico, **Then** são exibidas apenas as últimas 10 interações em ordem cronológica reversa.
2. **Given** que um administrador autenticado acessa o sistema, **When** ele navega pelas interfaces de administração, **Then** ele visualiza apenas métricas agregadas e itens de curadoria, sem possibilidade de inspecionar o histórico individual de perguntas dos usuários comuns.

---

### Edge Cases

- **Queda de Conexão com o Google Drive**: Se a API do Google Drive estiver indisponível durante a sincronização semanal ou manual, o ciclo deve ser abortado de forma segura, mantendo a base de dados no estado consistente anterior e registrando o erro em log estruturado.
- **Documento Digitalizado sem Camada de Texto (PDF imagem / Scan)**: O pipeline deve tentar extração nativa e, detectando ausência ou insuficiência de texto, ativar automaticamente a camada de OCR sem falhar o processamento do documento.
- **Exclusão Acidental de Arquivo no Google Drive**: Se um documento for apagado por engano de uma das pastas do Drive, a base vetorial não deve ser purgada automaticamente; uma pendência de validação deve ser aberta para o administrador.
- **E-mail Transacional Expirado**: Se o colaborador clicar no link de confirmação, convite ou recuperação de senha após 24 horas, o sistema deve recusar a operação e orientar a solicitação de um novo link.
- **Pergunta Fora do Escopo Institucional ou Ambiguidade Documental**: Quando dois documentos apresentarem instruções conflitantes ou a pergunta não contiver evidências claras, o bot não deve presumir ou inventar uma solução; deve reportar a limitação ao usuário e direcionar para curadoria com a devida taxonomia.
- **Manipulação de Parâmetros de Histórico**: Tentativa de um usuário autenticado acessar o histórico de outro usuário forçando identificadores deve resultar em bloqueio estrito de autorização (acesso negado).

---

## Requirements *(mandatory)*

### Functional Requirements por Módulo

#### Módulo 1: Cadastro e Autenticação
- **Objetivo**: Prover controle de acesso seguro e verificado, garantindo que somente colaboradores autorizados da EMSERH acessem o sistema.
- **Comportamento Esperado**:
  - Registro de novos usuários exclusivo para contas de e-mail corporativas com sufixo `@emserh.ma.gov.br`.
  - Envio automático de e-mail de ativação contendo link temporário de confirmação com validade de 24 horas.
  - Fluxo de login autenticado via serviço de identidade gerenciado (Supabase Auth). A aplicação nunca armazena senhas diretamente.
  - Fluxo de recuperação e redefinição de senha com tokens de uso único e validade estrita de 24 horas.
- **Entradas**: E-mail corporativo (`@emserh.ma.gov.br`), senha compatível com políticas de complexidade, token de ativação/recuperação.
- **Saídas**: Conta registrada em estado pendente, e-mail de confirmação despachado, sessão autenticada (token de acesso seguro) ou mensagem de erro amigável em pt-BR.
- **Regras de Segurança**:
  - Rejeição mandatória no backend de qualquer domínio divergente de `@emserh.ma.gov.br`.
  - Nenhuma credencial de usuário salva no banco operacional da aplicação.
  - Expiração rígida de 24 horas para tokens de ativação e redefinição.
  - Proteção contra tentativas massivas (rate limiting de tentativas de autenticação).
- **Critérios de Aceite**:
  - Usuários com e-mail `@emserh.ma.gov.br` concluem cadastro e ativam a conta com sucesso.
  - Tentativas com e-mails públicos (ex.: `@gmail.com`, `@outlook.com`) são sumariamente bloqueadas com aviso institucional claro.
  - Links com mais de 24 horas de emissão são rejeitados com indicação de reenvio.
- **Casos de Erro**:
  - E-mail fora do domínio corporativo;
  - Tentativa de cadastro com e-mail já existente;
  - Token de confirmação expirado (> 24h) ou adulterado;
  - Credenciais incorretas no login;
  - Bloqueio por excesso de tentativas incorretas consecutivas.
- **Testes Necessários**:
  - Teste automatizado de validação de expressão regular/domínio de e-mail;
  - Teste de ciclo de vida do token (verificação de validade em t < 24h e rejeição em t > 24h);
  - Teste de redefinição de senha com invalidação do token após o primeiro uso;
  - Teste de bloqueio de autenticação por limite de tentativas inválidas.

---

#### Módulo 2: Perfis de Usuário e Administrador (RBAC)
- **Objetivo**: Estabelecer governança rígida de papéis (Role-Based Access Control), isolando tarefas administrativas de privilégios de consulta comum.
- **Comportamento Esperado**:
  - Dois perfis de acesso: **Usuário Comum** e **Administrador**.
  - Usuário Comum pode realizar consultas aos documentos autorizados e visualizar apenas seu histórico pessoal das últimas 10 perguntas; é impedido de acessar painéis e endpoints administrativos.
  - Administrador possui privilégios de gestão de sincronização, curadoria, outros administradores e métricas analíticas agregadas.
  - Existência de um Administrador Principal inicial com capacidade de convidar novos administradores e desativar administradores secundários.
  - Administradores nunca visualizam o histórico regular e nominal de perguntas de usuários comuns.
- **Entradas**: Identidade do usuário na sessão, solicitação de rota/ação, dados de convite de novo administrador (e-mail institucional).
- **Saídas**: Autorização ou negação de acesso (HTTP 403 Forbidden com tela de acesso negado), listagem de administradores ativos para o admin principal.
- **Regras de Segurança**:
  - Princípio do menor privilégio em todas as rotas e controladores;
  - Proibição de auto-promoção de perfil pelo usuário comum;
  - Convite de administrador expira em 24 horas e exige confirmação por e-mail `@emserh.ma.gov.br`;
  - Proibição de desativação do último administrador ativo da instituição.
- **Critérios de Aceite**:
  - Usuário comum é impedido de visualizar qualquer interface ou recurso administrativo;
  - Administrador não possui recurso visual ou programático para espionar histórico nominal de perguntas de usuários comuns;
  - Desativação de um administrador revoga instantaneamente seus privilégios administrativos.
- **Casos de Erro**:
  - Usuário comum tenta acessar rota protegida de admin;
  - Administrador tenta desativar a si próprio sendo o único ativo;
  - Convite de administrador expirado após 24h.
- **Testes Necessários**:
  - Testes de autorização (matriz de permissões: usuário comum vs admin);
  - Teste de fluxo de convite, ativação e desativação de administradores secundários;
  - Teste de integridade impedindo remoção do último administrador ativo;
  - Teste de blindagem do histórico individual de usuários contra consultas do perfil administrador.

---

#### Módulo 3: Conexão com Google Drive
- **Objetivo**: Integrar o sistema ao repositório documental oficial da EMSERH, acessando exclusivamente as duas pastas institucionais autorizadas.
- **Comportamento Esperado**:
  - Conexão autenticada via credencial de serviço (Service Account) configurada estritamente no backend/worker.
  - Delimitação rígida do escopo de leitura para apenas as 2 pastas autorizadas definidas na configuração do sistema.
  - Leitura de metadados dos arquivos contidos nas pastas (ID, nome, data de modificação, tamanho, tipo MIME, link oficial de visualização).
- **Entradas**: Identificadores fixos das 2 pastas do Drive, credencial de serviço (segredo de ambiente).
- **Saídas**: Estrutura padronizada de metadados dos documentos encontrados e fluxo de leitura de conteúdo.
- **Regras de Segurança**:
  - Proibição absoluta de exposição do JSON da Service Account no Git, código ou frontend;
  - Restrição de permissão da conta de serviço para modo somente-leitura nos diretórios autorizados;
  - Bloqueio de navegação fora das 2 pastas parametrizadas.
- **Critérios de Aceite**:
  - O sistema conecta com sucesso e lista apenas arquivos pertencentes às pastas autorizadas;
  - Metadados incluem o link oficial de visualização web do Google Drive para cada documento.
- **Casos de Erro**:
  - Credencial de serviço inválida, revogada ou expirada;
  - Identificador de pasta incorreto ou inacessível;
  - Estouro de limite de requisições (rate limit) da Google Drive API;
  - Falha de conexão de rede externa.
- **Testes Necessários**:
  - Teste de autenticação e comunicação com a Google Drive API através de contrato de interface `DocumentSource`;
  - Teste de isolamento de escopo (rejeição de pastas fora da lista autorizada);
  - Teste de tratamento de rate limit com política de retry e backoff exponencial.

---

#### Módulo 4: Sincronização Incremental
- **Objetivo**: Manter o repositório vetorial alinhado aos documentos do Google Drive de forma eficiente, evitando desperdício de processamento e downloads redundantes.
- **Comportamento Esperado**:
  - Execução programada semanal e execução sob demanda via disparo manual pelo administrador.
  - Comparação incremental de metadados: avalia `file_id` e `modifiedTime` de cada documento contra o inventário persistido (utilizando versão, tamanho ou hash como critérios de desempate se necessário).
  - Arquivos sem alteração são pulados (skip) sem download nem reprocessamento de embeddings.
  - Arquivos novos ou modificados passam pelo fluxo de extração e reindexação.
  - Arquivos removidos ou desaparecidos do Google Drive NÃO são deletados do banco automaticamente; geram pendência formal para auditoria do administrador.
- **Entradas**: Gatilho de execução (agendador cron semanal ou solicitação manual do admin), inventário atual do Drive vs. inventário persistido no banco de dados.
- **Saídas**: Relatório consolidado da sincronização (arquivos pulados, novos processados, atualizados, pendências de remoção e falhas), atualização do estado do inventário.
- **Regras de Segurança**:
  - Execução sob demanda restrita a administradores autenticados;
  - Mecanismo de bloqueio de concorrência (lock) para impedir sincronizações sobrepostas simultâneas;
  - Salvaguarda contra deleções destrutivas não supervisionadas.
- **Critérios de Aceite**:
  - Arquivos inalterados não geram novas chamadas de embedding ou download;
  - Exclusão de arquivo no Drive gera alerta de pendência e mantém o documento na base até decisão humana;
  - Administrador visualiza o resumo quantitativo e os logs da sincronização.
- **Casos de Erro**:
  - Tentativa de iniciar sincronização enquanto outra já estiver em andamento;
  - Falha de conexão no meio da sincronização;
  - Inconsistência de metadados no inventário persistido.
- **Testes Necessários**:
  - Teste unitário e de integração da lógica de comparação incremental (cenários: arquivo novo, idêntico, alterado);
  - Teste de geração de pendência diante de arquivo excluído no Drive;
  - Teste de trava de concorrência contra disparos paralelos simultâneos.

---

#### Módulo 5: Extração de Texto e OCR
- **Objetivo**: Extrair com fidelidade o conteúdo textual e os metadados de localização em documentos institucionais de múltiplos formatos.
- **Comportamento Esperado**:
  - Suporte abrangente aos formatos: PDF (nativo e escaneado), Word (`.docx`), Excel (`.xlsx`) e PowerPoint (`.pptx` com imagens).
  - Estratégia em duas camadas:
    1. Tentativa primária de extração direta de texto nativo;
    2. Fallback automático para Reconhecimento Óptico de Caracteres (OCR) caso o arquivo seja escaneado ou não contenha camada de texto suficiente.
  - Preservação obrigatória de metadados posicionais de origem: número de página (PDF/Word), número do slide (PowerPoint), nome da planilha/aba e referência de célula (Excel).
- **Entradas**: Fluxo binário temporário do documento, tipo MIME e metadados de identificação.
- **Saídas**: Conjunto de blocos de texto extraídos com seus respectivos marcadores estruturais (página, slide, aba, célula).
- **Regras de Segurança**:
  - Processamento em ambiente volátil isolado com descarte imediato do arquivo temporário após a extração;
  - Validação estrita de extensão e cabeçalho do arquivo contra injeção de arquivos maliciosos ou binários executáveis;
  - Limite de memória e tempo máximo de execução por documento.
- **Critérios de Aceite**:
  - Documentos em PDF vetoriais têm texto extraído via parser nativo rápido;
  - Documentos digitalizados acionam OCR e produzem texto inteligível;
  - Células de planilhas e slides mantêm sua referência de localização atrelada ao texto correspondente.
- **Casos de Erro**:
  - Arquivo corrompido ou protegido por senha não informada;
  - Falha de inicialização ou processamento do motor de OCR;
  - Formato de arquivo não homologado;
  - Estouro de tempo (timeout) em arquivos densos.
- **Testes Necessários**:
  - Teste de extração de PDF digitalizado acionando fallback de OCR;
  - Teste de extração de planilhas Excel validando integridade de abas e referências de célula;
  - Teste de extração de apresentações PowerPoint validando numeração de slides;
  - Teste com arquivo protegido por senha (validação de tratamento gracioso de erro e log).

---

#### Módulo 6: Indexação e Embeddings
- **Objetivo**: Gerar representações vetoriais de alta fidelidade a partir dos textos extraídos e estruturar o índice vetorial de forma versionada e segura.
- **Comportamento Esperado**:
  - Divisão do texto em fragmentos (chunks) contextualmente coerentes, mantendo a integridade semântica e os metadados de origem (documento, link do Drive, página/slide/célula).
  - Geração de embeddings utilizando modelo padronizado e explicitamente versionado.
  - Armazenamento em banco vetorial dedicado (Supabase com extensão `pgvector`).
  - Proibição absoluta de misturar embeddings gerados por modelos diferentes ou incompatíveis.
  - Procedimento formal de reindexação total obrigatório sempre que o modelo de embeddings for alterado.
- **Entradas**: Trechos de texto estruturados com metadados de localização e versão do documento.
- **Saídas**: Registros indexados no banco contendo id, identificador do documento, texto do fragmento, metadados de localização, identificador da versão do modelo e vetor numérico.
- **Regras de Segurança**:
  - Restrição de inserção apenas para o processo de worker de backend autorizado;
  - Imutabilidade do identificador de versão do modelo em cada vetor persistido;
  - Isolamento de coleções vetoriais contra corrupção cruzada.
- **Critérios de Aceite**:
  - Cada fragmento indexado preserva a rastreabilidade direta com o documento de origem e sua localização;
  - Vetores gravados correspondem rigorosamente à dimensão e características do modelo ativo;
  - Tentativa de consulta ou inserção com modelo incompatível é rejeitada pelo sistema.
- **Casos de Erro**:
  - Indisponibilidade do provedor de geração de embeddings;
  - Divergência de dimensionalidade vetorial na tentativa de inserção;
  - Falha de conexão ou timeout na escrita no banco relacional/vetorial.
- **Testes Necessários**:
  - Teste de fragmentação textual com validação de preservação de metadados em 100% dos chunks;
  - Teste de controle de versão de embeddings (bloqueio de coexistência desordenada de vetores de modelos distintos);
  - Teste do fluxo de reindexação em lote.

---

#### Módulo 7: Busca Semântica
- **Objetivo**: Localizar com precisão e velocidade os fragmentos documentais mais pertinentes à dúvida formulada pelo colaborador.
- **Comportamento Esperado**:
  - Recebe a pergunta do usuário em português do Brasil;
  - Gera o vetor de embedding da pergunta usando o mesmo modelo ativo da base documental;
  - Realiza consulta de similaridade vetorial (cosseno/distância de produto interno) contra os fragmentos de documentos ativos e respostas administrativas cadastradas;
  - Aplica filtro de limiar mínimo de relevância (score threshold) e limita a um número ótimo de resultados mais relevantes (top-k).
- **Entradas**: Texto da pergunta em linguagem natural, limiar de similaridade e limite de documentos recuperados.
- **Saídas**: Lista classificada de trechos contextuais contendo texto, escore de similaridade e metadados completos de citação.
- **Regras de Segurança**:
  - Sanitização de entrada para prevenir injeções de prompt ou payload malicioso;
  - Restrição de escopo de busca unicamente a documentos em estado ativo e respostas publicadas;
  - Isolamento de documentos em pendência ou desativados.
- **Critérios de Aceite**:
  - Perguntas com termos conceituais equivalentes encontram os documentos institucionais relevantes;
  - Consultas sobre assuntos não cobertos no acervo não ultrapassam o limiar mínimo de similaridade, sinalizando falta de evidência;
  - Respostas administrativas cadastradas com alta relevância são recuperadas com prioridade.
- **Casos de Erro**:
  - Pergunta com conteúdo em branco ou caracteres especiais inválidos;
  - Falha momentânea na geração do embedding da consulta;
  - Falha ou timeout na execução da query vetorial no banco.
- **Testes Necessários**:
  - Teste de acurácia de recuperação semântica em consultas com sinônimos;
  - Teste de validação do limiar de corte para perguntas aleatórias ou fora do acervo da EMSERH;
  - Teste de desempenho da busca vetorial mantendo tempo de resposta ágil.

---

#### Módulo 8: Respostas com Fontes (Grounded Generation)
- **Objetivo**: Sintetizar respostas claras, precisas e estritamente ancoradas nas fontes recuperadas, eliminando alucinações e garantindo auditabilidade direta.
- **Comportamento Esperado**:
  - O bot responde **exclusivamente em português do Brasil (pt-BR)**.
  - Nunca inventa, supõe ou alucina informações.
  - Se houver evidência documental suficiente: sintetiza a resposta incorporando as fontes consultadas. Para cada fonte citada, exibe obrigatoriamente:
    1. Nome do documento;
    2. Link direto de visualização no Google Drive;
    3. Página (quando aplicável);
    4. Slide, planilha ou célula (quando aplicável).
  - Suporta a combinação de múltiplas fontes na mesma resposta.
  - Se NÃO houver evidência documental suficiente: emite a mensagem padrão transparente informando que a informação não foi localizada nos documentos ativos e que a dúvida foi encaminhada para curadoria da administração.
  - O sistema **nunca envia o arquivo físico/binário** ao usuário; envia exclusivamente o link de acesso no Google Drive.
- **Entradas**: Pergunta do usuário, fragmentos documentais recuperados com seus metadados de localização e contexto de curadoria.
- **Saídas**: Resposta textual estruturada em pt-BR com referências clicáveis e rastreáveis, ou declaração explícita de insuficiência informacional e aviso de curadoria.
- **Regras de Segurança**:
  - Blindagem do prompt do sistema contra tentativas de jailbreak, desvio de persona e extração de instruções internas;
  - Validação da resposta gerada contra links e fontes inventadas (grounding check);
  - Bloqueio programático de links que apontem para fora dos domínios oficiais autorizados do Google Drive;
  - Proibição de rotas de download de arquivos binários no frontend ou backend.
- **Critérios de Aceite**:
  - 100% das respostas afirmativas exibem link para o Google Drive e o detalhamento de localização (página/slide/célula);
  - Respostas com evidência insuficiente acionam a mensagem padrão institucional e encaminhamento à curadoria;
  - Nenhuma resposta contém arquivos binários anexados ou opções de download direto.
- **Casos de Erro**:
  - Timeout ou indisponibilidade temporária do provedor de LLM;
  - Estouro da janela de contexto de tokens;
  - Falha de formatação na síntese da resposta.
- **Testes Necessários**:
  - Teste de geração com citação de múltiplas fontes distintas;
  - Teste de bloqueio de alucinação (pergunta formulada para induzir resposta falsa deve retornar aviso de evidência insuficiente);
  - Teste de formatação e integridade dos links do Google Drive;
  - Teste de ausência de mecanismo de download de arquivo.

---

#### Módulo 9: Feedback e Curadoria
- **Objetivo**: Habilitar a avaliação do usuário e permitir que os administradores corrijam desvios, supram omissões e alimentem a base com respostas oficiais.
- **Comportamento Esperado**:
  - Usuários podem sinalizar feedback positivo ou negativo para cada resposta recebida.
  - Perguntas não respondidas por falta de evidência ou que receberem feedback negativo são enviadas automaticamente para a fila de curadoria administrativa.
  - Administradores acessam a fila de curadoria e classificam a ocorrência obrigatoriamente sob a taxonomia oficial:
    1. Informação ausente;
    2. Documento ambíguo ou conflitante;
    3. Erro de interpretação do bot;
    4. Documento não processado ou não encontrado.
  - Administrador pode redigir e aprovar uma resposta oficial.
  - A resposta aprovada pelo administrador é **publicada imediatamente** na base de conhecimento e passa a ser retornada com prioridade em perguntas idênticas ou semanticamente similares.
- **Entradas**: Avaliação de feedback do usuário (positivo/negativo), questionamento em fila de curadoria, resposta do administrador e taxonomia selecionada.
- **Saídas**: Item registrado na fila de curadoria, atualização de status (pendente, aprovado, arquivado), resposta administrativa publicada e indexada.
- **Regras de Segurança**:
  - Fila de curadoria e tela de resposta acessíveis unicamente por administradores;
  - Registro de auditoria contendo data, hora e identificação do administrador responsável pela curadoria;
  - O administrador visualiza o teor da pergunta e da resposta, mas sem violação da privacidade dos dados de navegação pessoal do usuário.
- **Critérios de Aceite**:
  - Feedback negativo ou resposta sem evidência reflete imediatamente na fila de curadoria;
  - Classificação do administrador restringe-se estritamente às 4 opções padronizadas;
  - Resposta salva pelo administrador passa a responder consultas análogas de forma imediata.
- **Casos de Erro**:
  - Envio repetido de múltiplos feedbacks para a mesma mensagem;
  - Tentativa de publicação de resposta curada vazia ou sem seleção de taxonomia;
  - Falha ao persistir a resposta curada no repositório de conhecimento.
- **Testes Necessários**:
  - Teste de direcionamento automático de pergunta sem evidência para curadoria;
  - Teste de validação dos 4 tipos de taxonomia obrigatórios;
  - Teste de ciclo completo: curadoria -> publicação de resposta -> nova busca recuperando a resposta do administrador.

---

#### Módulo 10: Histórico das 10 Últimas Perguntas
- **Objetivo**: Permitir ao colaborador rever suas dúvidas recentes com agilidade, preservando a confidencialidade e a privacidade de suas consultas.
- **Comportamento Esperado**:
  - Cada usuário comum autenticado tem acesso a uma visão contendo exclusivamente suas últimas 10 perguntas e respectivas respostas geradas, ordenadas da mais recente para a mais antiga.
  - Perguntas anteriores à décima deixam de ser listadas para o usuário.
  - Administradores **não têm permissão nem visibilidade** para inspecionar o histórico individual de perguntas de usuários comuns.
- **Entradas**: Identificador do usuário autenticado na sessão.
- **Saídas**: Coleção ordenada de até 10 registros contendo pergunta, data/hora, resposta obtida e fontes citadas.
- **Regras de Segurança**:
  - Isolamento obrigatório de dados no nível de linha (Row Level Security / RLS) no banco;
  - Proibição absoluta de acesso administrativo a endpoints ou visualizações de histórico individual de terceiros;
  - Sessão do usuário autenticada obrigatória para consulta do recurso.
- **Critérios de Aceite**:
  - Usuário visualiza no máximo 10 perguntas, correspondentes estritamente às suas próprias interações;
  - Nenhuma consulta ou manipulação administrativa permite abrir o histórico nominal regular de outro servidor.
- **Casos de Erro**:
  - Usuário sem nenhuma pergunta realizada (retorna lista vazia sem erro);
  - Tentativa de passar identificador de outro usuário como parâmetro na requisição (retorna 403 Forbidden);
  - Falha de conexão na leitura do histórico.
- **Testes Necessários**:
  - Teste de limite estrito de 10 itens no histórico (ao inserir 11 itens, apenas os 10 mais recentes são retornados);
  - Teste de isolamento entre usuários (Usuário A não enxerga histórico do Usuário B);
  - Teste de rejeição de leitura de histórico nominal por credencial de administrador.

---

#### Módulo 11: E-mails Transacionais via Resend
- **Objetivo**: Garantir a entrega confiável e padronizada de mensagens transacionais cruciais de segurança e administração do sistema.
- **Comportamento Esperado**:
  - Disparo de e-mails para três eventos transacionais:
    1. Confirmação de novo cadastro institucional;
    2. Redefinição e recuperação de senha;
    3. Convite de novo administrador institucional.
  - Todos os e-mails contêm remetente institucional, comunicação clara em português do Brasil e link seguro com tempo de expiração fixado em 24 horas.
  - Integração realizada através de serviço transacional homologado (Resend).
- **Entradas**: Tipo do evento, endereço de e-mail do destinatário (`@emserh.ma.gov.br`), token de validação de uso único.
- **Saídas**: Mensagem enviada via API transacional com identificador de entrega (delivery ID) e registro de log operacional.
- **Regras de Segurança**:
  - Chave de API do provedor Resend mantida exclusivamente como segredo de ambiente no backend;
  - Bloqueio de disparo de e-mails para endereços fora do domínio `@emserh.ma.gov.br`;
  - Links com validade máxima e irrevogável de 24 horas;
  - Sanitização de parâmetros para evitar injeção de cabeçalhos de e-mail.
- **Critérios de Aceite**:
  - Mensagens chegam à caixa corporativa com formatação adequada e link funcional;
  - Links utilizados após 24 horas de emissão são invalidados pelo sistema;
  - Disparos para e-mails não autorizados são bloqueados antes do consumo da API.
- **Casos de Erro**:
  - Falha de autenticação ou rate limit na API do Resend;
  - Domínio de e-mail destinatário rejeitado pela regra de segurança;
  - E-mail devolvido (bounce) por caixa postal inexistente.
- **Testes Necessários**:
  - Teste de integração do despachante de e-mails transacionais com mock do provedor;
  - Teste de expiração estrita de links em 24 horas;
  - Teste de bloqueio de destinatários com domínios externos.

---

#### Módulo 12: Dashboard Administrativo Futuro (Preparação e Modelagem de Dados)
- **Objetivo**: Estruturar os modelos e agregações de dados operacionais para suportar relatórios analíticos futuros, mantendo disciplina de escopo (YAGNI) e sem construir telas complexas neste momento.
- **Comportamento Esperado**:
  - O sistema deve persistir eventos e agregadores analíticos sem identificação nominal do usuário:
    - Quantitativo total de perguntas realizadas no período;
    - Volume de perguntas respondidas com sucesso vs. encaminhadas para curadoria;
    - Quantitativo de feedbacks positivos e negativos;
    - Distribuição de ocorrências por categoria da taxonomia de curadoria;
    - Tempo médio de processamento e latência de respostas.
  - A interface gráfica detalhada do dashboard NÃO é construída nesta fase; apenas a camada de dados e endpoints de agregação são concebidos.
- **Entradas**: Eventos operacionais gerados pelo uso contínuo da aplicação.
- **Saídas**: Vistas e esquemas de dados agregados, anônimos e sumarizados disponíveis para consumo analítico futuro.
- **Regras de Segurança**:
  - Nenhuma métrica administrativa pode expor o nome, e-mail ou identidade do servidor que fez a pergunta;
  - Acesso a tabelas/visões agregadas restrito a perfis autenticados como administrador.
- **Critérios de Aceite**:
  - Métricas refletem os totais acumulados sem depender de cruzamento com tabelas nominais de histórico pessoal;
  - Modelo de dados está normalizado e pronto para que telas futuras sejam construídas sem retrabalho no banco de dados.
- **Casos de Erro**:
  - Inconsistência na agregação por falha de registro de evento;
  - Tentativa de consulta de dados analíticos por usuário comum (bloqueio 403).
- **Testes Necessários**:
  - Teste de agregação dos contadores analíticos (perguntas, feedbacks, curadorias);
  - Teste de anonimização (verificação de que nenhuma consulta analítica expõe identificadores pessoais);
  - Teste de restrição de permissão de acesso a dados sumarizados.

---

#### Módulo 13: Preparação para WhatsApp Futuro (Arquitetura Desacoplada de Canais)
- **Objetivo**: Garantir que o núcleo de inteligência institucional opere de forma totalmente independente da interface web, preparado para futuros canais de atendimento (WhatsApp) sem implementar o conector agora.
- **Comportamento Esperado**:
  - A lógica de orquestração de perguntas, busca semântica, geração de respostas e curadoria reside em serviços desacoplados.
  - A comunicação externa obedece a um contrato abstrato (`ChannelAdapter`), padronizando o ciclo:
    1. Entrada da mensagem e metadados de sessão do canal;
    2. Processamento neutro pelo orquestrador de conhecimento;
    3. Retorno padronizado contendo o texto gerado, lista estruturada de fontes e links do Google Drive.
  - Nenhum cliente, webhook ou biblioteca de WhatsApp é implementada nesta etapa (YAGNI).
- **Entradas**: Mensagem de texto neutra, identificador de canal e identificador de conversa/usuário no canal.
- **Saídas**: Resposta estruturada neutra (texto em pt-BR, fontes citadas com URLs do Google Drive e marcadores de localização).
- **Regras de Segurança**:
  - Cada adaptador de canal é responsável por autenticar e validar as mensagens de seu meio antes de repassar ao orquestrador central;
  - O núcleo de processamento não confia em dados não sanitizados de adaptadores.
- **Critérios de Aceite**:
  - O serviço de perguntas e respostas pode ser invocado por qualquer implementação de `ChannelAdapter` sem alteração de uma única linha no motor de busca ou RAG;
  - O canal Web atual atua estritamente como uma implementação desse contrato.
- **Casos de Erro**:
  - Mensagem enviada fora do protocolo estabelecido pela interface abstrata;
  - Falha na entrega da resposta pelo canal contratado.
- **Testes Necessários**:
  - Teste de contrato da interface `ChannelAdapter` validando isolamento da camada de orquestração;
  - Teste garantindo ausência de acoplamento com objetos de requisição HTTP específicos do framework web na camada de domínio.

---

### Key Entities *(include if feature involves data)*

- **Usuario (User)**:
  - Representa o servidor da EMSERH autenticado no sistema.
  - Atributos principais: Identificador único, e-mail corporativo (`@emserh.ma.gov.br`), perfil de acesso (Usuário Comum ou Administrador), estado da conta (ativa, pendente, desativada), data de cadastro e data do último acesso.

- **DocumentoInstitucional (Institutional Document)**:
  - Representa um arquivo corporativo mantido no Google Drive oficial.
  - Atributos principais: Identificador único, `file_id` do Google Drive, pasta de origem autorizada, nome do arquivo, tipo de mídia (MIME type), link oficial de visualização, carimbo de modificação (`modifiedTime`), versão, tamanho, hash e estado de integridade (ativo, pendência de exclusão).

- **FragmentoDocumental (Document Chunk)**:
  - Representa a menor unidade semântica de texto extraída de um documento institucional.
  - Atributos principais: Identificador único, referência ao documento de origem, texto do trecho, metadados de localização (número da página, número do slide, nome da planilha e célula), identificador da versão do modelo de embeddings e vetor de embedding.

- **InteracaoConsulta (Query Interaction)**:
  - Representa a consulta formulada pelo usuário e a resposta produzida pelo sistema.
  - Atributos principais: Identificador único, referência ao usuário autor, texto da pergunta, resposta fornecida em pt-BR, fontes referenciadas (documento, página/slide/célula, link Drive), indicador de evidência suficiente (sim/não), nota de feedback (positivo/negativo/neutro) e carimbo de data/hora.

- **ItemCuradoria (Curatorship Item)**:
  - Representa uma ocorrência que demanda tratamento e intervenção da administração da EMSERH.
  - Atributos principais: Identificador único, referência à interação de consulta de origem, motivo do encaminhamento (falta de evidência, feedback negativo, documento desaparecido), taxonomia atribuída (Informação ausente, Documento ambíguo/conflitante, Erro de interpretação, Documento não processado/encontrado), status (pendente, aprovado, descartado), resposta curada elaborada, identificador do administrador responsável e data de publicação.

- **HistoricoUsuario (User Recent History)**:
  - Visão isolada e estritamente truncada às 10 consultas mais recentes do colaborador para exibição em sua interface privada.
  - Vinculada estritamente ao identificador do usuário sob política de Row Level Security.

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% dos cadastros são validados contra o domínio institucional `@emserh.ma.gov.br`, rejeitando 100% de domínios externos ou públicos.
- **SC-002**: 100% das respostas geradas pelo assistente com base documental exibem explicitamente o link oficial do Google Drive e os metadados de localização (página, slide ou planilha/célula).
- **SC-003**: 0% de ocorrência de alucinações em tópicos sem fundamentação documental: em 100% dos casos de evidência insuficiente, o assistente declara formalmente a falta de dados e direciona a dúvida para a curadoria.
- **SC-004**: 0% de arquivos binários ou físicos transmitidos diretamente pelo sistema ao usuário, disponibilizando exclusivamente links oficiais para visualização no Google Drive.
- **SC-005**: 100% dos links transacionais (confirmação de conta, redefinição de senha e convite de administrador) expiram e deixam de ser válidos após 24 horas de emissão.
- **SC-006**: O tempo total de resposta para consultas dos colaboradores é inferior a 4 segundos para 90% das requisições em condições normais de operação.
- **SC-007**: A sincronização incremental pula 100% dos arquivos do Google Drive que não apresentaram alteração em seus metadados (`file_id` e `modifiedTime`), poupando 100% de downloads e recálculos desnecessários de vetores nesses itens.
- **SC-008**: 100% dos arquivos removidos do Google Drive são retidos na base de dados com abertura de chamado de pendência para avaliação do administrador, com 0% de deleção acidental automática.
- **SC-009**: Respostas elaboradas e salvas pelo administrador na curadoria tornam-se imediatamente ativas, sendo recuperadas com prioridade em até 1 segundo após publicação.
- **SC-010**: 100% dos colaboradores conseguem visualizar no máximo suas 10 últimas perguntas, enquanto administradores têm 0% de acesso ao histórico individual regular dos usuários comuns.

---

## Assumptions

- **Acesso e Permissões do Google Drive**: As duas pastas oficiais da EMSERH no Google Drive já estão configuradas com permissão de leitura concedida à conta de serviço dedicada (Service Account).
- **Ambiente de Identidade e Banco**: Supabase está disponível para prover tanto o motor de autenticação (Supabase Auth) quanto o banco de dados PostgreSQL com extensão `pgvector`.
- **Serviço de E-mails Transacionais**: O domínio institucional possui as entradas DNS apropriadas (SPF, DKIM) configuradas para permitir envios confiáveis através do serviço Resend.
- **Domínio Institucional**: Todos os colaboradores legítimos da EMSERH dispõem de endereço de e-mail ativo terminado exatamente em `@emserh.ma.gov.br`.
- **Escopo e Disciplina de Desenvolvimento (YAGNI)**: Nenhuma interface para WhatsApp nem telas visuais complexas de dashboard analítico serão criadas nesta fase; a arquitetura apenas garante os contratos e a modelagem de dados para que sejam plugados futuramente sem impacto no núcleo.
