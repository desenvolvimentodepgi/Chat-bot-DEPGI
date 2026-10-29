import { describe, expect, it, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { AuthProvider } from '../context/AuthContext';
import { ChatScreen, ChatMessage } from '../pages/ChatScreen';
import { api } from '../services/api';

afterEach(() => vi.restoreAllMocks());

describe('ChatScreen - Formato e Atribuição de Mensagens', () => {
  it('renderiza as mensagens com coluna de autoria à esquerda e conteúdo à direita', () => {
    localStorage.setItem('emserh_jwt_token', 'test-token');
    localStorage.setItem(
      'emserh_user_profile',
      JSON.stringify({ id: 'u', role: 'admin', nome: 'Alicio Souza', status: 'active' })
    );

    const sampleMessages: ChatMessage[] = [
      {
        id: 'msg-01',
        role: 'user',
        author: 'Alicio Souza',
        initials: 'AS',
        timeLabel: '10:14',
        content: 'Olá! Preciso consultar um documento institucional.',
      },
      {
        id: 'msg-02',
        role: 'assistant',
        author: 'Assistente DEPGI',
        initials: 'DG',
        timeLabel: '10:14',
        content: 'Olá, Alicio! Qual documento você deseja localizar?',
      },
    ];

    render(
      <AuthProvider>
        <ChatScreen initialMessages={sampleMessages} />
      </AuthProvider>
    );

    const userMsgs = screen.getAllByTestId('message-user');
    const assistantMsgs = screen.getAllByTestId('message-assistant');

    expect(userMsgs.length).toBe(1);
    expect(assistantMsgs.length).toBe(1);

    // Verifica que cada linha do usuário contém avatar com iniciais 'AS' e nome 'Alicio Souza'
    expect(userMsgs[0]).toHaveTextContent('AS');
    expect(userMsgs[0]).toHaveTextContent('Alicio Souza');
    expect(userMsgs[0]).toHaveTextContent('10:14');
    expect(userMsgs[0]).toHaveTextContent('Olá! Preciso consultar um documento institucional.');

    // Verifica que cada linha do assistente contém iniciais 'DG' e nome 'Assistente DEPGI'
    expect(assistantMsgs[0]).toHaveTextContent('DG');
    expect(assistantMsgs[0]).toHaveTextContent('Assistente DEPGI');
    expect(assistantMsgs[0]).toHaveTextContent('10:14');
    expect(assistantMsgs[0]).toHaveTextContent('Olá, Alicio! Qual documento você deseja localizar?');
  });

  it('formata adequadamente nova resposta recebida do assistente institucional', async () => {
    localStorage.setItem('emserh_jwt_token', 'test-token');
    localStorage.setItem(
      'emserh_user_profile',
      JSON.stringify({ id: 'u', role: 'admin', nome: 'Alicio Souza', status: 'active' })
    );

    vi.spyOn(api, 'queryChat').mockResolvedValueOnce({
      query: 'Qual a missão da EMSERH?',
      answer: 'Promover serviços hospitalares e de saúde pública de excelência.',
      grounding_status: 'answered',
      sources: [],
    });

    render(
      <AuthProvider>
        <ChatScreen />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Digite sua/i);
    const sendBtn = screen.getByRole('button', { name: /Enviar/i });

    fireEvent.change(input, { target: { value: 'Qual a missão da EMSERH?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      const bodies = screen.getAllByTestId('message-assistant-body');
      const latestBody = bodies[bodies.length - 1];
      expect(latestBody).toHaveTextContent('Promover serviços hospitalares e de saúde pública de excelência.');
    });
  });
});
