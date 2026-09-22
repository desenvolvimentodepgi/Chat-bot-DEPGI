import React from 'react';
import { useAuth } from '../context/AuthContext';
import { Sun, Moon, LogOut, MessageSquare, ClipboardCheck, Shield } from 'lucide-react';

interface NavbarProps {
  currentTab: 'chat' | 'curation';
  onSelectTab: (tab: 'chat' | 'curation') => void;
}

export const Navbar: React.FC<NavbarProps> = ({ currentTab, onSelectTab }) => {
  const { user, isAdmin, logout, theme, toggleTheme } = useAuth();

  return (
    <nav className="ds-navbar" aria-label="Navegação Principal">
      {/* Grupo Marca EMSERH */}
      <div className="brand-group" onClick={() => onSelectTab('chat')}>
        <div className="brand-logo-pill" title="EMSERH - Empresa Maranhense de Serviços Hospitalares">
          <svg width="18" height="18" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg">
            <path
              clipRule="evenodd"
              d="M11.8922 14.8083C11.0189 16.264 9.96273 16.92 9 16.92C8.03723 16.92 6.9811 16.264 6.10772 14.8083C5.24723 13.3742 4.68 11.3232 4.68 9C4.68 6.6768 5.24723 4.62584 6.10772 3.1917C6.9811 1.73605 8.03723 1.08 9 1.08C9.96273 1.08 11.0189 1.73605 11.8922 3.1917C12.7527 4.62584 13.32 6.6768 13.32 9C13.32 11.3232 12.7527 13.3742 11.8922 14.8083ZM18 9C18 4.02944 13.9705 0 9 0C4.02944 0 0 4.02944 0 9C0 13.9705 4.02944 18 9 18C13.9705 18 18 13.9705 18 9ZM1.08 9C1.08 12.2337 3.01793 15.0147 5.79576 16.245C4.46384 14.606 3.6 11.9712 3.6 9C3.6 6.02886 4.46384 3.39397 5.79576 1.75496C3.01793 2.98531 1.08 5.76634 1.08 9ZM16.92 9C16.92 12.2337 14.982 15.0147 12.2043 16.245C13.5362 14.606 14.4 11.9712 14.4 9C14.4 6.02886 13.5362 3.39397 12.2043 1.75496C14.982 2.98531 16.92 5.76634 16.92 9ZM9 9.99C9.54675 9.99 9.99 9.54675 9.99 9C9.99 8.45324 9.54675 8.01 9 8.01C8.45324 8.01 8.01 8.45324 8.01 9C8.01 9.54675 8.45324 9.99 9 9.99Z"
              fill="currentColor"
              fillRule="evenodd"
            />
          </svg>
        </div>
        <div className="brand-title">
          EMSERH <span style={{ fontWeight: 300, opacity: 0.5 }}>·</span> DEPGI
          <span className="brand-tag">MVP</span>
        </div>
      </div>

      {/* Links de Navegação */}
      <div className="nav-links">
        <button
          type="button"
          className={`nav-link-btn ${currentTab === 'chat' ? 'active' : ''}`}
          onClick={() => onSelectTab('chat')}
          id="nav-chat-btn"
        >
          <MessageSquare size={16} />
          <span>Chat</span>
        </button>

        {/* Curadoria visível estritamente para administradores */}
        {isAdmin && (
          <button
            type="button"
            className={`nav-link-btn ${currentTab === 'curation' ? 'active' : ''}`}
            onClick={() => onSelectTab('curation')}
            id="nav-curation-btn"
          >
            <ClipboardCheck size={16} />
            <span>Curadoria</span>
          </button>
        )}
      </div>

      {/* Ações do Usuário e Tema */}
      <div className="nav-actions">
        {user && (
          <div className="user-pill-tag">
            <Shield size={13} />
            <span>{user.nome || user.email.split('@')[0]}</span>
            <span className={`user-role-badge ${user.role}`}>{user.role}</span>
          </div>
        )}

        <button
          type="button"
          className="switcher-btn"
          onClick={toggleTheme}
          title="Alternar Modo Claro / Escuro"
          aria-label="Toggle Theme"
          id="themeToggleBtn"
        >
          {theme === 'light-mode' ? <Moon size={18} /> : <Sun size={18} color="#ffd166" />}
        </button>

        <button
          type="button"
          className="btn-ds btn-ds-secondary btn-ds-sm"
          onClick={logout}
          title="Sair do sistema"
          id="nav-logout-btn"
        >
          <LogOut size={15} />
          <span>Sair</span>
        </button>
      </div>
    </nav>
  );
};
