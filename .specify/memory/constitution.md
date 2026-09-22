<!--
SYNC IMPACT REPORT
==================
- Version change: 0.0.0 (template) → 1.0.0
- Modified principles:
  - PRINCIPLE_1_NAME → I. Resposta Baseada em Evidências e Zero Alucinação (Groundedness)
  - PRINCIPLE_2_NAME → II. Rastreabilidade com Citação de Fontes e Não Envio de Arquivos (Citations & Access)
  - PRINCIPLE_3_NAME → III. Autenticação, Controle de Acesso e Privacidade Estrita (Auth, RBAC & Privacy)
  - PRINCIPLE_4_NAME → IV. Ingestão Incremental Resiliente e Proteção do Conhecimento (Drive ETL Pipeline)
  - PRINCIPLE_5_NAME → V. Modularidade, Interfaces Próprias e Neutralidade de Provedores (Architecture & Pluggability)
- Added principles & sections:
  - PRINCIPLE VI. Curadoria Administrativa e Ciclo Fechado de Respostas (Curatorship & Learning)
  - PRINCIPLE VII. Isolamento Rigoroso de Credenciais e Segredos (Secrets & Security)
  - SECTION_2: Restrições Tecnológicas e Diretrizes de Escopo
  - SECTION_3: Qualidade, Observabilidade e Práticas de Engenharia
- Removed sections: Nenhuma.
- Follow-up TODOs: Nenhum. Todos os marcadores foram concretizados com base nos requisitos institucionais.
-->

# Bot Institucional EMSERH Constitution

## Core Principles

### I. Resposta Baseada em Evidências e Zero Alucinação (Groundedness)
- O assistente deve responder **exclusivamente em português do Brasil (pt-BR)**.
- O bot **nunca deve inventar informações, inferir fatos não suportados ou alucinar**.
- A base de conhecimento para geração de respostas é restrita e delimitada estritamente a:
  1. Documentos institucionais ativos localizados nas duas pastas autorizadas do Google Drive;
  2. Respostas validadas e publicadas pelo administrador.
- Quando não houver evidência documental ou administrativa suficiente, o bot **deve informar expressa e claramente** que não encontrou informação suficiente e **enviar automaticamente a pergunta para a fila de curadoria administrativa**.
- *Rationale*: Garante segurança institucional, precisão técnica e conformidade jurídica das respostas fornecidas aos colaboradores da EMSERH.

### II. Rastreabilidade com Citação de Fontes e Não Envio de Arquivos (Citations & Access)
- Toda resposta gerada deve exibir as fontes documentais utilizadas, contendo obrigatoriamente:
  - Nome do documento;
  - Link direto para visualização no Google Drive;
  - Página (quando aplicável);
  - Slide, planilha ou célula (quando aplicável).
- O sistema **pode e deve utilizar múltiplas fontes** na mesma resposta quando a pergunta exigir complementaridade documental.
- O sistema **nunca deve enviar o arquivo físico/binário ao usuário**; deve disponibilizar unicamente o link do Google Drive para acesso na nuvem.
- *Rationale*: Previne vazamento ou tráfego indevido de anexos pesados, preserva a política de permissões de arquivo do Google Workspace corporativo e viabiliza a auditabilidade direta da informação.

### III. Autenticação, Controle de Acesso e Privacidade Estrita (Auth, RBAC & Privacy)
- O acesso ao sistema ocorre via web protegida por autenticação obrigatória via **Supabase Auth**. Nenhuma senha é manipulada ou armazenada diretamente pela aplicação.
- O cadastro é restrito exclusivamente a endereços de e-mail corporativos terminados em `@emserh.ma.gov.br`.
- Links de confirmação de cadastro, recuperação de senha e convite de administrador expiram impreterivelmente após **24 horas**.
- Controle de acesso baseado em papéis (RBAC):
  - **Usuários comuns**: Podem consultar todos os documentos autorizados e visualizar apenas o seu próprio histórico das últimas 10 perguntas individuais; são estritamente impedidos de acessar a área administrativa.
  - **Administrador**: Gerencia administradores (convidar/desativar a partir de um administrador principal inicial), parametriza sincronizações e opera a curadoria.
- **Privacidade do colaborador**: O administrador **não tem acesso ao histórico de conversas individuais dos usuários**. O painel administrativo tem visibilidade restrita a perguntas caídas em curadoria, feedbacks negativos e métricas agregadas do dashboard.
- *Rationale*: Cumprimento da LGPD, respeito à privacidade interna dos servidores e garantia de integridade nas operações administrativas.

### IV. Ingestão Incremental Resiliente e Proteção do Conhecimento (Drive ETL Pipeline)
- A fonte oficial e primária dos documentos institucionais é o Google Drive (restrito a duas pastas autorizadas).
- A sincronização ocorre periodicamente **uma vez por semana** e pode ser disparada manualmente a qualquer momento pelo administrador.
- A ingestão é estritamente incremental: arquivos existentes e sem alteração devem ser pulados mediante comparação de `file_id` e `modifiedTime` (recorrendo a versão, tamanho ou hash quando necessário), evitando download, parsing e geração de embeddings desnecessários.
- **Proteção contra perdas acidentais**: Arquivos removidos ou desaparecidos do Google Drive **nunca são excluídos automaticamente da base vetorial/textual**; devem gerar uma notificação de pendência para validação manual do administrador.
- Pipeline de extração híbrido e resiliente:
  - A extração nativa de texto é sempre a primeira tentativa;
  - OCR atua como segunda camada de fallback obrigatória quando o arquivo for escaneado ou não contiver texto suficiente;
  - Suporte homologado aos formatos: PDF, PDF com imagens, Word (.docx), Excel (.xlsx) e PowerPoint (.pptx com imagens);
  - Preservação estrita de metadados de localização de origem (página, slide, aba/planilha e célula).
- *Rationale*: Otimização drástica de custos computacionais e de APIs, robustez contra falhas de rede e salvaguarda do acervo histórico institucional.

### V. Modularidade, Interfaces Próprias e Neutralidade de Provedores (Architecture & Pluggability)
- O backend deve ser desenvolvido em **Python** e executado isoladamente em containers **Docker**.
- A arquitetura do sistema deve manter separação física e lógica entre: Frontend, Backend (API), Worker assíncrono, Banco de dados e Provedores externos.
- Adoção de contratos de abstração (Interfaces/Protocolos formais em Python) para:
  - `LLMProvider`
  - `EmbeddingProvider`
  - `DocumentExtractor`
  - `DocumentSource`
  - `ChannelAdapter`
- O provedor inicial de LLM para geração de respostas deve ser gratuito ou de baixo custo, sem dependência mandatória de plataformas proprietárias onerosas. O provedor deve ser intercambiável via configuração de ambiente (`.env`), sem reescrita do serviço de perguntas e respostas.
- Os modelos de embeddings devem ser rigidamente versionados no banco de dados; é proibida a mescla de vetores gerados por modelos distintos. Qualquer substituição do modelo de embedding exige reindexação global controlada.
- Componentes de infraestrutura base: Supabase (PostgreSQL + pgvector) para armazenamento relacional e vetorial; Resend para disparo de e-mails transacionais.
- *Rationale*: Prevenção de vendor lock-in, flexibilidade para adotar novos modelos ou soluções locais e manutenção de alta coesão e baixo acoplamento.

### VI. Curadoria Administrativa e Ciclo Fechado de Respostas (Curatorship & Learning)
- Toda pergunta que não obtiver resposta por falta de evidência, ou que receber feedback negativo do usuário, é automaticamente direcionada para a fila de curadoria.
- As ocorrências na curadoria devem ser categorizadas com taxonomia padronizada:
  1. Informação ausente;
  2. Documento ambíguo ou conflitante;
  3. Erro de interpretação do bot;
  4. Documento não processado ou não encontrado.
- Respostas revisadas ou formuladas pelo administrador são publicadas imediatamente e passam a ter prioridade na base de conhecimento para consultas idênticas ou análogas.
- *Rationale*: Estabelece um processo de melhoria contínua da qualidade das respostas com intervenção humana qualificada.

### VII. Isolamento Rigoroso de Credenciais e Segredos (Secrets & Security)
- Nenhuma credencial, token de API, senha, arquivo de configuração de segredos (`.env`) ou chave de conta de serviço (Service Account JSON) pode ser versionada no Git, exposta no código-fonte ou enviada ao frontend.
- O arquivo JSON da conta de serviço do Google Drive deve ser tratado com nível máximo de criticidade, residindo unicamente em ambiente seguro do backend/worker.
- *Rationale*: Mitigação de riscos de invasão, conformidade com políticas de segurança da informação da administração pública e contenção de vazamentos de privilégios.

## Restrições Tecnológicas e Diretrizes de Escopo

- **Stack Tecnológica Homologada**:
  - Backend: Python com framework moderno, tipagem estrita e execução conteinerizada em Docker;
  - Banco de Dados: Supabase (PostgreSQL com extensão `pgvector`);
  - Autenticação: Supabase Auth (e-mails restritos a `@emserh.ma.gov.br`);
  - Envio Transacional: Resend;
  - Extração Documental: Bibliotecas nativas para PDF/Office combinadas com motor de OCR para camada de fallback;
  - Armazenamento Primário: Google Drive API (2 pastas autorizadas).
- **Diretrizes de Escopo (Princípio YAGNI / Non-Scope)**:
  - Não implementar integração ativa com WhatsApp neste momento; apenas manter o backend preparado arquiteturalmente via `ChannelAdapter`;
  - Não implementar dashboard analítico completo neste momento; preparar apenas os modelos e agregações de dados para futura construção da interface;
  - Nenhuma funcionalidade não aprovada explicitamente deve ser implementada no código ou no planejamento.

## Qualidade, Observabilidade e Práticas de Engenharia

- **Observabilidade Estruturada**: O sistema deve registrar logs estruturados para auditoria e monitoramento, incluindo:
  - Erros de extração e processamento de documentos;
  - Estouro de limites de taxa de requisições (rate limits de LLMs ou APIs do Google);
  - Falhas no mecanismo de OCR;
  - Interrupções ou erros durante o ciclo de sincronização;
  - Indisponibilidade de provedores externos (Supabase, Resend, Provedor de LLM).
- **Testes Automatizados Obrigatórios**: Cobertura de testes de unidade e integração para fluxos críticos, tais como:
  - Validação estrita do domínio de e-mail `@emserh.ma.gov.br`;
  - Isolamento de papéis e políticas de RBAC;
  - Expiração de links em 24 horas;
  - Pipeline de RAG: garantia de citação de fontes, fallback em falta de evidência e bloqueio de respostas sem fundamento documental.
- **Reprodutibilidade e Operações**:
  - Todo o ecossistema deve possuir documentação técnica completa: `README.md`, `.env.example` exaustivo, `Dockerfile`, `docker-compose.yml` e guia de contingência e restauração de serviços.

## Governance

- **Precedência**: Esta constituição é a referência suprema para decisões arquiteturais, de produto e de código no projeto "Bot Institucional EMSERH". Nenhuma solicitação pontual ou preferência de implementação pode violar os princípios aqui estabelecidos.
- **Processo de Emendas**: Qualquer alteração nestes princípios exige documentação formal da justificativa, avaliação de impacto em componentes existentes e atualização de versão conforme o Versionamento Semântico (SemVer):
  - **MAJOR**: Alteração estrutural de princípios pétreos (ex.: mudança no modelo de privacidade, afrouxamento da regra de alucinação ou quebra de interfaces fundamentais);
  - **MINOR**: Inclusão de novas diretrizes operacionais, canais ou capacidades que expandam a governança sem invalidar as regras atuais;
  - **PATCH**: Correções redacionais, formatação, esclarecimentos conceituais sem impacto comportamental.
- **Verificação Contínua**: Toda especificação funcional gerada via `/speckit-specify`, plano técnico em `/speckit-plan`, checklist ou implementação de código deve ser formalmente validada contra as regras desta constituição antes de sua conclusão.

**Version**: 1.0.0 | **Ratified**: 2026-09-15 | **Last Amended**: 2026-09-15
