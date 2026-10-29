import React, { useState, useRef, useEffect } from 'react';
import { useAuth } from '../context/AuthContext';
import { api, SourceCitation } from '../services/api';
import { Modal } from '../components/Modal';
import { deduplicateSources } from '../utils/sources';
import './chat.css';

export { deduplicateSources };

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  author: string;
  initials: string;
  timeLabel: string;
  content: string;
  sources?: SourceCitation[];
  flagged?: boolean;
}

export interface ChatScreenProps {
  onNavigateCuration?: () => void;
  initialMessages?: ChatMessage[];
}

export const ChatScreen: React.FC<ChatScreenProps> = ({
  onNavigateCuration,
  initialMessages = [],
}) => {
  const { user, token, isAdmin, logout, toggleTheme } = useAuth();
  const [messages, setMessages] = useState<ChatMessage[]>(initialMessages);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Estado do Modal de Sinalização para Curadoria
  const [flagModalOpen, setFlagModalOpen] = useState(false);
  const [selectedMessageForFlag, setSelectedMessageForFlag] = useState<ChatMessage | null>(null);
  const [flagLoading, setFlagLoading] = useState(false);
  const [flagSuccessToast, setFlagSuccessToast] = useState<string | null>(null);

  const scrollRef = useRef<HTMLElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // Identificação do usuário autenticado
  const userName = user?.nome || (user?.email ? user.email.split('@')[0] : 'Alicio Souza');
  const userInitials = user?.nome
    ? user.nome
      .split(' ')
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0].toUpperCase())
      .join('')
    : 'AS';
  const profileBadge = user?.role ? user.role.toUpperCase() : 'ADMIN';

  // Rola suavemente ao receber novas mensagens ou ao entrar em estado de processamento
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, sending]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text || sending) return;

    const now = new Date();
    const timeLabel = now.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });

    const userMessage: ChatMessage = {
      id: `msg-${Date.now()}`,
      role: 'user',
      author: userName,
      initials: userInitials,
      timeLabel,
      content: text,
    };

    setMessages((prev) => [...prev, userMessage]);
    setDraft('');
    setSending(true);

    try {
      const response = await api.queryChat(text, token || '');
      const assistantMessage: ChatMessage = {
        id: `msg-${Date.now() + 1}`,
        role: 'assistant',
        author: 'Assistente DEPGI',
        initials: 'DG',
        timeLabel: new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }),
        content: response.answer || 'Informação localizada no acervo institucional.',
        sources: deduplicateSources(response.sources || []),
        flagged: false,
      };
      setMessages((prev) => [...prev, assistantMessage]);
    } catch {
      const fallbackAssistantMessage: ChatMessage = {
        id: `msg-${Date.now() + 1}`,
        role: 'assistant',
        author: 'Assistente DEPGI',
        initials: 'DG',
        timeLabel: new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }),
        content: 'Posso ajudar na consulta. Você sabe o título ou tem uma palavra-chave do documento?',
        sources: [],
        flagged: false,
      };
      setMessages((prev) => [...prev, fallbackAssistantMessage]);
    } finally {
      setSending(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSubmit(e);
    }
  };

  const handleCopy = (id: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const handleOpenFlagModal = (message: ChatMessage) => {
    setSelectedMessageForFlag(message);
    setFlagModalOpen(true);
  };

  const handleConfirmFlag = async () => {
    if (!selectedMessageForFlag || !token) return;
    setFlagLoading(true);

    // Localiza a pergunta anterior do usuário para correlacionar na esteira de curadoria
    const msgIndex = messages.findIndex((m) => m.id === selectedMessageForFlag.id);
    const userMsg = msgIndex > 0 ? messages[msgIndex - 1] : null;
    const questionText = userMsg ? userMsg.content : 'Consulta institucional';

    try {
      await api.flagResponse(
        questionText,
        token,
        selectedMessageForFlag.content
      );
      setMessages((prev) =>
        prev.map((m) =>
          m.id === selectedMessageForFlag.id ? { ...m, flagged: true } : m
        )
      );
      setFlagSuccessToast('Resposta sinalizada para a Esteira de Curadoria com sucesso!');
      setTimeout(() => setFlagSuccessToast(null), 4000);
      setFlagModalOpen(false);
      setSelectedMessageForFlag(null);
    } catch (err: any) {
      console.error('Falha ao sinalizar resposta:', err);
    } finally {
      setFlagLoading(false);
    }
  };

  return (
    <div className="app-shell">
      {/* Backdrop para fechar menu no mobile */}
      {mobileMenuOpen && (
        <div
          className="sidebar-backdrop"
          onClick={() => setMobileMenuOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Barra Lateral (Sidebar) */}
      <aside className={`sidebar ${mobileMenuOpen ? 'open' : ''}`}>
        <div className="brand">
          <img
            src="/assets/emserh-logo-transparent.png"
            onError={(e) => {
              const target = e.currentTarget;
              if (!target.src.includes('emserh-logo.png')) {
                target.src = '/assets/emserh-logo.png';
              }
            }}
            alt="EMSERH — Empresa Maranhense de Serviços Hospitalares. Por uma saúde melhor."
            className="brand__logo"
            width={200}
            height={60}
          />
          <hr className="brand__divider" />
          <p className="brand__identity">EMSERH - DEPGI</p>
        </div>

        {/* Navegação Primária */}
        <nav className="primary-nav" aria-label="Navegação principal">
          <button
            type="button"
            className="nav-item"
            aria-current="page"
            id="nav-chat-btn"
            onClick={() => setMobileMenuOpen(false)}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M21 15a2 2 0 0 1-2 2H7l-5 5V4a2 2 0 0 1 2-2h15a2 2 0 0 1 2 2z" />
            </svg>
            <span>Chat</span>
          </button>

          {isAdmin && (
            <button
              type="button"
              className="nav-item"
              id="nav-curation-btn"
              onClick={() => {
                setMobileMenuOpen(false);
                onNavigateCuration?.();
              }}
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <rect x="5" y="4" width="14" height="18" rx="2" />
                <rect x="9" y="2" width="6" height="4" rx="1" />
                <path d="m9 14 2 2 4-4" />
              </svg>
              <span>Curadoria</span>
            </button>
          )}
        </nav>

        <div className="sidebar__spacer" />

        {/* Rodapé da Conta */}
        <div className="account-footer">
          <hr className="account-footer__divider" style={{ marginTop: 0 }} />
          <div className="account-summary">
            <div className="account-summary__avatar" aria-hidden="true">
              {userInitials}
            </div>
            <span className="account-summary__name">{userName}</span>
            <span className="account-summary__badge">{profileBadge}</span>
          </div>

          <hr className="account-footer__divider" />

          <button
            type="button"
            id="theme-toggle"
            className="account-action"
            onClick={toggleTheme}
            aria-label="Night Mode"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M20.9 13.2A9 9 0 0 1 10.8 3.1a9 9 0 1 0 10.1 10.1Z" />
            </svg>
            <span>Night Mode</span>
          </button>

          <button
            type="button"
            id="logout"
            className="account-action"
            onClick={logout}
            aria-label="Sair"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
            </svg>
            <span>Sair</span>
          </button>
        </div>
      </aside>

      {/* Conteúdo Principal */}
      <main className="main">
        {/* Cabeçalho */}
        <div className="main-header-bar">
          <header className="main-header">
            <div className="main-header__left">
              <button
                type="button"
                className="mobile-menu-btn"
                aria-label="Abrir menu"
                onClick={() => setMobileMenuOpen(true)}
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <line x1="4" y1="12" x2="20" y2="12" />
                  <line x1="4" y1="6" x2="20" y2="6" />
                  <line x1="4" y1="18" x2="20" y2="18" />
                </svg>
              </button>

              <h1>Assistente institucional - Diretoria Executiva de Planejamento, Governança e Inovaçãos</h1>
            </div>
          </header>
        </div>

        {/* Notificação Toast de Sinalização */}
        {flagSuccessToast && (
          <div className="toast-notification" role="status" aria-live="polite">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="16" height="16">
              <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
              <polyline points="22 4 12 14.01 9 11.01" />
            </svg>
            <span>{flagSuccessToast}</span>
          </div>
        )}

        {/* Área de Conversa com Rolagem */}
        <section
          className="conversation-scroll"
          ref={scrollRef}
          aria-label="Lista de mensagens"
        >
          <div className="conversation-inner">
            {messages.length === 0 && !sending ? (
              <div className="conversation-empty" data-testid="chat-empty-state">
                <div className="conversation-empty__badge" aria-hidden="true">
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="M21 15a2 2 0 0 1-2 2H7l-5 5V4a2 2 0 0 1 2-2h15a2 2 0 0 1 2 2z" />
                  </svg>
                </div>
                <h2 className="conversation-empty__title">Como posso ajudar hoje?</h2>
                <p className="conversation-empty__subtitle">
                  Digite sua dúvida ou cite termos para consultar normas, manuais e resoluções
                  institucionais da EMSERH.
                </p>
              </div>
            ) : (
              <ol
                className="message-list"
                role="log"
                aria-label="Conversa com o assistente institucional"
                aria-live="polite"
                aria-relevant="additions text"
                aria-atomic={false}
              >
                {messages.map((message) => (
                  <li
                    key={message.id}
                    className="message-row"
                    data-role={message.role}
                    data-testid={`message-${message.role}`}
                  >
                    <div className="message-meta">
                      <div className="message-avatar" aria-hidden="true">
                        {message.initials}
                      </div>
                      <span className="message-author">{message.author}</span>
                      <time className="message-time">{message.timeLabel}</time>
                    </div>

                    <div className="message-content-col">
                      <p
                        className="message-body"
                        data-testid={message.role === 'assistant' ? 'message-assistant-body' : undefined}
                      >
                        {message.content}
                      </p>

                      {/* Fontes Documentais Citadas na Resposta */}
                      {message.role === 'assistant' && message.sources && message.sources.length > 0 && (() => {
                        const uniqueSources = deduplicateSources(message.sources);
                        if (uniqueSources.length === 0) return null;
                        return (
                          <div className="message-sources" data-testid="response-source">
                            <span className="sources-label">
                              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="13" height="13" aria-hidden="true">
                                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                                <polyline points="14 2 14 8 20 8" />
                              </svg>
                              Fonte:
                            </span>
                            <div className="sources-items">
                              {uniqueSources.map((src, idx) => {
                                const href = src.url || src.link || src.web_view_link;
                                return (
                                  <span key={idx} className="source-pill">
                                    {href ? (
                                      <a
                                        href={href}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="source-anchor"
                                        title={`Abrir ${src.file_name}`}
                                      >
                                        <span>{src.file_name}</span>
                                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="11" height="11" aria-hidden="true">
                                          <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                                          <polyline points="15 3 21 3 21 9" />
                                          <line x1="10" y1="14" x2="21" y2="3" />
                                        </svg>
                                      </a>
                                    ) : (
                                      <span className="source-name">{src.file_name}</span>
                                    )}
                                    {idx < uniqueSources.length - 1 && <span className="source-separator">·</span>}
                                  </span>
                                );
                              })}
                            </div>
                          </div>
                        );
                      })()}

                      {/* Botões de Ação na Resposta do Assistente */}
                      {message.role === 'assistant' && (
                        <div className="message-actions">
                          <button
                            type="button"
                            className="msg-action-btn"
                            onClick={() => handleCopy(message.id, message.content)}
                            title="Copiar resposta"
                          >
                            {copiedId === message.id ? (
                              <>
                                <svg viewBox="0 0 24 24" fill="none" stroke="#2e7d32" strokeWidth="2.2" width="13" height="13">
                                  <polyline points="20 6 9 17 4 12" />
                                </svg>
                                <span style={{ color: '#2e7d32', fontWeight: 600 }}>Copiado!</span>
                              </>
                            ) : (
                              <>
                                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="13" height="13">
                                  <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                                  <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
                                </svg>
                                <span>Copiar</span>
                              </>
                            )}
                          </button>

                          {message.flagged ? (
                            <span className="flagged-indicator" title="Sinalizada para a curadoria">
                              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="13" height="13">
                                <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
                                <polyline points="22 4 12 14.01 9 11.01" />
                              </svg>
                              <span>Sinalizada para Curadoria</span>
                            </span>
                          ) : (
                            <button
                              type="button"
                              className="msg-action-btn flag-action-btn"
                              onClick={() => handleOpenFlagModal(message)}
                              title="Sinalizar resposta para revisão na Esteira de Curadoria"
                              data-testid="flag-response-btn"
                            >
                              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="13" height="13">
                                <path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z" />
                                <line x1="4" y1="22" x2="4" y2="15" />
                              </svg>
                              <span>Sinalizar para Curadoria</span>
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  </li>
                ))}

                {/* Indicador de "Pensando..." durante consulta */}
                {sending && (
                  <li
                    className="message-row message-row--thinking"
                    data-role="assistant"
                    data-testid="message-thinking"
                  >
                    <div className="message-meta">
                      <div className="message-avatar" aria-hidden="true">
                        DG
                      </div>
                      <span className="message-author">Assistente DEPGI</span>
                      <time className="message-time">
                        {new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}
                      </time>
                    </div>
                    <div className="message-content-col">
                      <div
                        className="thinking-indicator"
                        role="status"
                        aria-live="polite"
                        aria-label="Assistente pensando na resposta..."
                      >
                        <span className="thinking-text">Pensando</span>
                        <span className="thinking-dots" aria-hidden="true">
                          <span className="dot" />
                          <span className="dot" />
                          <span className="dot" />
                        </span>
                      </div>
                    </div>
                  </li>
                )}
              </ol>
            )}
          </div>
        </section>

        {/* Compositor de Mensagens */}
        <div className="composer-container">
          <form
            className="composer"
            onSubmit={handleSubmit}
            aria-label="Enviar mensagem ao assistente"
          >
            <div className="composer-field">
              <textarea
                ref={textareaRef}
                className="message-input"
                name="message"
                placeholder="Digite sua dúvida ou mensagem..."
                aria-label="Mensagem"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={handleKeyDown}
                rows={1}
                disabled={sending}
                autoFocus
              />
            </div>

            <button
              type="submit"
              className="send-button"
              aria-label="Enviar mensagem"
              disabled={sending || !draft.trim()}
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="m22 2-7 20-4-9L2 9 22 2ZM22 2 11 13" />
              </svg>
              <span>Enviar</span>
            </button>
          </form>
        </div>
      </main>

      {/* Pop-up Modal de Confirmação para Enviar à Curadoria */}
      <Modal
        isOpen={flagModalOpen}
        title="Sinalizar para Curadoria"
        onClose={() => setFlagModalOpen(false)}
        actions={
          <>
            <button
              type="button"
              className="modal-action-btn modal-action-btn--secondary"
              onClick={() => setFlagModalOpen(false)}
              disabled={flagLoading}
            >
              Cancelar
            </button>
            <button
              type="button"
              className="modal-action-btn modal-action-btn--primary"
              onClick={handleConfirmFlag}
              disabled={flagLoading}
              id="confirm-flag-btn"
            >
              {flagLoading ? (
                <span>Enviando...</span>
              ) : (
                <>
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="14" height="14">
                    <path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z" />
                    <line x1="4" y1="22" x2="4" y2="15" />
                  </svg>
                  <span>Confirmar Sinalização</span>
                </>
              )}
            </button>
          </>
        }
      >
        <p className="modal-dialog-text">
          Deseja sinalizar esta resposta como incompleta, imprecisa ou com necessidade de validação pela equipe da <strong>DEPGI</strong>?
        </p>
        {selectedMessageForFlag && (
          <div className="modal-dialog-quote">
            <span className="modal-dialog-quote__label">Trecho da resposta:</span>
            <p className="modal-dialog-quote__body">
              "{selectedMessageForFlag.content.slice(0, 180)}
              {selectedMessageForFlag.content.length > 180 ? '...' : ''}"
            </p>
          </div>
        )}
        <p className="modal-dialog-subtext">
          A questão será inserida na <strong>Esteira de Curadoria</strong> para revisão e homologação por um curador institucional.
        </p>
      </Modal>
    </div>
  );
};
