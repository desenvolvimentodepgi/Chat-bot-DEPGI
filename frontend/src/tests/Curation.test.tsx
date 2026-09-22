import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { CurationScreen } from '../pages/CurationScreen';
import { AuthProvider } from '../context/AuthContext';
import { api, CurationItem } from '../services/api';

describe('CurationScreen Component', () => {
  const adminUser = {
    id: 'admin-001',
    email: 'alicio.souza@emserh.ma.gov.br',
    role: 'admin' as const,
    status: 'active' as const,
    nome: 'Alicio Souza',
  };

  const setupAdmin = () => {
    localStorage.setItem('emserh_jwt_token', 'valid-admin-token');
    localStorage.setItem('emserh_user_profile', JSON.stringify(adminUser));
  };

  const mockPendingItem: CurationItem = {
    id: 'item-uuid-1',
    user_question: 'Qual o valor da diária de viagem para São Luís?',
    generated_answer: null,
    status: 'pending',
    escalation_reason: 'no_evidence',
    retrieved_sources: [],
    validated_answer: null,
    reviewer_id: null,
    reviewer_notes: null,
    created_at: '2026-09-21T10:00:00Z',
  };

  const mockPublishedItem: CurationItem = {
    id: 'item-uuid-published',
    user_question: 'Qual o horário do ambulatório?',
    generated_answer: 'Atendimento das 07h às 19h.',
    status: 'published',
    escalation_reason: 'user_reported_incorrect',
    retrieved_sources: [{ file_name: 'portaria.pdf', similarity: 0.95 }],
    validated_answer: 'O ambulatório funciona de segunda a sexta, das 07h às 19h.',
    reviewer_id: 'admin-001',
    reviewer_notes: 'Homologado com base na Portaria 10/2026',
    created_at: '2026-09-20T08:00:00Z',
    published_at: '2026-09-21T12:00:00Z',
  };

  it('bloqueia acesso para usuário comum exibindo aviso de acesso restrito', () => {
    localStorage.setItem('emserh_jwt_token', 'user-token');
    localStorage.setItem(
      'emserh_user_profile',
      JSON.stringify({
        id: 'user-002',
        email: 'user@emserh.ma.gov.br',
        role: 'user',
        status: 'active',
      })
    );

    render(
      <AuthProvider>
        <CurationScreen />
      </AuthProvider>
    );

    expect(screen.getByText(/Acesso Restrito/i)).toBeInTheDocument();
    expect(
      screen.getByText(/A esteira de curadoria é restrita a administradores ativos da EMSERH/i)
    ).toBeInTheDocument();
  });

  it('lista itens da fila e permite que o administrador edite e aprove uma resposta', async () => {
    setupAdmin();

    vi.spyOn(api, 'listCuration').mockResolvedValueOnce({
      total: 1,
      items: [mockPendingItem],
      limit: 50,
      offset: 0,
    });

    const approvedItem: CurationItem = {
      ...mockPendingItem,
      status: 'approved',
      validated_answer: 'O valor da diária é R$ 220,00 conforme Tabela Anexo II.',
    };

    vi.spyOn(api, 'approveCuration').mockResolvedValueOnce(approvedItem);

    render(
      <AuthProvider>
        <CurationScreen />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(
        screen.getAllByText(/Qual o valor da diária de viagem para São Luís\?/i).length
      ).toBeGreaterThanOrEqual(1);
    });

    // Edita a resposta validada
    const textarea = screen.getByTestId('validated-answer-textarea');
    fireEvent.change(textarea, {
      target: { value: 'O valor da diária é R$ 220,00 conforme Tabela Anexo II.' },
    });

    // Clica em Aprovar
    const approveBtn = screen.getByTestId('approve-item-btn');
    fireEvent.click(approveBtn);

    await waitFor(() => {
      expect(screen.getByText(/Item aprovado com sucesso!/i)).toBeInTheDocument();
    });
  });

  it('bloqueia estritamente a edição e ações em itens com status published (Somente Leitura)', async () => {
    setupAdmin();

    vi.spyOn(api, 'listCuration').mockResolvedValueOnce({
      total: 1,
      items: [mockPublishedItem],
      limit: 50,
      offset: 0,
    });

    render(
      <AuthProvider>
        <CurationScreen />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText(/Publicada no Acervo/i)).toBeInTheDocument();
    });

    // Indicador de bloqueio
    expect(screen.getByTestId('published-lock-indicator')).toBeInTheDocument();
    expect(screen.getByText(/Registro Imutável \(Somente Leitura\)/i)).toBeInTheDocument();

    // Textarea deve estar desabilitada/readOnly
    const textarea = screen.getByTestId('validated-answer-textarea') as HTMLTextAreaElement;
    expect(textarea.readOnly).toBe(true);

    // Botões de ação NÃO devem estar visíveis
    expect(screen.queryByTestId('approve-item-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('reject-item-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('publish-item-btn')).not.toBeInTheDocument();
  });

  it('permite que o administrador rejeite um item com justificativa institucional', async () => {
    setupAdmin();

    vi.spyOn(api, 'listCuration').mockResolvedValueOnce({
      total: 1,
      items: [mockPendingItem],
      limit: 50,
      offset: 0,
    });

    const rejectedItem: CurationItem = {
      ...mockPendingItem,
      status: 'rejected',
      reviewer_notes: 'Pergunta fora do escopo normativo.',
    };

    vi.spyOn(api, 'rejectCuration').mockResolvedValueOnce(rejectedItem);

    render(
      <AuthProvider>
        <CurationScreen />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId('reject-item-btn')).toBeInTheDocument();
    });

    const rejectBtn = screen.getByTestId('reject-item-btn');
    fireEvent.click(rejectBtn);

    await waitFor(() => {
      expect(screen.getByText(/Item rejeitado com registro de auditoria./i)).toBeInTheDocument();
    });
  });

  it('permite que o administrador publique um item que possui resposta validada', async () => {
    setupAdmin();

    const approvedItemWithAnswer: CurationItem = {
      ...mockPendingItem,
      status: 'approved',
      validated_answer: 'Resposta validada completa e auditada.',
    };

    vi.spyOn(api, 'listCuration').mockResolvedValueOnce({
      total: 1,
      items: [approvedItemWithAnswer],
      limit: 50,
      offset: 0,
    });

    const publishedItem: CurationItem = {
      ...approvedItemWithAnswer,
      status: 'published',
      published_at: '2026-09-21T15:00:00Z',
    };

    vi.spyOn(api, 'publishCuration').mockResolvedValueOnce(publishedItem);

    render(
      <AuthProvider>
        <CurationScreen />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId('publish-item-btn')).toBeInTheDocument();
    });

    const publishBtn = screen.getByTestId('publish-item-btn');
    fireEvent.click(publishBtn);

    await waitFor(() => {
      expect(
        screen.getByText(/Item homologado e publicado com sucesso no acervo documental!/i)
      ).toBeInTheDocument();
    });
  });
});
