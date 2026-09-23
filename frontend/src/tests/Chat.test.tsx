import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { ChatScreen } from '../pages/ChatScreen';
import { AuthProvider } from '../context/AuthContext';
import { api, ChatQueryResponse } from '../services/api';

describe('ChatScreen Component', () => {
  const fakeUser = {
    id: 'user-001',
    email: 'colaborador@emserh.ma.gov.br',
    role: 'user' as const,
    status: 'active' as const,
    nome: 'Colaborador Teste',
  };

  const setupAuth = () => {
    localStorage.setItem('emserh_jwt_token', 'valid-jwt-token');
    localStorage.setItem('emserh_user_profile', JSON.stringify(fakeUser));
  };

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('envia pergunta ao assistente RAG e exibe resposta fundamentada com fontes', async () => {
    setupAuth();

    const fakeRagResponse: ChatQueryResponse = {
      query: 'Qual o horário do SGQ?',
      answer: 'O **Sistema de Gestão da Qualidade** funciona das 08h às 18h segundo o manual.',
      grounding_status: 'answered',
      attribution: { status: 'verified' },
      similarity_scores: [0.89],
      model_name: 'qwen3-4b',
      sources: [
        {
          support_status: 'verified',
          file_name: 'MAN-0001-Manual do SGQ_Rev04.pdf',
          similarity: 0.89,
          page_number: 12,
          snippet: 'O horário padrão de atendimento da equipe da qualidade é das 08h às 18h.',
        },
      ],
    };

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeRagResponse);

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua dúvida institucional/i);
    const sendBtn = screen.getByRole('button', { name: /Consultar/i });

    fireEvent.change(input, { target: { value: 'Qual o horário do SGQ?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(screen.getByText('Sistema de Gestão da Qualidade')).toBeInTheDocument();
      expect(screen.getByTestId('response-source')).toHaveTextContent('MAN-0001-Manual do SGQ_Rev04.pdf');
      expect(screen.queryByText(/Fontes Consultadas/i)).not.toBeInTheDocument();
      expect(screen.queryByTestId('toggle-sources-btn')).not.toBeInTheDocument();
    });
  });

  it('permite que o usuário sinalize uma resposta como incorreta e exibe feedback de sucesso', async () => {
    setupAuth();

    const fakeRagResponse: ChatQueryResponse = {
      query: 'Ouvidoria funciona nos sábados?',
      answer: 'A ouvidoria atende normalmente aos sábados.',
      grounding_status: 'answered',
      attribution: { status: 'verified' },
      similarity_scores: [0.72],
      model_name: 'qwen3-4b',
      sources: [],
    };

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeRagResponse);
    vi.spyOn(api, 'flagResponse').mockResolvedValueOnce({
      id: 'curation-item-999',
      status: 'pending',
      escalation_reason: 'user_reported_incorrect',
      message: 'Resposta sinalizada com sucesso',
    });

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua dúvida institucional/i);
    const sendBtn = screen.getByRole('button', { name: /Consultar/i });

    fireEvent.change(input, { target: { value: 'Ouvidoria funciona nos sábados?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(screen.getByText(/A ouvidoria atende normalmente aos sábados./i)).toBeInTheDocument();
    });

    // Clica no botão de sinalizar resposta
    const flagBtn = screen.getByTestId('flag-response-btn');
    fireEvent.click(flagBtn);

    // Modal deve abrir
    expect(screen.getByText(/Você está sinalizando esta resposta/i)).toBeInTheDocument();

    // Confirma sinalização
    const confirmBtn = screen.getByRole('button', { name: /Confirmar Sinalização/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(
        screen.getByText(/Resposta sinalizada com sucesso! A equipe de curadoria analisará o apontamento./i)
      ).toBeInTheDocument();
      expect(screen.getByText(/Sinalizada para Curadoria/i)).toBeInTheDocument();
    });
  });

  it('uma interação aparece no histórico com pergunta, resposta, status de fundamentação e fontes', async () => {
    setupAuth();

    const fakeResponse: ChatQueryResponse = {
      query: 'Qual é o procedimento para aquisição de insumos?',
      answer: 'A aquisição de insumos segue o fluxo do manual de suprimentos SUP-002.',
      grounding_status: 'answered',
      attribution: { status: 'verified' },
      similarity_scores: [0.94],
      model_name: 'qwen3-4b',
      sources: [
        {
          support_status: 'verified',
          file_name: 'SUP-002-Manual de Suprimentos.pdf',
          similarity: 0.94,
          page_number: 4,
          snippet: 'O fluxo de compras inicia com a solicitação departamental aprovada.',
        },
      ],
    };

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeResponse);

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua dúvida institucional/i);
    const sendBtn = screen.getByRole('button', { name: /Consultar/i });

    fireEvent.change(input, { target: { value: 'Qual é o procedimento para aquisição de insumos?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(screen.getByText('Qual é o procedimento para aquisição de insumos?')).toBeInTheDocument();
      expect(screen.getByText('A aquisição de insumos segue o fluxo do manual de suprimentos SUP-002.')).toBeInTheDocument();
      expect(screen.getByTestId('grounding-badge')).toHaveTextContent(/Fundamentada/i);
      expect(screen.getByTestId('response-source')).toHaveTextContent('SUP-002-Manual de Suprimentos.pdf');
      expect(screen.queryByText(/Fontes Consultadas/i)).not.toBeInTheDocument();
    });

    const interactions = screen.getAllByTestId('chat-interaction');
    expect(interactions).toHaveLength(1);
    expect(screen.getByTestId('history-counter')).toHaveTextContent('1 de 5');
  });

  it('cinco interações são preservadas no histórico', async () => {
    setupAuth();

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua dúvida institucional/i);
    const sendBtn = screen.getByRole('button', { name: /Consultar/i });

    for (let i = 1; i <= 5; i++) {
      const fakeResponse: ChatQueryResponse = {
        query: `Pergunta número ${i}`,
        answer: `Resposta correspondente ${i}`,
        grounding_status: 'answered',
        attribution: { status: 'verified' },
        similarity_scores: [0.85],
        model_name: 'qwen3-4b',
        sources: [
          {
            support_status: 'verified',
            file_name: `doc-${i}.pdf`,
            similarity: 0.85,
            page_number: i,
            snippet: `Trecho normativo ${i}`,
          },
        ],
      };

      vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeResponse);

      fireEvent.change(input, { target: { value: `Pergunta número ${i}` } });
      fireEvent.click(sendBtn);

      await waitFor(() => {
        expect(screen.getByText(`Resposta correspondente ${i}`)).toBeInTheDocument();
      });
    }

    // Verifica que todas as 5 interações estão presentes
    const interactions = screen.getAllByTestId('chat-interaction');
    expect(interactions).toHaveLength(5);
    expect(screen.getByTestId('history-counter')).toHaveTextContent('5 de 5');

    for (let i = 1; i <= 5; i++) {
      expect(screen.getByText(`Pergunta número ${i}`)).toBeInTheDocument();
      expect(screen.getByText(`Resposta correspondente ${i}`)).toBeInTheDocument();
    }
  });

  it('a sexta interação remove somente a mais antiga do histórico', async () => {
    setupAuth();

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua dúvida institucional/i);
    const sendBtn = screen.getByRole('button', { name: /Consultar/i });

    // Insere 6 interações consecutivas
    for (let i = 1; i <= 6; i++) {
      const fakeResponse: ChatQueryResponse = {
        query: `Pergunta número ${i}`,
        answer: `Resposta correspondente ${i}`,
        grounding_status: 'answered',
        attribution: { status: 'verified' },
        similarity_scores: [0.85],
        model_name: 'qwen3-4b',
        sources: [
          {
            support_status: 'verified',
            file_name: `doc-${i}.pdf`,
            similarity: 0.85,
            page_number: i,
            snippet: `Trecho normativo ${i}`,
          },
        ],
      };

      vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeResponse);

      fireEvent.change(input, { target: { value: `Pergunta número ${i}` } });
      fireEvent.click(sendBtn);

      await waitFor(() => {
        expect(screen.getByText(`Resposta correspondente ${i}`)).toBeInTheDocument();
      });
    }

    // O total de interações deve ser exatamente 5
    const interactions = screen.getAllByTestId('chat-interaction');
    expect(interactions).toHaveLength(5);
    expect(screen.getByTestId('history-counter')).toHaveTextContent('5 de 5');

    // A primeira (mais antiga) foi removida
    expect(screen.queryByText('Pergunta número 1')).not.toBeInTheDocument();
    expect(screen.queryByText('Resposta correspondente 1')).not.toBeInTheDocument();

    // As interações 2, 3, 4, 5 e 6 devem estar preservadas
    for (let i = 2; i <= 6; i++) {
      expect(screen.getByText(`Pergunta número ${i}`)).toBeInTheDocument();
      expect(screen.getByText(`Resposta correspondente ${i}`)).toBeInTheDocument();
    }
  });

  it('uma resposta com erro não quebra o histórico de interações existentes', async () => {
    setupAuth();

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua dúvida institucional/i);
    const sendBtn = screen.getByRole('button', { name: /Consultar/i });

    // 1. Envia a primeira interação com sucesso
    const fakeResponse: ChatQueryResponse = {
      query: 'Pergunta válida anterior',
      answer: 'Resposta válida preservada',
      grounding_status: 'answered',
      attribution: { status: 'verified' },
      similarity_scores: [0.9],
      model_name: 'qwen3-4b',
      sources: [],
    };

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce(fakeResponse);

    fireEvent.change(input, { target: { value: 'Pergunta válida anterior' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(screen.getByText('Resposta válida preservada')).toBeInTheDocument();
    });

    expect(screen.getAllByTestId('chat-interaction')).toHaveLength(1);

    // 2. Simula erro na segunda pergunta
    vi.spyOn(api, 'queryChat').mockRejectedValueOnce(new Error('Serviço RAG indisponível no momento'));

    fireEvent.change(input, { target: { value: 'Pergunta que vai falhar' } });
    fireEvent.click(sendBtn);

    // Deve exibir o erro no alerta
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/Serviço RAG indisponível no momento/i);
    });

    // O histórico da interação anterior permanece intacto e funcional
    const interactions = screen.getAllByTestId('chat-interaction');
    expect(interactions).toHaveLength(1);
    expect(screen.getByText('Pergunta válida anterior')).toBeInTheDocument();
    expect(screen.getByText('Resposta válida preservada')).toBeInTheDocument();
    expect(screen.getByTestId('history-counter')).toHaveTextContent('1 de 5');
  });

  it('trata timeout e AbortError com mensagem clara e encerra o estado de loading', async () => {
    setupAuth();

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua dúvida institucional/i);
    const sendBtn = screen.getByRole('button', { name: /Consultar/i });

    // Simula AbortError decorrente do AbortController / timeout
    const abortError = new Error('Tempo limite de resposta excedido (60s). O serviço demorou muito para responder.');
    abortError.name = 'AbortError';
    vi.spyOn(api, 'queryChat').mockRejectedValueOnce(abortError);

    fireEvent.change(input, { target: { value: 'Pergunta que sofre timeout' } });
    fireEvent.click(sendBtn);

    // Deve exibir a mensagem clara de tempo limite
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        /O serviço demorou muito para responder\. Tempo limite excedido\. Por favor, tente novamente\./i
      );
    });

    // Deve encerrar o loading e reabilitar o input para nova tentativa
    expect(screen.queryByText(/Processando consulta/i)).not.toBeInTheDocument();
    expect(input).not.toBeDisabled();
  });
});
