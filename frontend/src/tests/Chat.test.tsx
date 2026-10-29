import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { ChatScreen } from '../pages/ChatScreen';
import { AuthProvider } from '../context/AuthContext';
import { api, ChatQueryResponse } from '../services/api';

describe('ChatScreen Component - Reconstrução Opção 8', () => {
  const fakeUser = {
    id: 'user-001',
    email: 'alicio.souza@emserh.ma.gov.br',
    role: 'admin' as const,
    status: 'active' as const,
    nome: 'Alicio Souza',
  };

  const setupAuth = (user = fakeUser) => {
    localStorage.setItem('emserh_jwt_token', 'valid-jwt-token');
    localStorage.setItem('emserh_user_profile', JSON.stringify(user));
  };

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renderiza os elementos estruturais da barra lateral e cabeçalho principal', () => {
    setupAuth();

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    expect(screen.getByAltText(/EMSERH — Empresa Maranhense de Serviços Hospitalares/i)).toBeInTheDocument();
    expect(screen.getByText('EMSERH - DEPGI')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Chat/i })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: /Curadoria/i })).toBeInTheDocument();
    expect(screen.getAllByText('Alicio Souza').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('ADMIN')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Night Mode/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Sair/i })).toBeInTheDocument();

    expect(screen.getByRole('heading', { level: 1, name: /Assistente institucional/i })).toBeInTheDocument();
    expect(screen.queryByText('Conversa de demonstração')).not.toBeInTheDocument();
  });

  it('inicia sem mensagens estáticas de exemplo e exibe estado inicial limpo', () => {
    setupAuth();

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    expect(screen.getByTestId('chat-empty-state')).toBeInTheDocument();
    expect(screen.getByText('Como posso ajudar hoje?')).toBeInTheDocument();
    expect(screen.queryByText('O manual de gestão da qualidade.')).not.toBeInTheDocument();
  });

  it('exibe o indicador de pensando enquanto aguarda resposta da API', async () => {
    setupAuth();

    let resolvePromise: (value: ChatQueryResponse) => void;
    const promise = new Promise<ChatQueryResponse>((resolve) => {
      resolvePromise = resolve;
    });

    vi.spyOn(api, 'queryChat').mockReturnValueOnce(promise);

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua/i);
    const sendBtn = screen.getByRole('button', { name: /Enviar/i });

    fireEvent.change(input, { target: { value: 'Consultar portaria' } });
    fireEvent.click(sendBtn);

    // Mensagem do usuário adicionada
    expect(screen.getByText('Consultar portaria')).toBeInTheDocument();

    // Estado pensando visível
    expect(screen.getByTestId('message-thinking')).toBeInTheDocument();
    expect(screen.getByText('Pensando')).toBeInTheDocument();

    // Resolve resposta
    resolvePromise!({
      query: 'Consultar portaria',
      answer: 'Portaria encontrada: 045/2026.',
      grounding_status: 'answered',
      sources: [],
      similarity_scores: [],
      model_name: 'gemini-1.5-flash',
    });

    await waitFor(() => {
      expect(screen.queryByTestId('message-thinking')).not.toBeInTheDocument();
      expect(screen.getByText('Portaria encontrada: 045/2026.')).toBeInTheDocument();
    });
  });

  it('renderiza o link com o nome do arquivo da fonte documental', async () => {
    setupAuth();

    const fakeRagResponse: ChatQueryResponse = {
      query: 'Onde está a política de qualidade?',
      answer: 'Está no manual da qualidade da EMSERH.',
      grounding_status: 'answered',
      sources: [
        {
          file_name: 'Manual_Gestao_Qualidade_2026.pdf',
          url: 'https://emserh.ma.gov.br/docs/manual-qualidade.pdf',
        },
      ],
      similarity_scores: [0.94],
      model_name: 'gemini-1.5-flash',
    };

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeRagResponse);

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua/i);
    const sendBtn = screen.getByRole('button', { name: /Enviar/i });

    fireEvent.change(input, { target: { value: 'Onde está a política de qualidade?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      const sourceLink = screen.getByRole('link', { name: /Manual_Gestao_Qualidade_2026\.pdf/i });
      expect(sourceLink).toBeInTheDocument();
      expect(sourceLink).toHaveAttribute('href', 'https://emserh.ma.gov.br/docs/manual-qualidade.pdf');
      expect(sourceLink).toHaveAttribute('target', '_blank');
    });
  });

  it('permite sinalizar resposta para a curadoria abrindo o pop-up modal', async () => {
    setupAuth();

    const fakeRagResponse: ChatQueryResponse = {
      query: 'Qual a portaria do SGQ?',
      answer: 'A portaria é a PORT-001/2026.',
      grounding_status: 'answered',
      sources: [],
      similarity_scores: [],
      model_name: 'gemini-1.5-flash',
    };

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeRagResponse);
    const flagSpy = vi.spyOn(api, 'flagResponse').mockResolvedValueOnce({
      status: 'pending_review',
      escalation_reason: 'user_reported_incorrect',
      message: 'Item encaminhado para curadoria.',
    });

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua/i);
    const sendBtn = screen.getByRole('button', { name: /Enviar/i });

    fireEvent.change(input, { target: { value: 'Qual a portaria do SGQ?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(screen.getByText('A portaria é a PORT-001/2026.')).toBeInTheDocument();
    });

    // Clica no botão de sinalizar para curadoria
    const flagBtn = screen.getByTestId('flag-response-btn');
    fireEvent.click(flagBtn);

    // Modal de confirmação deve abrir
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Sinalizar para Curadoria/i })).toBeInTheDocument();

    // Confirma envio
    const confirmBtn = screen.getByRole('button', { name: /Confirmar Sinalização/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(flagSpy).toHaveBeenCalledWith(
        'Qual a portaria do SGQ?',
        'valid-jwt-token',
        'A portaria é a PORT-001/2026.'
      );
      expect(screen.getByText('Sinalizada para Curadoria')).toBeInTheDocument();
    });
  });

  it('bloqueia o envio de mensagens vazias ou apenas com espaços', () => {
    setupAuth();
    const querySpy = vi.spyOn(api, 'queryChat');

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua/i);
    const sendBtn = screen.getByRole('button', { name: /Enviar/i });

    fireEvent.change(input, { target: { value: '    ' } });
    fireEvent.click(sendBtn);

    expect(querySpy).not.toHaveBeenCalled();
  });

  it('permite envio via teclado pressionando Enter', async () => {
    setupAuth();

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce({
      query: 'Pergunta via enter',
      answer: 'Resposta processada com sucesso.',
      grounding_status: 'answered',
      sources: [],
      similarity_scores: [],
      model_name: 'gemini-1.5-flash',
    });

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua/i);
    fireEvent.change(input, { target: { value: 'Pergunta via enter' } });
    fireEvent.keyDown(input, { key: 'Enter', shiftKey: false });

    await waitFor(() => {
      expect(screen.getByText('Resposta processada com sucesso.')).toBeInTheDocument();
    });
  });

  it('chama onNavigateCuration ao clicar no botão Curadoria', () => {
    setupAuth();
    const onNavigateCuration = vi.fn();

    render(
      <AuthProvider>
        <ChatScreen onNavigateCuration={onNavigateCuration} />
      </AuthProvider>
    );

    const curationBtn = screen.getByRole('button', { name: /Curadoria/i });
    fireEvent.click(curationBtn);

    expect(onNavigateCuration).toHaveBeenCalledTimes(1);
  });

  it('oculta o botão Curadoria para usuários com perfil comum', () => {
    setupAuth({
      id: 'u-common',
      email: 'comum@emserh.ma.gov.br',
      role: 'user',
      status: 'active',
      nome: 'Usuário Comum',
    });

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    expect(screen.queryByRole('button', { name: /Curadoria/i })).not.toBeInTheDocument();
  });

  it('desduplica referências repetidas da mesma fonte documental, mostrando apenas 1 link', async () => {
    setupAuth();

    const fakeRagResponseWithDuplicates: ChatQueryResponse = {
      query: 'Quais os indicadores da DEPGI?',
      answer: 'Lista de indicadores da diretoria...',
      grounding_status: 'answered',
      sources: [
        {
          file_name: 'Anexo II – Painel de Indicadores da Diretoria.xlsx',
          url: 'https://docs.google.com/spreadsheets/d/123/edit',
          similarity: 0.88,
        },
        {
          file_name: 'Anexo II – Painel de Indicadores da Diretoria.xlsx',
          url: 'https://docs.google.com/spreadsheets/d/123/edit',
          similarity: 0.95,
        },
        {
          file_name: 'Anexo II – Painel de Indicadores da Diretoria.xlsx',
          url: 'https://docs.google.com/spreadsheets/d/123/edit',
          similarity: 0.82,
        },
      ],
      similarity_scores: [0.88, 0.95, 0.82],
      model_name: 'gemini-1.5-flash',
    };

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeRagResponseWithDuplicates);

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua/i);
    const sendBtn = screen.getByRole('button', { name: /Enviar/i });

    fireEvent.change(input, { target: { value: 'Quais os indicadores da DEPGI?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      const links = screen.getAllByRole('link', { name: /Anexo II – Painel de Indicadores da Diretoria\.xlsx/i });
      expect(links).toHaveLength(1);
      expect(links[0]).toHaveAttribute('href', 'https://docs.google.com/spreadsheets/d/123/edit');
    });
  });

  it('exibe todas as referências quando houver fontes distintas e não repete duplicadas', async () => {
    setupAuth();

    const fakeRagResponseWithMixedSources: ChatQueryResponse = {
      query: 'Quais as normas do SGQ e do Painel?',
      answer: 'Conforme o Manual do SGQ e o Painel de Indicadores...',
      grounding_status: 'answered',
      sources: [
        {
          file_name: 'Anexo II – Painel de Indicadores da Diretoria.xlsx',
          url: 'https://docs.google.com/spreadsheets/d/123/edit',
        },
        {
          file_name: 'Manual_Gestao_Qualidade_2026.pdf',
          url: 'https://emserh.ma.gov.br/docs/manual.pdf',
        },
        {
          file_name: 'Anexo II – Painel de Indicadores da Diretoria.xlsx',
          url: 'https://docs.google.com/spreadsheets/d/123/edit',
        },
      ],
      similarity_scores: [0.91, 0.89, 0.91],
      model_name: 'gemini-1.5-flash',
    };

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeRagResponseWithMixedSources);

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua/i);
    const sendBtn = screen.getByRole('button', { name: /Enviar/i });

    fireEvent.change(input, { target: { value: 'Quais as normas do SGQ e do Painel?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      const painelLinks = screen.getAllByRole('link', { name: /Anexo II – Painel de Indicadores da Diretoria\.xlsx/i });
      const manualLinks = screen.getAllByRole('link', { name: /Manual_Gestao_Qualidade_2026\.pdf/i });
      expect(painelLinks).toHaveLength(1);
      expect(manualLinks).toHaveLength(1);
    });
  });
});
