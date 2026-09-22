import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { LoginScreen } from '../pages/LoginScreen';
import { AuthProvider } from '../context/AuthContext';
import { api } from '../services/api';

describe('LoginScreen Component', () => {
  it('renderiza os campos de e-mail institucional, senha e botão de entrar', () => {
    render(
      <AuthProvider>
        <LoginScreen />
      </AuthProvider>
    );

    expect(screen.getByLabelText(/E-mail Institucional/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Senha de Acesso/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Entrar no Sistema/i })).toBeInTheDocument();
  });

  it('bloqueia submissão com e-mail que não pertence ao domínio @emserh.ma.gov.br', async () => {
    render(
      <AuthProvider>
        <LoginScreen />
      </AuthProvider>
    );

    const emailInput = screen.getByLabelText(/E-mail Institucional/i);
    const passwordInput = screen.getByLabelText(/Senha de Acesso/i);
    const submitBtn = screen.getByRole('button', { name: /Entrar no Sistema/i });

    fireEvent.change(emailInput, { target: { value: 'usuario@gmail.com' } });
    fireEvent.change(passwordInput, { target: { value: 'SenhaSegura123!' } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(
        screen.getByText(/O login requer obrigatoriamente um e-mail institucional @emserh.ma.gov.br/i)
      ).toBeInTheDocument();
    });
  });

  it('exibe erro retornado pela API quando credenciais são inválidas', async () => {
    vi.spyOn(api, 'login').mockRejectedValueOnce(new Error('Credenciais inválidas'));

    render(
      <AuthProvider>
        <LoginScreen />
      </AuthProvider>
    );

    const emailInput = screen.getByLabelText(/E-mail Institucional/i);
    const passwordInput = screen.getByLabelText(/Senha de Acesso/i);
    const submitBtn = screen.getByRole('button', { name: /Entrar no Sistema/i });

    fireEvent.change(emailInput, { target: { value: 'colaborador@emserh.ma.gov.br' } });
    fireEvent.change(passwordInput, { target: { value: 'SenhaIncorreta' } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByText(/Credenciais inválidas/i)).toBeInTheDocument();
    });
  });

  it('realiza login com sucesso quando credenciais são válidas', async () => {
    const fakeResponse = {
      access_token: 'fake-jwt-token',
      token_type: 'bearer',
      user: {
        id: 'user-001',
        email: 'colaborador@emserh.ma.gov.br',
        role: 'user' as const,
        status: 'active' as const,
        nome: 'Maria Silva',
      },
    };

    vi.spyOn(api, 'login').mockResolvedValueOnce(fakeResponse);

    render(
      <AuthProvider>
        <LoginScreen />
      </AuthProvider>
    );

    const emailInput = screen.getByLabelText(/E-mail Institucional/i);
    const passwordInput = screen.getByLabelText(/Senha de Acesso/i);
    const submitBtn = screen.getByRole('button', { name: /Entrar no Sistema/i });

    fireEvent.change(emailInput, { target: { value: 'colaborador@emserh.ma.gov.br' } });
    fireEvent.change(passwordInput, { target: { value: 'SenhaCorreta123' } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(localStorage.getItem('emserh_jwt_token')).toBe('fake-jwt-token');
    });
  });
});
