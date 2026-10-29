import React, { useState, useEffect, useCallback } from 'react';
import { useAuth } from '../context/AuthContext';
import { api, CurationItem, CurationStatus, SourceCitation } from '../services/api';
import { deduplicateSources } from '../utils/sources';
import './curation.css';

export interface CurationScreenProps {
  onNavigateChat?: () => void;
}

export const CurationScreen: React.FC<CurationScreenProps> = ({ onNavigateChat }) => {
  const { user, token, isAdmin, logout, toggleTheme } = useAuth();

  // Estados principais
  const [items, setItems] = useState<CurationItem[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [selectedItem, setSelectedItem] = useState<CurationItem | null>(null);
  const [statusFilter, setStatusFilter] = useState<CurationStatus | 'all'>('all');
  const [loading, setLoading] = useState(false);
  const [actionLoading, setActionLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successToast, setSuccessToast] = useState<string | null>(null);

  // Responsividade e Navegação Mobile
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [mobileShowDetail, setMobileShowDetail] = useState(false);

  // Campos de edição no item selecionado
  const [validatedAnswerText, setValidatedAnswerText] = useState('');
  const [reviewerNotesText, setReviewerNotesText] = useState('');
  const [rejectionReasonText, setRejectionReasonText] = useState('');

  // Identificação do usuário logado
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

  // 1. Carregamento dos itens reais da fila a partir da API do banco
  const loadCurationItems = useCallback(async () => {
    if (!token || !isAdmin) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const filterArg = statusFilter === 'all' ? null : statusFilter;
      const data = await api.listCuration(token, filterArg, 50, 0);
      setItems(data.items);
      setTotalCount(data.total);

      // Se o item selecionado ainda estiver na lista, atualiza-o
      if (selectedItem) {
        const refreshed = data.items.find((i) => i.id === selectedItem.id);
        if (refreshed) {
          setSelectedItem(refreshed);
          setValidatedAnswerText(refreshed.validated_answer || '');
          setReviewerNotesText(refreshed.reviewer_notes || '');
        }
      } else if (data.items.length > 0) {
        // Seleciona o primeiro por padrão
        const first = data.items[0];
        setSelectedItem(first);
        setValidatedAnswerText(first.validated_answer || '');
        setReviewerNotesText(first.reviewer_notes || '');
      } else {
        setSelectedItem(null);
      }
    } catch (err: any) {
      setErrorMsg(err.message || 'Erro ao carregar itens da fila de curadoria.');
    } finally {
      setLoading(false);
    }
  }, [token, isAdmin, statusFilter, selectedItem]);

  useEffect(() => {
    loadCurationItems();
  }, [statusFilter]);

  // Ao selecionar um item da lista
  const handleSelectItem = (item: CurationItem) => {
    setSelectedItem(item);
    setValidatedAnswerText(item.validated_answer || '');
    setReviewerNotesText(item.reviewer_notes || '');
    setRejectionReasonText('');
    setErrorMsg(null);
    setMobileShowDetail(true);
  };

  // 2. Ação: Salvar Resposta Validada (Rascunho)
  const handleSaveAnswer = async () => {
    if (!selectedItem || !token) return;
    if (selectedItem.status === 'published') {
      setErrorMsg('Item publicado não permite edição de resposta.');
      return;
    }
    if (!validatedAnswerText.trim()) {
      setErrorMsg('A resposta validada não pode ser vazia.');
      return;
    }

    setActionLoading(true);
    setErrorMsg(null);
    try {
      const updated = await api.editCurationAnswer(
        selectedItem.id,
        validatedAnswerText.trim(),
        token,
        reviewerNotesText.trim() || undefined
      );
      setSelectedItem(updated);
      setSuccessToast('Resposta validada salva com sucesso.');
      setTimeout(() => setSuccessToast(null), 4000);
      loadCurationItems();
    } catch (err: any) {
      setErrorMsg(err.message || 'Erro ao salvar resposta validada.');
    } finally {
      setActionLoading(false);
    }
  };

  // 3. Ação: Aprovar Item
  const handleApprove = async () => {
    if (!selectedItem || !token) return;
    if (selectedItem.status === 'published') return;

    setActionLoading(true);
    setErrorMsg(null);
    try {
      const updated = await api.approveCuration(
        selectedItem.id,
        token,
        validatedAnswerText.trim() || undefined,
        reviewerNotesText.trim() || undefined
      );
      setSelectedItem(updated);
      setSuccessToast('Item aprovado com sucesso!');
      setTimeout(() => setSuccessToast(null), 4000);
      loadCurationItems();
    } catch (err: any) {
      setErrorMsg(err.message || 'Erro ao aprovar item de curadoria.');
    } finally {
      setActionLoading(false);
    }
  };

  // 4. Ação: Rejeitar Item
  const handleReject = async () => {
    if (!selectedItem || !token) return;
    if (selectedItem.status === 'published') return;

    setActionLoading(true);
    setErrorMsg(null);
    try {
      const updated = await api.rejectCuration(
        selectedItem.id,
        token,
        rejectionReasonText.trim() || undefined,
        reviewerNotesText.trim() || undefined
      );
      setSelectedItem(updated);
      setSuccessToast('Item rejeitado com registro de auditoria.');
      setTimeout(() => setSuccessToast(null), 4000);
      loadCurationItems();
    } catch (err: any) {
      setErrorMsg(err.message || 'Erro ao rejeitar item de curadoria.');
    } finally {
      setActionLoading(false);
    }
  };

  // 5. Ação: Publicar Item no Acervo (Requer resposta validada preenchida)
  const handlePublish = async () => {
    if (!selectedItem || !token) return;
    const isAlreadyPublished = selectedItem.status === 'published';

    if (!selectedItem.validated_answer && !validatedAnswerText.trim()) {
      setErrorMsg('Para publicar, é obrigatório preencher a Resposta Validada.');
      return;
    }

    setActionLoading(true);
    setErrorMsg(null);
    try {
      // Se a resposta em tela foi editada mas não salva, atualiza antes
      if (!isAlreadyPublished && validatedAnswerText.trim() !== (selectedItem.validated_answer || '')) {
        await api.editCurationAnswer(selectedItem.id, validatedAnswerText.trim(), token, reviewerNotesText.trim());
      }

      // Se o item ainda estava pendente, primeiro aprova
      if (selectedItem.status === 'pending') {
        await api.approveCuration(selectedItem.id, token, validatedAnswerText.trim(), reviewerNotesText.trim());
      }

      const published = await api.publishCuration(selectedItem.id, token);
      setSelectedItem(published);
      setSuccessToast(
        isAlreadyPublished
          ? 'Resposta publicada e sincronizada com o acervo de busca.'
          : 'Item homologado e publicado com sucesso no acervo documental!'
      );
      setTimeout(() => setSuccessToast(null), 5000);
      loadCurationItems();
    } catch (err: any) {
      setErrorMsg(err.message || 'Erro ao publicar item de curadoria.');
    } finally {
      setActionLoading(false);
    }
  };

  const formatEscalationReason = (reason: string): string => {
    switch (reason) {
      case 'no_evidence':
        return 'Sem evidência documental';
      case 'manual_review':
        return 'Revisão manual';
      case 'processing_error':
        return 'Erro de processamento';
      case 'user_reported_incorrect':
        return 'Sinalizado pelo usuário';
      case 'conflicted':
        return 'Fontes divergentes';
      default:
        return reason || 'Triagem padrão';
    }
  };

  // Proteção RBAC de Acesso
  if (!isAdmin) {
    return (
      <div className="app-shell">
        <main className="curation-main" style={{ display: 'grid', placeItems: 'center', padding: '40px 20px' }}>
          <div style={{ textAlign: 'center', maxWidth: '520px' }}>
            <h2 style={{ fontSize: '22px', fontWeight: 800, color: '#DC2626', marginBottom: '8px' }}>
              Acesso Restrito
            </h2>
            <p style={{ color: 'var(--curation-text-secondary)', fontSize: '14px', lineHeight: 1.5 }}>
              A esteira de curadoria é restrita a administradores ativos da EMSERH. Seu perfil não possui permissão
              para visualizar ou gerenciar pendências institucionais.
            </p>
          </div>
        </main>
      </div>
    );
  }

  const isPublished = selectedItem?.status === 'published';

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

      {/* Barra Lateral Institucional (Igual ao Chat) */}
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
            width={175}
            height={52}
          />
          <hr className="brand__divider" />
          <p className="brand__identity">EMSERH - DEPGI</p>
        </div>

        {/* Navegação Primária */}
        <nav className="primary-nav" aria-label="Navegação principal">
          <button
            type="button"
            className="nav-item"
            id="nav-chat-btn"
            onClick={() => {
              setMobileMenuOpen(false);
              onNavigateChat?.();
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
              <path d="M21 15a2 2 0 0 1-2 2H7l-5 5V4a2 2 0 0 1 2-2h15a2 2 0 0 1 2 2z" />
            </svg>
            <span>Chat</span>
          </button>

          <button
            type="button"
            className="nav-item"
            aria-current="page"
            id="nav-curation-btn"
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
              <rect x="5" y="4" width="14" height="18" rx="2" />
              <rect x="9" y="2" width="6" height="4" rx="1" />
              <path d="m9 14 2 2 4-4" />
            </svg>
            <span>Curadoria</span>
          </button>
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

      {/* Conteúdo Principal da Curadoria */}
      <main className="curation-main">
        {/* Cabeçalho */}
        <div className="curation-header-bar">
          <div className="curation-header-top">
            <button
              type="button"
              className="mobile-menu-btn"
              aria-label="Abrir menu"
              onClick={() => setMobileMenuOpen(true)}
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="4" y1="12" x2="20" y2="12" />
                <line x1="4" y1="6" x2="20" y2="6" />
                <line x1="4" y1="18" x2="20" y2="18" />
              </svg>
            </button>

            <div>
              <h1 className="page-title">Curadoria institucional</h1>
              <p className="page-subtitle">
                Triagem, revisão e publicação de conhecimento homologado.
                <span className="subtitle-badge">Esteira de Curadoria Mínima</span>
              </p>
            </div>
          </div>

          {/* Abas de Filtros por Situação */}
          <div className="status-filters" role="group" aria-label="Filtrar registros por situação">
            {(['all', 'pending', 'approved', 'rejected', 'published'] as const).map((st) => (
              <button
                key={st}
                type="button"
                className="status-filter"
                aria-pressed={statusFilter === st}
                onClick={() => setStatusFilter(st)}
                data-testid={`filter-${st}-btn`}
              >
                {st === 'all' && 'Todas'}
                {st === 'pending' && 'Pendentes'}
                {st === 'approved' && 'Aprovadas'}
                {st === 'rejected' && 'Rejeitadas'}
                {st === 'published' && 'Publicadas'}
              </button>
            ))}
          </div>
        </div>

        {/* Alertas */}
        {errorMsg && (
          <div className="toast-notification" style={{ backgroundColor: '#FEF2F2', borderColor: '#FCA5A5', color: '#B91C1C' }} role="alert">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="16" height="16">
              <circle cx="12" cy="12" r="10" />
              <line x1="12" y1="8" x2="12" y2="12" />
              <line x1="12" y1="16" x2="12.01" y2="16" />
            </svg>
            <span>{errorMsg}</span>
          </div>
        )}

        {successToast && (
          <div className="toast-notification" role="status" aria-live="polite">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="16" height="16">
              <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
              <polyline points="22 4 12 14.01 9 11.01" />
            </svg>
            <span>{successToast}</span>
          </div>
        )}

        {/* Workspace em Duas Colunas */}
        <div className="curation-workspace">
          {/* Coluna Esquerda: Itens na Fila */}
          <section className={`queue-panel ${mobileShowDetail ? 'mobile-hidden' : ''}`}>
            <header className="queue-header">
              <h2 className="queue-title">Itens na fila</h2>
              <span className="queue-count">{totalCount} registros</span>
            </header>

            {loading ? (
              <div style={{ textAlign: 'center', padding: '40px 10px', color: 'var(--curation-text-secondary)', fontSize: '13px' }}>
                Carregando registros da esteira...
              </div>
            ) : items.length === 0 ? (
              <div style={{ textAlign: 'center', padding: '40px 16px', color: 'var(--curation-text-secondary)', fontSize: '13px' }}>
                Nenhum item encontrado para o filtro selecionado.
              </div>
            ) : (
              <ul className="queue-list" data-testid="curation-items-list">
                {items.map((item) => {
                  const isSelected = selectedItem?.id === item.id;
                  return (
                    <li key={item.id} className="queue-item">
                      <button
                        type="button"
                        className="queue-item__btn"
                        aria-current={isSelected ? 'true' : undefined}
                        onClick={() => handleSelectItem(item)}
                        data-testid={`curation-card-${item.id}`}
                      >
                        <div className="queue-item__top">
                          <span className={`status-badge status-badge--${item.status}`}>
                            {item.status === 'pending' && 'Pendente'}
                            {item.status === 'approved' && 'Aprovada'}
                            {item.status === 'rejected' && 'Rejeitada'}
                            {item.status === 'published' && 'Publicada'}
                          </span>
                          <span className="queue-date">
                            {new Date(item.created_at).toLocaleDateString('pt-BR')}
                          </span>
                        </div>

                        <p className="queue-item__question">{item.user_question}</p>

                        <p className="queue-item__reason">
                          <strong>Motivo: </strong>
                          <span>{formatEscalationReason(item.escalation_reason)}</span>
                        </p>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          {/* Coluna Direita: Formulário de Revisão do Item Selecionado */}
          <section className={`review-panel ${!mobileShowDetail ? 'mobile-hidden' : ''}`} data-testid="curation-detail-pane">
            {selectedItem ? (
              <>
                <button
                  type="button"
                  className="mobile-back-btn"
                  onClick={() => setMobileShowDetail(false)}
                >
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="14" height="14">
                    <polyline points="15 18 9 12 15 6" />
                  </svg>
                  <span>Voltar à fila</span>
                </button>

                <div className="review-scroll">
                  {/* Metadados do Registro */}
                  <div className="record-meta">
                    <div className="record-meta__top">
                      <span className={`status-badge status-badge--${selectedItem.status}`}>
                        {selectedItem.status === 'pending' && 'Pendente de revisão'}
                        {selectedItem.status === 'approved' && 'Aprovada'}
                        {selectedItem.status === 'rejected' && 'Rejeitada'}
                        {selectedItem.status === 'published' && 'Publicada no Acervo'}
                      </span>
                      <span className="record-id">ID: {selectedItem.id.slice(0, 10)}...</span>

                      {isPublished && (
                        <span className="published-lock-badge" data-testid="published-lock-indicator">
                          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="12" height="12">
                            <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
                            <path d="M7 11V7a5 5 0 0 1 10 0v4" />
                          </svg>
                          <span>Registro Imutável (Somente Leitura)</span>
                        </span>
                      )}
                    </div>

                    <div className="record-date">
                      Registrado em: {new Date(selectedItem.created_at).toLocaleString('pt-BR')}
                      {selectedItem.published_at && (
                        <> · Publicado em: {new Date(selectedItem.published_at).toLocaleString('pt-BR')}</>
                      )}
                    </div>
                  </div>

                  {/* 1. Pergunta do Colaborador */}
                  <div className="review-field-group">
                    <label className="review-field-label">Pergunta do colaborador</label>
                    <div className="readonly-box">{selectedItem.user_question}</div>
                  </div>

                  {/* 2. Resposta Gerada Originalmente pelo Modelo */}
                  <div className="review-field-group">
                    <label className="review-field-label">Resposta gerada originalmente pelo modelo</label>
                    <div className="readonly-box">
                      {selectedItem.generated_answer || 'Não encontrei informação suficiente nos documentos consultados.'}
                    </div>
                  </div>

                  {/* 3. Fontes Documentais Anexadas */}
                  {(() => {
                    const uniqueSources = deduplicateSources(selectedItem.retrieved_sources);
                    return (
                      <div className="review-field-group">
                        <label className="review-field-label">
                          Fontes documentais anexadas ({uniqueSources.length})
                        </label>
                        {uniqueSources.length > 0 ? (
                          uniqueSources.map((src: SourceCitation, idx: number) => {
                            const href = src.url || src.link || src.web_view_link;
                            return (
                              <div key={idx} className="source-file-row">
                                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" />
                                  <path d="M14 2v6h6" />
                                </svg>
                                {href ? (
                                  <a href={href} target="_blank" rel="noopener noreferrer" className="source-file-name">
                                    {src.file_name}
                                  </a>
                                ) : (
                                  <span className="source-file-name" style={{ textDecoration: 'none', color: 'inherit' }}>
                                    {src.file_name}
                                  </span>
                                )}
                                {src.similarity && (
                                  <span className="source-similarity-tag">
                                    Similaridade: {Math.round(src.similarity * 100)}%
                                  </span>
                                )}
                              </div>
                            );
                          })
                        ) : (
                          <div className="readonly-box" style={{ fontSize: '12.5px', fontStyle: 'italic' }}>
                            Nenhuma fonte documental anexada.
                          </div>
                        )}
                      </div>
                    );
                  })()}

                  {/* 4. Resposta Oficial Validada */}
                  <div className="review-field-group">
                    <div className="review-field-label-row">
                      <label className="review-field-label" htmlFor="validated-answer-input">
                        Resposta oficial validada pela curadoria
                      </label>
                      <span className="review-field-helper">Obrigatória para publicação</span>
                    </div>
                    <textarea
                      id="validated-answer-input"
                      className="review-textarea"
                      placeholder="Redija a resposta oficial institucional homologada..."
                      value={validatedAnswerText}
                      onChange={(e) => setValidatedAnswerText(e.target.value)}
                      disabled={isPublished || actionLoading}
                      readOnly={isPublished}
                      data-testid="validated-answer-textarea"
                    />
                  </div>

                  {/* 5. Anotações do Curador */}
                  <div className="review-field-group">
                    <label className="review-field-label" htmlFor="reviewer-notes-input">
                      Anotações do curador / Justificativa
                    </label>
                    <input
                      id="reviewer-notes-input"
                      type="text"
                      className="review-input"
                      placeholder="Ex.: Validado com base no Manual SGQ Rev04, Seção 3.2"
                      value={reviewerNotesText}
                      onChange={(e) => setReviewerNotesText(e.target.value)}
                      disabled={isPublished || actionLoading}
                      readOnly={isPublished}
                    />
                  </div>
                </div>

                {/* Barra de Ações (Na Base do Painel de Revisão) */}
                <footer className="review-actions">
                  {!isPublished ? (
                    <>
                      <div className="action-group">
                        <button
                          type="button"
                          className="btn-curation btn-curation--draft"
                          onClick={handleSaveAnswer}
                          disabled={actionLoading}
                          data-testid="save-answer-btn"
                        >
                          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                            <path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h12l4 4v12a2 2 0 0 1-2 2Z" />
                            <path d="M17 21v-8H7v8M7 3v5h9V3" />
                          </svg>
                          <span>Salvar rascunho</span>
                        </button>

                        <button
                          type="button"
                          className="btn-curation btn-curation--reject"
                          onClick={handleReject}
                          disabled={actionLoading}
                          data-testid="reject-item-btn"
                        >
                          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                            <circle cx="12" cy="12" r="10" />
                            <path d="m15 9-6 6m0-6 6 6" />
                          </svg>
                          <span>Rejeitar</span>
                        </button>
                      </div>

                      <div className="action-group">
                        <button
                          type="button"
                          className="btn-curation btn-curation--approve"
                          onClick={handleApprove}
                          disabled={actionLoading}
                          data-testid="approve-item-btn"
                        >
                          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                            <circle cx="12" cy="12" r="10" />
                            <path d="m8 12 3 3 5-6" />
                          </svg>
                          <span>Aprovar</span>
                        </button>

                        <button
                          type="button"
                          className="btn-curation btn-curation--publish"
                          onClick={handlePublish}
                          disabled={actionLoading || !validatedAnswerText.trim()}
                          data-testid="publish-item-btn"
                        >
                          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                            <path d="M7 17H5a4 4 0 0 1-.9-7.9 7 7 0 0 1 13.6-2A5 5 0 0 1 19 17h-2M12 21V12m-4 4 4-4 4 4" />
                          </svg>
                          <span>Publicar no acervo</span>
                        </button>
                      </div>
                    </>
                  ) : (
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', gap: '12px' }}>
                      <span style={{ fontSize: '12.5px', color: 'var(--curation-text-secondary)' }}>
                        Este registro foi homologado e sua resposta é imutável no acervo.
                      </span>
                      <button
                        type="button"
                        className="btn-curation btn-curation--approve"
                        onClick={handlePublish}
                        disabled={actionLoading}
                        data-testid="resync-published-item-btn"
                      >
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                          <path d="M7 17H5a4 4 0 0 1-.9-7.9 7 7 0 0 1 13.6-2A5 5 0 0 1 19 17h-2M12 21V12m-4 4 4-4 4 4" />
                        </svg>
                        <span>{actionLoading ? 'Sincronizando…' : 'Sincronizar acervo'}</span>
                      </button>
                    </div>
                  )}
                </footer>
              </>
            ) : (
              <div style={{ display: 'grid', placeItems: 'center', height: '100%', color: 'var(--curation-text-secondary)', fontSize: '13.5px' }}>
                Selecione um registro na fila à esquerda para revisar.
              </div>
            )}
          </section>
        </div>
      </main>
    </div>
  );
};
