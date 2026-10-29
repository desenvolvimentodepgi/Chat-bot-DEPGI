import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { LoginScreen } from '../pages/LoginScreen';
import { AuthProvider } from '../context/AuthContext';
import { api } from '../services/api';

describe('LoginScreen Component', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('renderiza os campos de login, senha, alternância de visibilidade e botão entrar com acessibilidade correta', () => {
    render(
      <AuthProvider>
        <LoginScreen />
      </AuthProvider>
    );

    const loginInput = screen.getByLabelText(/^Login$/i);
    expect(loginInput).toBeInTheDocument();
    expect(loginInput).toHaveAttribute('id', 'login');
    expect(loginInput).toHaveAttribute('name', 'login');

    const passwordInput = screen.getByLabelText(/^Senha$/i);
    expect(passwordInput).toBeInTheDocument();
    expect(passwordInput).toHaveAttribute('id', 'password');
    expect(passwordInput).toHaveAttribute('name', 'password');
    expect(passwordInput).toHaveAttribute('type', 'password');

    const toggleBtn = screen.getByRole('button', { name: /Mostrar senha/i });
    expect(toggleBtn).toBeInTheDocument();
    expect(toggleBtn).toHaveAttribute('aria-pressed', 'false');

    expect(screen.getByRole('button', { name: /Entrar/i })).toBeInTheDocument();

    const forgotLink = screen.getByRole('link', { name: /Esqueceu a senha\?/i });
    expect(forgotLink).toBeInTheDocument();
    expect(forgotLink).toHaveAttribute('href', '/recuperar-senha');
  });

  it('alterna a visibilidade da senha entre password e text', () => {
    render(
      <AuthProvider>
        <LoginScreen />
      </AuthProvider>
    );

    const passwordInput = screen.getByLabelText(/^Senha$/i);
    const toggleBtn = screen.getByRole('button', { name: /Mostrar senha/i });

    expect(passwordInput).toHaveAttribute('type', 'password');

    fireEvent.click(toggleBtn);
    expect(passwordInput).toHaveAttribute('type', 'text');
    expect(toggleBtn).toHaveAttribute('aria-label', 'Ocultar senha');
    expect(toggleBtn).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(toggleBtn);
    expect(passwordInput).toHaveAttribute('type', 'password');
    expect(toggleBtn).toHaveAttribute('aria-label', 'Mostrar senha');
    expect(toggleBtn).toHaveAttribute('aria-pressed', 'false');
  });

  it('exibe erro de campo obrigatório se tentar enviar vazio', async () => {
    render(
      <AuthProvider>
        <LoginScreen />
      </AuthProvider>
    );

    const submitBtn = screen.getByRole('button', { name: /Entrar/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      const errorMsgs = screen.getAllByText(/Preencha este campo\./i);
      expect(errorMsgs.length).toBeGreaterThanOrEqual(1);
    });
  });

  it('bloqueia submissão com e-mail que não pertence ao domínio @emserh.ma.gov.br', async () => {
    render(
      <AuthProvider>
        <LoginScreen />
      </AuthProvider>
    );

    const loginInput = screen.getByLabelText(/^Login$/i);
    const passwordInput = screen.getByLabelText(/^Senha$/i);
    const submitBtn = screen.getByRole('button', { name: /Entrar/i });

    fireEvent.change(loginInput, { target: { value: 'usuario@gmail.com' } });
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

    const loginInput = screen.getByLabelText(/^Login$/i);
    const passwordInput = screen.getByLabelText(/^Senha$/i);
    const submitBtn = screen.getByRole('button', { name: /Entrar/i });

    fireEvent.change(loginInput, { target: { value: 'colaborador@emserh.ma.gov.br' } });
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

    const loginInput = screen.getByLabelText(/^Login$/i);
    const passwordInput = screen.getByLabelText(/^Senha$/i);
    const submitBtn = screen.getByRole('button', { name: /Entrar/i });

    fireEvent.change(loginInput, { target: { value: 'colaborador@emserh.ma.gov.br' } });
    fireEvent.change(passwordInput, { target: { value: 'SenhaCorreta123' } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(localStorage.getItem('emserh_jwt_token')).toBe('fake-jwt-token');
    });
  });
});
