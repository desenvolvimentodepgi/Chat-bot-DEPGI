import React, { useState, useEffect, useCallback } from 'react';
import { useAuth } from '../context/AuthContext';
import { api, CurationItem, CurationStatus, SourceCitation } from '../services/api';
import {
  ClipboardCheck,
  CheckCircle2,
  XCircle,
  UploadCloud,
  Lock,
  FileText,
  AlertTriangle,
  Loader2,
  Filter,
  Info,
} from 'lucide-react';

export const CurationScreen: React.FC = () => {
  const { token, isAdmin } = useAuth();

  // Estados principais
  const [items, setItems] = useState<CurationItem[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [selectedItem, setSelectedItem] = useState<CurationItem | null>(null);
  const [statusFilter, setStatusFilter] = useState<CurationStatus | 'all'>('all');
  const [loading, setLoading] = useState(false);
  const [actionLoading, setActionLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successToast, setSuccessToast] = useState<string | null>(null);

  // Campos de edição no item selecionado
  const [validatedAnswerText, setValidatedAnswerText] = useState('');
  const [reviewerNotesText, setReviewerNotesText] = useState('');
  const [rejectionReasonText, setRejectionReasonText] = useState('');

  // 1. Carregamento de Itens da Fila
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
      setSuccessToast(isAlreadyPublished
        ? 'Resposta publicada e sincronizada com o acervo de busca.'
        : 'Item homologado e publicado com sucesso no acervo documental!');
      setTimeout(() => setSuccessToast(null), 5000);
      loadCurationItems();
    } catch (err: any) {
      setErrorMsg(err.message || 'Erro ao publicar item de curadoria.');
    } finally {
      setActionLoading(false);
    }
  };

  // Proteção RBAC Estrita de Visualização
  if (!isAdmin) {
    return (
      <div className="card-ds" style={{ textAlign: 'center', padding: '60px 20px', margin: '40px auto', maxWidth: '600px' }}>
        <Lock size={44} color="#dc2626" style={{ margin: '0 auto 16px auto' }} />
        <h2 style={{ fontSize: '20px', fontWeight: 800, marginBottom: '8px' }}>Acesso Restrito</h2>
        <p style={{ color: 'var(--text--secondary)', fontSize: '14px', lineHeight: 1.5 }}>
          A esteira de curadoria é restrita a administradores ativos da EMSERH. Seu perfil não possui permissão para visualizar
          ou gerenciar pendências institucionais.
        </p>
      </div>
    );
  }

  const isPublished = selectedItem?.status === 'published';

  return (
    <div className="curation-container">
      {/* Barra de Cabeçalho e Filtros */}
      <div className="curation-header-bar">
        <div>
          <h2 style={{ fontSize: '24px', fontWeight: 800, letterSpacing: '-0.02em', display: 'flex', alignItems: 'center', gap: '10px' }}>
            <ClipboardCheck size={26} color="var(--emserh-blue-2)" />
            <span>Esteira de Curadoria Mínima</span>
          </h2>
          <p style={{ color: 'var(--text--secondary)', fontSize: '13.5px', marginTop: '4px' }}>
            Triagem, edição de respostas oficiais, aprovação e publicação de conhecimento homologado.
          </p>
        </div>

        {/* Abas de Filtro de Status (Sem status 'archived') */}
        <div className="filter-tabs" role="tablist">
          <Filter size={15} style={{ marginLeft: '8px', color: 'var(--text--tertiary)' }} />
          {(['all', 'pending', 'approved', 'rejected', 'published'] as const).map((st) => (
            <button
              key={st}
              type="button"
              className={`filter-tab-btn ${statusFilter === st ? 'active' : ''}`}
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
        <div className="alert-box alert-error" role="alert">
          <AlertTriangle size={18} />
          <span>{errorMsg}</span>
        </div>
      )}

      {successToast && (
        <div className="alert-box alert-success" role="status">
          <CheckCircle2 size={18} />
          <span>{successToast}</span>
        </div>
      )}

      {/* Layout Duas Colunas: Lista e Detalhe */}
      <div className="curation-layout">
        {/* Coluna Esquerda: Lista de Itens */}
        <div className="card-ds" style={{ padding: '16px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', paddingBottom: '8px', borderBottom: '1px solid var(--border--primary)' }}>
            <span style={{ fontWeight: 700, fontSize: '13px' }}>Itens na Fila</span>
            <span className="brand-tag">{totalCount} registros</span>
          </div>

          {loading ? (
            <div style={{ textAlign: 'center', padding: '40px 0', color: 'var(--text--tertiary)' }}>
              <Loader2 size={24} style={{ animation: 'spinSlow 1s linear infinite', margin: '0 auto 8px auto' }} />
              <p style={{ fontSize: '13px' }}>Carregando pendências...</p>
            </div>
          ) : items.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '40px 10px', color: 'var(--text--secondary)', fontSize: '13px' }}>
              Nenhum item encontrado para o filtro selecionado.
            </div>
          ) : (
            <div className="curation-list" data-testid="curation-items-list">
              {items.map((item) => (
                <div
                  key={item.id}
                  className={`curation-card ${selectedItem?.id === item.id ? 'selected' : ''}`}
                  onClick={() => handleSelectItem(item)}
                  data-testid={`curation-card-${item.id}`}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
                    <span className={`status-badge ${item.status}`}>
                      {item.status === 'pending' && 'Pendente'}
                      {item.status === 'approved' && 'Aprovada'}
                      {item.status === 'rejected' && 'Rejeitada'}
                      {item.status === 'published' && 'Publicada'}
                    </span>
                    <span style={{ fontSize: '10.5px', color: 'var(--text--tertiary)', fontFamily: 'var(--font-mono)' }}>
                      {new Date(item.created_at).toLocaleDateString('pt-BR')}
                    </span>
                  </div>

                  <p style={{ fontSize: '13.5px', fontWeight: 600, color: 'var(--text--primary)', lineHeight: 1.35 }}>
                    {item.user_question.length > 75 ? `${item.user_question.slice(0, 75)}...` : item.user_question}
                  </p>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '11px', color: 'var(--text--tertiary)' }}>
                    <span>Motivo:</span>
                    <code style={{ fontFamily: 'var(--font-mono)', color: 'var(--text--secondary)' }}>
                      {item.escalation_reason}
                    </code>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Coluna Direita: Workspace de Revisão do Item Selecionado */}
        {selectedItem ? (
          <div className="curation-detail-pane" data-testid="curation-detail-pane">
            {/* Cabeçalho do Detalhe com Status e Alerta de Publicado */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '12px' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
                  <span className={`status-badge ${selectedItem.status}`}>
                    {selectedItem.status === 'pending' && 'Pendente de Revisão'}
                    {selectedItem.status === 'approved' && 'Aprovada'}
                    {selectedItem.status === 'rejected' && 'Rejeitada'}
                    {selectedItem.status === 'published' && 'Publicada no Acervo'}
                  </span>
                  <span style={{ fontSize: '11px', color: 'var(--text--tertiary)', fontFamily: 'var(--font-mono)' }}>
                    ID: {selectedItem.id.slice(0, 8)}...
                  </span>
                </div>
                <div style={{ fontSize: '12px', color: 'var(--text--secondary)' }}>
                  Registrado em: {new Date(selectedItem.created_at).toLocaleString('pt-BR')}
                  {selectedItem.published_at && (
                    <> · Publicado em: {new Date(selectedItem.published_at).toLocaleString('pt-BR')}</>
                  )}
                </div>
              </div>

              {isPublished && (
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    padding: '6px 14px',
                    borderRadius: 'var(--radius-max)',
                    backgroundColor: 'rgba(46, 125, 50, 0.12)',
                    color: '#2e7d32',
                    border: '1px solid rgba(46, 125, 50, 0.3)',
                    fontSize: '12.5px',
                    fontWeight: 700,
                  }}
                  data-testid="published-lock-indicator"
                >
                  <Lock size={14} />
                  <span>Registro Imutável (Somente Leitura)</span>
                </div>
              )}
            </div>

            {/* Pergunta do Colaborador */}
            <div className="form-group">
              <label className="form-label">
                <FileText size={14} /> Pergunta do Colaborador
              </label>
              <div
                style={{
                  padding: '14px 18px',
                  backgroundColor: 'var(--background--secondary)',
                  borderRadius: 'var(--radius-s)',
                  fontSize: '14.5px',
                  fontWeight: 600,
                  color: 'var(--text--primary)',
                  lineHeight: 1.45,
                }}
              >
                {selectedItem.user_question}
              </div>
            </div>

            {/* Resposta Gerada pelo RAG */}
            <div className="form-group">
              <label className="form-label">Resposta Gerada Originalmente pelo Modelo</label>
              <div
                style={{
                  padding: '12px 16px',
                  backgroundColor: 'var(--background--default)',
                  border: '1px solid var(--border--primary)',
                  borderRadius: 'var(--radius-s)',
                  fontSize: '13.5px',
                  color: selectedItem.generated_answer ? 'var(--text--primary)' : 'var(--text--tertiary)',
                  fontStyle: selectedItem.generated_answer ? 'normal' : 'italic',
                  lineHeight: 1.5,
                }}
              >
                {selectedItem.generated_answer || 'Nenhuma resposta gerada (pergunta não fundamentada ou erro de IA).'}
              </div>
            </div>

            {/* Fontes Recuperadas */}
            {selectedItem.retrieved_sources && selectedItem.retrieved_sources.length > 0 && (
              <div className="form-group">
                <label className="form-label">Fontes Documentais Anexadas ({selectedItem.retrieved_sources.length})</label>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  {selectedItem.retrieved_sources.map((src: SourceCitation, i: number) => (
                    <div
                      key={i}
                      style={{
                        padding: '10px 14px',
                        backgroundColor: 'var(--background--secondary)',
                        borderRadius: 'var(--radius-xs)',
                        fontSize: '12px',
                        display: 'flex',
                        justifyContent: 'space-between',
                      }}
                    >
                      <span style={{ fontWeight: 600, color: 'var(--emserh-blue-1)' }}>{src.file_name}</span>
                      {src.similarity && <span>Similaridade: {Math.round(src.similarity * 100)}%</span>}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Editor de Resposta Validada */}
            <div className="form-group">
              <label className="form-label" htmlFor="validated-answer-input">
                Resposta Oficial Validada pela Curadoria {isPublished ? '(Bloqueada)' : '(Obrigatória para Publicação)'}
              </label>
              <textarea
                id="validated-answer-input"
                className="form-textarea"
                placeholder="Redija a resposta oficial institucional homologada..."
                value={validatedAnswerText}
                onChange={(e) => setValidatedAnswerText(e.target.value)}
                disabled={isPublished || actionLoading}
                readOnly={isPublished}
                data-testid="validated-answer-textarea"
              />
            </div>

            {/* Anotações Internas do Revisor */}
            <div className="form-group">
              <label className="form-label" htmlFor="reviewer-notes-input">
                Anotações do Curador / Justificativa
              </label>
              <input
                id="reviewer-notes-input"
                type="text"
                className="form-input"
                placeholder="Ex: Validado com base no Manual SGQ Rev04, Seção 3.2"
                value={reviewerNotesText}
                onChange={(e) => setReviewerNotesText(e.target.value)}
                disabled={isPublished || actionLoading}
                readOnly={isPublished}
              />
            </div>

            {/* Barra de Ações Administrativas (Bloqueada para itens publicados) */}
            {!isPublished ? (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '12px', marginTop: '12px', paddingTop: '16px', borderTop: '1px solid var(--border--primary)' }}>
                <div style={{ display: 'flex', gap: '10px' }}>
                  <button
                    type="button"
                    className="btn-ds btn-ds-secondary btn-ds-sm"
                    onClick={handleSaveAnswer}
                    disabled={actionLoading}
                    data-testid="save-answer-btn"
                  >
                    Salvar Rascunho
                  </button>

                  <button
                    type="button"
                    className="btn-ds btn-ds-danger btn-ds-sm"
                    onClick={handleReject}
                    disabled={actionLoading}
                    data-testid="reject-item-btn"
                  >
                    <XCircle size={15} />
                    <span>Rejeitar</span>
                  </button>
                </div>

                <div style={{ display: 'flex', gap: '10px' }}>
                  <button
                    type="button"
                    className="btn-ds btn-ds-secondary"
                    onClick={handleApprove}
                    disabled={actionLoading}
                    data-testid="approve-item-btn"
                  >
                    <CheckCircle2 size={16} color="var(--emserh-blue-2)" />
                    <span>Aprovar</span>
                  </button>

                  <button
                    type="button"
                    className="btn-ds btn-ds-emserh"
                    onClick={handlePublish}
                    disabled={actionLoading || !validatedAnswerText.trim()}
                    data-testid="publish-item-btn"
                  >
                    <UploadCloud size={16} />
                    <span>Publicar no Acervo</span>
                  </button>
                </div>
              </div>
            ) : (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  padding: '12px 16px',
                  borderRadius: 'var(--radius-s)',
                  backgroundColor: 'var(--background--secondary)',
                  color: 'var(--text--secondary)',
                  fontSize: '12.5px',
                  marginTop: '10px',
                }}
              >
                <Info size={16} color="var(--emserh-blue-1)" />
                <span>
                  Este registro foi homologado e sua resposta é imutável. Você pode sincronizar novamente a resposta validada
                  com o acervo de busca sem alterar o registro de curadoria.
                </span>
                <button
                  type="button"
                  className="btn-ds btn-ds-secondary"
                  onClick={handlePublish}
                  disabled={actionLoading}
                  data-testid="resync-published-item-btn"
                >
                  <UploadCloud size={16} />
                  <span>{actionLoading ? 'Sincronizando…' : 'Sincronizar acervo de busca'}</span>
                </button>
              </div>
            )}
          </div>
        ) : (
          <div className="card-ds" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '300px', color: 'var(--text--tertiary)' }}>
            Selecione uma dúvida da fila para inspecionar e revisar.
          </div>
        )}
      </div>
    </div>
  );
};
