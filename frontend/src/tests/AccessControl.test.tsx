import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';
import App from '../App';

describe('Controle de Acesso e RBAC', () => {
  it('usuário comum NÃO visualiza o botão de curadoria na navbar', () => {
    localStorage.setItem('emserh_jwt_token', 'valid-user-token');
    localStorage.setItem(
      'emserh_user_profile',
      JSON.stringify({
        id: 'user-123',
        email: 'smoke.user@emserh.ma.gov.br',
        role: 'user',
        status: 'active',
        nome: 'Colaborador Comum',
      })
    );

    render(<App />);

    expect(screen.getByRole('button', { name: /Chat/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Curadoria/i })).not.toBeInTheDocument();
  });

  it('administrador visualiza o botão de curadoria e pode alternar entre abas', () => {
    localStorage.setItem('emserh_jwt_token', 'valid-admin-token');
    localStorage.setItem(
      'emserh_user_profile',
      JSON.stringify({
        id: 'admin-123',
        email: 'alicio.souza@emserh.ma.gov.br',
        role: 'admin',
        status: 'active',
        nome: 'Alicio Souza',
      })
    );

    render(<App />);

    const curationBtn = screen.getByRole('button', { name: /Curadoria/i });
    expect(curationBtn).toBeInTheDocument();

    fireEvent.click(curationBtn);
    expect(screen.getByText(/Esteira de Curadoria Mínima/i)).toBeInTheDocument();
  });

  it('o botão sair limpa o estado de autenticação e redireciona para a tela de login', () => {
    localStorage.setItem('emserh_jwt_token', 'valid-token');
    localStorage.setItem(
      'emserh_user_profile',
      JSON.stringify({
        id: 'user-123',
        email: 'colaborador@emserh.ma.gov.br',
        role: 'user',
        status: 'active',
      })
    );

    render(<App />);

    const logoutBtn = screen.getByRole('button', { name: /Sair/i });
    fireEvent.click(logoutBtn);

    expect(screen.getByRole('button', { name: /Entrar/i })).toBeInTheDocument();
    expect(localStorage.getItem('emserh_jwt_token')).toBeNull();
  });
});
