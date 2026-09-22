import React, { useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { ShieldAlert, Loader2, LogIn, Sparkles } from 'lucide-react';

export const LoginScreen: React.FC = () => {
  const { login, loading } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);

    const cleanEmail = email.trim().toLowerCase();
    if (!cleanEmail.endsWith('@emserh.ma.gov.br')) {
      setErrorMsg('O login requer obrigatoriamente um e-mail institucional @emserh.ma.gov.br');
      return;
    }

    if (!password) {
      setErrorMsg('Por favor, informe sua senha de acesso.');
      return;
    }

    try {
      await login(cleanEmail, password);
    } catch (err: any) {
      setErrorMsg(err.message || 'Falha de autenticação. Verifique seu e-mail e senha.');
    }
  };

  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        minHeight: '80vh',
        padding: '20px',
      }}
    >
      <div className="card-ds" style={{ width: '100%', maxWidth: '460px', padding: '36px 32px' }}>
        <div style={{ textAlign: 'center', marginBottom: '28px' }}>
          <div
            className="brand-logo-pill"
            style={{ width: '52px', height: '52px', margin: '0 auto 16px auto', borderRadius: '50%' }}
          >
            <Sparkles size={24} color="#a3cf65" />
          </div>
          <h2 style={{ fontSize: '22px', fontWeight: 800, letterSpacing: '-0.02em', marginBottom: '6px' }}>
            Assistente DEPGI
          </h2>
          <p style={{ color: 'var(--text--secondary)', fontSize: '13.5px' }}>
            Assistente Institucional Inteligente · RAG DEPGI
          </p>
        </div>

        {errorMsg && (
          <div className="alert-box alert-error" style={{ marginBottom: '20px' }} role="alert">
            <ShieldAlert size={18} style={{ flexShrink: 0 }} />
            <span>{errorMsg}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
          <div className="form-group">
            <label className="form-label" htmlFor="login-email">
              E-mail Institucional
            </label>
            <input
              id="login-email"
              type="email"
              className="form-input"
              placeholder="ex: colaborador@emserh.ma.gov.br"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={loading}
              required
              autoFocus
            />
          </div>

          <div className="form-group">
            <label className="form-label" htmlFor="login-password">
              Senha de Acesso
            </label>
            <input
              id="login-password"
              type="password"
              className="form-input"
              placeholder="••••••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={loading}
              required
            />
          </div>

          <button
            type="submit"
            className="btn-ds btn-ds-emserh"
            disabled={loading}
            style={{ marginTop: '8px', width: '100%' }}
            id="login-submit-btn"
          >
            {loading ? (
              <>
                <Loader2 size={18} className="spin" style={{ animation: 'spinSlow 1s linear infinite' }} />
                <span>Autenticando...</span>
              </>
            ) : (
              <>
                <LogIn size={18} />
                <span>Entrar no Sistema</span>
              </>
            )}
          </button>
        </form>

        <div
          style={{
            marginTop: '24px',
            textAlign: 'center',
            fontSize: '11.5px',
            color: 'var(--text--tertiary)',
            fontFamily: 'var(--font-mono)',
          }}
        >
          Ambiente Homologado · Diretoria Executiva de Planejamento, Governança e Inovação
        </div>
      </div>
    </div>
  );
};
