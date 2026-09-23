import React, { useState, useRef, useEffect } from 'react';
import { useAuth } from '../context/AuthContext';
import { api, ChatQueryResponse, SourceCitation } from '../services/api';
import { Modal } from '../components/Modal';
import {
  Send,
  Sparkles,
  Bot,
  User,
  Flag,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  ArrowRight,
  Copy,
  Check,
  Clock,
} from 'lucide-react';

export interface ChatInteraction {
  id: string;
  query: string;
  queryTimestamp: string;
  answer: string;
  answerTimestamp: string;
  ragData: ChatQueryResponse;
  flagged?: boolean;
}

const QUICK_PROMPTS = [
  'Qual é o objetivo do Sistema de Gestão da Qualidade (SGQ)?',
  'Quais os prazos para prestação de contas de viagens institucionais?',
  'Qual o procedimento para revisão de documentos e portarias?',
  'Como funciona o processo de aquisição emergencial de insumos?',
];

const MAX_HISTORY = 5;

const renderMarkdownInline = (text: string): React.ReactNode[] =>
  text.split(/(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g).map((part, index) => {
    const bold = part.match(/^\*\*(.+)\*\*$/);
    if (bold) return <strong key={index}>{bold[1]}</strong>;

    const link = part.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
    if (link) {
      return (
        <a key={index} href={link[2]} target="_blank" rel="noreferrer">
          {link[1]}
        </a>
      );
    }

    return <React.Fragment key={index}>{part}</React.Fragment>;
  });

const MarkdownResponse: React.FC<{ content: string }> = ({ content }) => (
  <div className="response-markdown">
    {content.split(/\n{2,}/).map((paragraph, index) => (
      <p key={index}>
        {paragraph.split('\n').map((line, lineIndex) => (
          <React.Fragment key={lineIndex}>
            {lineIndex > 0 && <br />}
            {renderMarkdownInline(line)}
          </React.Fragment>
        ))}
      </p>
    ))}
  </div>
);

const stripProvenanceFromAnswer = (content: string): string =>
  content
    .replace(/\s*\*?Fonte\s*:\s*[^\n*]+\*?/gi, '')
    .replace(/\s*\((?:conforme|documento|fonte)[^)]*\)\.?/gi, '')
    .replace(/\s*\[\d+\]/g, '')
    .replace(/\*{1,3}/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim();

const selectVisibleSources = (sources: SourceCitation[]): SourceCitation[] => {
  return sources.filter((source) => source.support_status === 'verified').filter((source, index, all) =>
    index === all.findIndex((candidate) =>
      candidate.file_name === source.file_name &&
      (candidate.url || candidate.link || candidate.web_view_link) === (source.url || source.link || source.web_view_link)
    )
  );
};
const getCuratedSourceLabel = (ragData: ChatQueryResponse): string | null => {
  const data = ragData as ChatQueryResponse & {
    curation_reviewer_name?: string;
    curation_reviewer_sector?: string;
  };
  const visibleSources = selectVisibleSources(data.sources || []);
  const curatedSource = visibleSources.length > 0 && visibleSources.every((source) => source.is_curated);
  if (!data.curation_item_id || !curatedSource) return null;
  const reviewer = data.curation_reviewer_name && data.curation_reviewer_sector
    ? `Avaliado e Respondido por ${data.curation_reviewer_name} - ${data.curation_reviewer_sector}`
    : 'Avaliado e Respondido por curador institucional';
  return `Base de Conhecimento Curada - DEPGI · ${reviewer}`;
};

export const ChatScreen: React.FC = () => {
  const { token, user } = useAuth();
  const [query, setQuery] = useState('');
  const [interactions, setInteractions] = useState<ChatInteraction[]>([]);
  const [loading, setLoading] = useState(false);
  const [pendingQuery, setPendingQuery] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successToast, setSuccessToast] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Modal de Sinalização
  const [flagModalOpen, setFlagModalOpen] = useState(false);
  const [selectedInteractionForFlag, setSelectedInteractionForFlag] = useState<ChatInteraction | null>(null);
  const [flagLoading, setFlagLoading] = useState(false);


  // Referência para auto-scroll estilo ChatGPT
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const scrollToBottom = () => {
    if (typeof messagesEndRef.current?.scrollIntoView === 'function') {
      messagesEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  };

  useEffect(() => {
    scrollToBottom();
  }, [interactions, loading, pendingQuery]);
  const handleCopy = (id: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const executeQuery = async (queryText: string) => {
    if (!queryText.trim() || loading || !token) return;

    const currentQuery = queryText.trim();
    setQuery('');
    setErrorMsg(null);
    setPendingQuery(currentQuery);
    setLoading(true);

    try {
      const response = await api.queryChat(currentQuery, token);
      const newInteraction: ChatInteraction = {
        id: `interaction-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        query: currentQuery,
        queryTimestamp: new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }),
        answer: response.answer,
        answerTimestamp: new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }),
        ragData: response,
      };

      setInteractions((prev) => {
        const next = [...prev, newInteraction];
        if (next.length > MAX_HISTORY) {
          return next.slice(next.length - MAX_HISTORY);
        }
        return next;
      });
    } catch (err: any) {
      if (err.name === 'AbortError' || err.status === 408 || (typeof err.message === 'string' && err.message.includes('Tempo limite'))) {
        setErrorMsg('O serviço demorou muito para responder. Tempo limite excedido. Por favor, tente novamente.');
      } else {
        setErrorMsg(err.message || 'Ocorreu um erro ao consultar o assistente institucional.');
      }
    } finally {
      setLoading(false);
      setPendingQuery(null);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    executeQuery(query);
  };

  const handleOpenFlagModal = (interaction: ChatInteraction) => {
    setSelectedInteractionForFlag(interaction);
    setFlagModalOpen(true);
  };

  const handleConfirmFlag = async () => {
    if (!selectedInteractionForFlag || !token) return;

    setFlagLoading(true);
    try {
      await api.flagResponse(selectedInteractionForFlag.query, token, selectedInteractionForFlag.answer);

      setInteractions((prev) =>
        prev.map((item) => (item.id === selectedInteractionForFlag.id ? { ...item, flagged: true } : item))
      );

      setSuccessToast('Resposta sinalizada com sucesso! A equipe de curadoria analisará o apontamento.');
      setTimeout(() => setSuccessToast(null), 5000);
      setFlagModalOpen(false);
    } catch (err: any) {
      setErrorMsg(err.message || 'Falha ao enviar sinalização para a curadoria.');
    } finally {
      setFlagLoading(false);
    }
  };

  return (
    <div className="chat-gpt-container">
      {/* Alertas de Erro ou Sucesso Fixados no Topo da Área */}
      {errorMsg && (
        <div className="alert-box alert-error" style={{ marginBottom: '8px' }} role="alert">
          <AlertTriangle size={18} />
          <span>{errorMsg}</span>
        </div>
      )}

      {successToast && (
        <div className="alert-box alert-success" style={{ marginBottom: '8px' }} role="status">
          <CheckCircle2 size={18} />
          <span>{successToast}</span>
        </div>
      )}

      {/* Área Central Rolável de Mensagens */}
      <div className="chat-messages-viewport" id="chat-messages-container">
        {interactions.length === 0 && !loading ? (
          /* Estado Inicial Vazio com Apresentação Centralizada e Sugestões */
          <div className="chat-empty-welcome">
            <div className="brand-logo-pill" style={{ width: '48px', height: '48px', marginBottom: '16px' }}>
              <Sparkles size={22} color="#a3cf65" />
            </div>

            <div className="ds-chip" style={{ marginBottom: '16px' }}>
              <Sparkles size={14} className="ds-chip-sparkle" />
              <span>Assistente Institucional Inteligente · RAG DEPGI</span>
            </div>

            <h1 className="hero-headline" style={{ fontSize: 'clamp(28px, 4vw, 42px)', marginBottom: '12px' }}>
              Como posso ajudar você hoje? <br />
              <span className="highlighted-text">Conhecimento Normativo & Citações</span>
            </h1>

            <p className="hero-subtext" style={{ fontSize: '15px', maxWidth: '580px', marginBottom: '8px' }}>
              Faça perguntas sobre portarias, manuais de qualidade e regimentos da <strong>EMSERH</strong>. As
              respostas são fundamentadas diretamente em documentos homologados pela DEPGI.
            </p>

            {/* Grid de Sugestões Rápidas */}
            <div className="suggestions-grid">
              {QUICK_PROMPTS.map((promptText, idx) => (
                <div
                  key={idx}
                  className="suggestion-card"
                  onClick={() => executeQuery(promptText)}
                  title="Clique para enviar esta dúvida institucional"
                >
                  <span>{promptText}</span>
                  <ArrowRight size={16} className="suggestion-card-icon" />
                </div>
              ))}
            </div>
          </div>
        ) : (
          /* Histórico Visual das Últimas 5 Interações */
          <div className="chat-thread" data-testid="chat-thread">
            {/* Indicador visual de histórico */}
            <div className="chat-history-indicator" data-testid="chat-history-indicator">
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <Clock size={14} color="var(--emserh-blue-2)" />
                <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text--secondary)' }}>
                  Histórico da Sessão
                </span>
                <span
                  className="brand-tag"
                  data-testid="history-counter"
                  style={{ fontSize: '11px', padding: '2px 8px' }}
                >
                  {interactions.length} de {MAX_HISTORY} interações
                </span>
              </div>
              <span style={{ fontSize: '11px', color: 'var(--text--tertiary)' }}>
                Armazenado somente em memória
              </span>
            </div>

            {/* Lista das interações preservadas */}
            {interactions.map((interaction, index) => (
              <div
                key={interaction.id}
                className="chat-interaction-block"
                data-testid="chat-interaction"
                data-interaction-index={index}
              >
                {/* Balão do Usuário (Pergunta) */}
                <div className="message-bubble-user" data-testid="message-user">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                    <span style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '13px', fontWeight: 700, color: 'var(--text--primary)' }}>
                      <User size={13} color="var(--emserh-blue-2)" />
                      <span>{user?.nome || user?.email.split('@')[0] || 'Você'}</span>
                    </span>
                    <span style={{ fontSize: '11px', color: 'var(--text--tertiary)', fontFamily: 'var(--font-mono)' }}>
                      {interaction.queryTimestamp}
                    </span>
                  </div>
                  <div style={{ fontSize: '14.5px', color: 'var(--text--primary)', lineHeight: 1.5 }}>
                    {interaction.query}
                  </div>
                </div>

                {/* Balão do Assistente (Resposta com Grounding e Fontes) */}
                <div className="message-bubble-assistant" data-testid="message-assistant">
                  <header className="message-header">
                    <div className="message-author">
                      <div className="author-avatar bot">
                        <Bot size={18} />
                      </div>
                      <span style={{ fontWeight: 700, color: 'var(--text--primary)' }}>Assistente EMSERH</span>
                      <span style={{ fontSize: '11px', color: 'var(--text--tertiary)', fontWeight: 400 }}>
                        {interaction.answerTimestamp}
                      </span>
                    </div>

                    {/* Badges de Grounding e Metadados */}
                    {interaction.ragData && (
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                        <span
                          className={`status-badge ${interaction.ragData.grounding_status}`}
                          data-testid="grounding-badge"
                        >
                          {interaction.ragData.grounding_status === 'conflicted' ? 'Fontes divergentes' : interaction.ragData.grounding_status === 'answered' && interaction.ragData.attribution?.status === 'verified' ? 'Fundamentada' : interaction.ragData.grounding_status === 'conversational' ? 'Conversacional' : 'Não Fundamentada'}
                        </span>

                        {interaction.ragData.similarity_scores?.[0] && (
                          <span
                            className="brand-tag"
                            title="Similaridade semântica com o acervo documental"
                            style={{ fontSize: '11px' }}
                          >
                            {Math.round(interaction.ragData.similarity_scores[0] * 100)}% sim
                          </span>
                        )}
                      </div>
                    )}
                  </header>

                  {/* Conteúdo da Resposta */}
                  <div className="message-body" style={{ fontSize: '15px', lineHeight: 1.6 }}>
                    <MarkdownResponse content={interaction.ragData.attribution?.status === 'verified' ? interaction.answer : stripProvenanceFromAnswer(interaction.answer)} />
                  </div>

                  {/* Apenas fontes com suporte validado; consultadas ficam no diagnóstico. */}
                  {['answered', 'conflicted'].includes(interaction.ragData?.grounding_status) && interaction.ragData.attribution?.status === 'verified' && selectVisibleSources(interaction.ragData.sources || []).length > 0 && (
                    <div className="response-source" data-testid="response-source">
                      <strong>Fonte:</strong>{' '}
                      {getCuratedSourceLabel(interaction.ragData) ? (
                        getCuratedSourceLabel(interaction.ragData)
                      ) : (
                        selectVisibleSources(interaction.ragData.sources).map((src, idx) => {
                          const href = src.url || src.link || src.web_view_link;
                          return (
                            <React.Fragment key={`${src.file_name}-${idx}`}>
                              {idx > 0 && ' · '}
                              {src.file_name}
                              {href && (
                                <> (<a href={href} target="_blank" rel="noreferrer">Link</a>)</>
                              )}
                            </React.Fragment>
                          );
                        })
                      )}
                    </div>
                  )}

                  {interaction.ragData?.grounding_status === 'unanswered' && (
                    <div className="response-not-grounded" data-testid="not-grounded-message">
                      Não encontrei informação suficiente nos documentos consultados. Pergunta enviada para curadoria para análise e resposta.
                    </div>
                  )}

                  {/* Barra de Ações Rápidas no Rodapé da Mensagem */}
                  <footer
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      marginTop: '4px',
                      paddingTop: '8px',
                      borderTop: '1px solid var(--border--primary)',
                    }}
                  >
                    <button
                      type="button"
                      className="btn-ds btn-ds-secondary btn-ds-sm"
                      onClick={() => handleCopy(interaction.id, interaction.answer)}
                      title="Copiar resposta"
                      style={{ padding: '6px 12px', fontSize: '12px' }}
                    >
                      {copiedId === interaction.id ? (
                        <>
                          <Check size={13} color="var(--emserh-green)" />
                          <span>Copiado!</span>
                        </>
                      ) : (
                        <>
                          <Copy size={13} />
                          <span>Copiar</span>
                        </>
                      )}
                    </button>

                    <div>
                      {interaction.flagged ? (
                        <span
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '6px',
                            fontSize: '12px',
                            color: '#a16207',
                            fontWeight: 600,
                          }}
                        >
                          <CheckCircle2 size={14} />
                          Sinalizada para Curadoria
                        </span>
                      ) : (
                        <button
                          type="button"
                          className="btn-ds btn-ds-secondary btn-ds-sm"
                          onClick={() => handleOpenFlagModal(interaction)}
                          title="Sinalizar resposta incorreta para revisão institucional"
                          data-testid="flag-response-btn"
                          style={{ padding: '6px 12px', fontSize: '12px' }}
                        >
                          <Flag size={13} />
                          <span>Sinalizar Resposta</span>
                        </button>
                      )}
                    </div>
                  </footer>
                </div>
              </div>
            ))}

            {/* Pergunta em processamento + Estado de Carregamento / Pensando */}
            {loading && (
              <div className="chat-interaction-block pending" style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                {pendingQuery && (
                  <div className="message-bubble-user" data-testid="message-user">
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '13px', fontWeight: 700, color: 'var(--text--primary)' }}>
                        <User size={13} color="var(--emserh-blue-2)" />
                        <span>{user?.nome || user?.email.split('@')[0] || 'Você'}</span>
                      </span>
                      <span style={{ fontSize: '11px', color: 'var(--text--tertiary)', fontFamily: 'var(--font-mono)' }}>
                        {new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}
                      </span>
                    </div>
                    <div style={{ fontSize: '14.5px', color: 'var(--text--primary)', lineHeight: 1.5 }}>
                      {pendingQuery}
                    </div>
                  </div>
                )}

                <div className="message-bubble-assistant" style={{ opacity: 0.9 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                    <div className="author-avatar bot">
                      <Bot size={18} />
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <Loader2 size={16} style={{ animation: 'spinSlow 1s linear infinite' }} />
                      <span style={{ fontSize: '13.5px', color: 'var(--text--secondary)' }}>
                        Consultando o acervo normativo da DEPGI e formulando resposta...
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* Elemento de ancoragem para auto-scroll */}
            <div ref={messagesEndRef} />
          </div>
        )}
      </div>

      {/* Barra de Entrada Fixa na Base da Tela (Estilo ChatGPT) */}
      <div className="chat-bottom-bar">
        <form className="pill-form-container" onSubmit={handleSubmit} id="chat-query-form">
          <input
            type="text"
            className="pill-input"
            placeholder="Digite sua dúvida institucional (ex: Qual o prazo do SGQ?)"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            disabled={loading}
            id="chat-query-input"
            autoFocus
          />
          <button
            type="submit"
            className="pill-submit-btn"
            disabled={loading || !query.trim()}
            id="chat-send-btn"
          >
            {loading ? (
              <Loader2 size={16} style={{ animation: 'spinSlow 1s linear infinite' }} />
            ) : (
              <>
                <span>Consultar</span>
                <Send size={15} />
              </>
            )}
          </button>
        </form>

        <p className="chat-disclaimer">
          O Assistente DEPGI fundamenta suas respostas exclusivamente nas normativas e documentos homologados da
          EMSERH.
        </p>
      </div>

      {/* Modal de Confirmação de Sinalização */}
      <Modal
        isOpen={flagModalOpen}
        title="Sinalizar Resposta Incorreta"
        onClose={() => setFlagModalOpen(false)}
        actions={
          <>
            <button
              type="button"
              className="btn-ds btn-ds-secondary"
              onClick={() => setFlagModalOpen(false)}
              disabled={flagLoading}
            >
              Cancelar
            </button>
            <button
              type="button"
              className="btn-ds btn-ds-danger"
              onClick={handleConfirmFlag}
              disabled={flagLoading}
              id="confirm-flag-btn"
            >
              {flagLoading ? (
                <>
                  <Loader2 size={15} style={{ animation: 'spinSlow 1s linear infinite' }} />
                  <span>Enviando...</span>
                </>
              ) : (
                <>
                  <Flag size={15} />
                  <span>Confirmar Sinalização</span>
                </>
              )}
            </button>
          </>
        }
      >
        <p style={{ marginBottom: '12px' }}>
          Você está sinalizando esta resposta como incompleta, imprecisa ou em desacordo com as normativas da EMSERH.
        </p>
        <div
          style={{
            padding: '12px',
            backgroundColor: 'var(--background--secondary)',
            borderRadius: 'var(--radius-xs)',
            fontSize: '13px',
            color: 'var(--text--secondary)',
            fontStyle: 'italic',
          }}
        >
          "{selectedInteractionForFlag?.answer?.slice(0, 180)}..."
        </div>
        <p style={{ marginTop: '12px', fontSize: '12px', color: 'var(--text--tertiary)' }}>
          Esta ação criará um item pendente com motivo <code>user_reported_incorrect</code> na Esteira de Curadoria
          Mínima para validação por um administrador.
        </p>
      </Modal>
    </div>
  );
};
