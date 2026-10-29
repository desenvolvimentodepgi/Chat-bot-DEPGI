import React, { useState, useEffect } from 'react';
import { useAuth } from '../context/AuthContext';
import './login.css';

export const LoginScreen: React.FC = () => {
  const { login, loading } = useAuth();
  const [loginValue, setLoginValue] = useState('');
  const [passwordValue, setPasswordValue] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loginHasError, setLoginHasError] = useState(false);
  const [passwordHasError, setPasswordHasError] = useState(false);
  const [formFeedback, setFormFeedback] = useState<string | null>(null);

  // Calibração responsiva idêntica ao design original (1672x941)
  useEffect(() => {
    document.body.classList.add('login-page-active');

    const updateViewportScale = () => {
      const vw = window.innerWidth || document.documentElement.clientWidth;
      const vh = window.innerHeight || document.documentElement.clientHeight;
      const scale = Math.min(vw / 1672, vh / 941);
      const offsetX = Math.max(0, (vw / scale - 1672) / 2);
      const root = document.documentElement;
      root.style.setProperty('--stage-scale', scale.toFixed(5));
      root.style.setProperty('--stage-offset-x', `${offsetX.toFixed(2)}px`);
    };

    updateViewportScale();
    window.addEventListener('resize', updateViewportScale, { passive: true });
    window.addEventListener('orientationchange', updateViewportScale, { passive: true });

    return () => {
      document.body.classList.remove('login-page-active');
      window.removeEventListener('resize', updateViewportScale);
      window.removeEventListener('orientationchange', updateViewportScale);
    };
  }, []);

  const togglePasswordVisibility = () => {
    setShowPassword((prev) => !prev);
  };

  const handleLoginChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setLoginValue(e.target.value);
    if (loginHasError) setLoginHasError(false);
    if (formFeedback) setFormFeedback(null);
  };

  const handlePasswordChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setPasswordValue(e.target.value);
    if (passwordHasError) setPasswordHasError(false);
    if (formFeedback) setFormFeedback(null);
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setFormFeedback(null);

    let valid = true;
    const cleanLogin = loginValue.trim();

    if (!cleanLogin) {
      setLoginHasError(true);
      valid = false;
    } else {
      setLoginHasError(false);
    }

    if (!passwordValue) {
      setPasswordHasError(true);
      valid = false;
    } else {
      setPasswordHasError(false);
    }

    if (!valid) {
      return;
    }

    let emailToAuth = cleanLogin.toLowerCase();
    if (!emailToAuth.includes('@')) {
      emailToAuth = `${emailToAuth}@emserh.ma.gov.br`;
    } else if (!emailToAuth.endsWith('@emserh.ma.gov.br')) {
      setFormFeedback('O login requer obrigatoriamente um e-mail institucional @emserh.ma.gov.br');
      return;
    }

    try {
      await login(emailToAuth, passwordValue);
    } catch (err: any) {
      setFormFeedback(
        (err && err.message) || 'Não foi possível entrar. Verifique seu login e sua senha.'
      );
    }
  };

  return (
    <div className="login-page">
      {/* Background Decorative SVG (viewBox 0 0 1672 941) */}
      <svg className="background-art" viewBox="0 0 1672 941" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id="pale-top" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#DDECF8" />
            <stop offset="100%" stopColor="#D8EAF7" />
          </linearGradient>
          <linearGradient id="wave-back" x1="0%" y1="0%" x2="95%" y2="100%">
            <stop offset="0%" stopColor="#0066A6" />
            <stop offset="100%" stopColor="#00528E" />
          </linearGradient>
          <linearGradient id="wave-front" x1="0%" y1="0%" x2="100%" y2="55%">
            <stop offset="0%" stopColor="#00467C" />
            <stop offset="100%" stopColor="#0061A0" />
          </linearGradient>
        </defs>

        {/* z: 1 — Pale Background Arcs */}
        <path
          id="top-right-pale-arc"
          d="M 1225 0 C 1305 170 1440 327 1672 429 L 1672 0 Z"
          fill="url(#pale-top)"
          opacity="0.75"
        />
        <path
          id="left-pale-arc"
          d="M 0 374 C 60 472 158 550 285 619 C 156 548 66 507 0 487 Z"
          fill="#DCECF8"
          opacity="0.7"
        />
        <path
          id="bottom-right-pale-arc"
          d="M 1672 604 C 1598 622 1533 666 1485 719 C 1420 790 1330 865 1220 941 L 1672 941 Z"
          fill="#D3E6F5"
          opacity="0.7"
        />

        {/* z: 2 — Lime Wave Ribbon */}
        <path
          id="lime-wave-ribbon"
          d="M 0 465 C 88 497 158 542 247 591 C 155 546 80 514 0 496 Z"
          fill="#A9DF5E"
          opacity="1"
        />

        {/* z: 3 — Blue Wave Back */}
        <path
          id="blue-wave-back"
          d="M 0 496 C 190 548 307 680 565 760 C 764 859 954 894 1205 941 L 0 941 Z"
          fill="url(#wave-back)"
          opacity="1"
        />

        {/* z: 4 — Blue Wave Front */}
        <path
          id="blue-wave-front"
          d="M 0 666 C 228 659 434 738 637 802 C 830 875 995 905 1205 941 L 0 941 Z"
          fill="url(#wave-front)"
          opacity="1"
        />
      </svg>

      <div className="login-stage">
        {/* Header Institucional */}
        <header className="institutional-header">
          <div className="brand-plate">
            <img
              src="assets/emserh-logo.png"
              alt="EMSERH — Empresa Maranhense de Serviços Hospitalares. Por uma saúde melhor."
              width="358"
              height="107"
            />
          </div>
          <p className="department-name">
            Diretoria Executiva de Planejamento,<br />Controle e Inovação
          </p>
        </header>

        {/* Conteúdo Principal */}
        <main className="login-layout">
          {/* Seção de Apresentação + Mascote */}
          <section className="presentation" aria-label="Apresentação institucional">
            <div className="presentation-copy">
              <h1 className="hero-title">
                Conhecimento ao<br />seu alcance.
              </h1>
              <p className="hero-description">
                Consulte documentos e encontre<br />respostas para o seu dia a dia.
              </p>
            </div>

            <div className="mascot-ground-shadow" aria-hidden="true" />
            <img
              className="mascot"
              src="assets/emserh-mascote-acenando.png"
              alt="Mascote institucional da EMSERH acenando e segurando uma prancheta."
              width="516"
              height="670"
            />
          </section>

          {/* Cartão de Autenticação */}
          <section className="login-card" aria-labelledby="welcome-title">
            <div className="login-card-heading">
              <svg className="conversation-icon" viewBox="0 0 104 96" aria-hidden="true">
                <path
                  d="M 62 28 C 82 24 100 39 100 60 C 100 69 97 75 93 80 L 96 91 L 82 85 C 69 90 48 82 43 67"
                  fill="#FFFFFF"
                  stroke="#006BBF"
                  strokeWidth="4.2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M 37 4 C 17 4 3 18 3 38 C 3 47 6 54 12 61 L 8 75 L 24 70 C 28 72 32 73 37 73 C 57 73 72 58 72 38 C 72 19 57 4 37 4 Z"
                  fill="#FFFFFF"
                  stroke="#006BBF"
                  strokeWidth="4.2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <circle cx="23" cy="38" r="4" fill="#006BBF" />
                <circle cx="37" cy="38" r="4" fill="#006BBF" />
                <circle cx="51" cy="38" r="4" fill="#006BBF" />
              </svg>
              <h2 id="welcome-title" className="welcome-title">Olá, seja bem-vindo(a)!</h2>
              <p className="welcome-description">Acesse seu assistente institucional.</p>
            </div>

            <form
              id="login-form"
              className="login-form"
              method="post"
              aria-label="Acesso ao assistente institucional"
              noValidate
              onSubmit={handleSubmit}
            >
              <div className="field-group">
                <label htmlFor="login" className="field-label">Login</label>
                <div className="input-wrapper">
                  <svg className="input-leading-icon input-leading-icon--user" viewBox="0 0 24 24" aria-hidden="true">
                    <circle
                      cx="12"
                      cy="7"
                      r="4"
                      fill="none"
                      stroke="#596F87"
                      strokeWidth="2.4"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                    <path
                      d="M 3 22 L 3 19 C 3 15 7 13 12 13 C 17 13 21 15 21 19 L 21 22 Z"
                      fill="none"
                      stroke="#596F87"
                      strokeWidth="2.4"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                  <input
                    id="login"
                    name="login"
                    type="text"
                    placeholder="Digite seu login"
                    autoComplete="username"
                    required
                    autoCapitalize="none"
                    spellCheck={false}
                    inputMode="text"
                    aria-describedby="login-error"
                    aria-invalid={loginHasError || undefined}
                    value={loginValue}
                    onChange={handleLoginChange}
                    disabled={loading}
                  />
                </div>
                <p id="login-error" className="field-error" hidden={!loginHasError}>
                  Preencha este campo.
                </p>
              </div>

              <div className="field-group field-group--password">
                <label htmlFor="password" className="field-label">Senha</label>
                <div className="input-wrapper input-wrapper--password">
                  <svg className="input-leading-icon input-leading-icon--lock" viewBox="0 0 24 28" aria-hidden="true">
                    <path
                      d="M 6 12 V 7 A 6 6 0 0 1 18 7 V 12"
                      fill="none"
                      stroke="#596F87"
                      strokeWidth="2.4"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                    <rect
                      x="3"
                      y="12"
                      width="18"
                      height="15"
                      rx="1.5"
                      fill="none"
                      stroke="#596F87"
                      strokeWidth="2.4"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                    <circle cx="12" cy="18" r="1.3" fill="none" stroke="#596F87" strokeWidth="2.2" />
                    <path
                      d="M 12 19 V 22"
                      fill="none"
                      stroke="#596F87"
                      strokeWidth="2.4"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                  <input
                    id="password"
                    name="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    required
                    aria-describedby="password-error"
                    aria-invalid={passwordHasError || undefined}
                    value={passwordValue}
                    onChange={handlePasswordChange}
                    disabled={loading}
                  />
                  <button
                    type="button"
                    id="toggle-password"
                    className="password-visibility-btn"
                    aria-label={showPassword ? 'Ocultar senha' : 'Mostrar senha'}
                    aria-pressed={showPassword}
                    onClick={togglePasswordVisibility}
                    disabled={loading}
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path
                        d="M 2 12 C 5 7 8 5 12 5 C 16 5 19 7 22 12 C 19 17 16 19 12 19 C 8 19 5 17 2 12 Z"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2.8"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                      <circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" strokeWidth="2.8" />
                    </svg>
                  </button>
                </div>
                <p id="password-error" className="field-error" hidden={!passwordHasError}>
                  Preencha este campo.
                </p>
              </div>

              <div className="forgot-password-row">
                <a href="/recuperar-senha" className="forgot-password-link" id="forgot-password-trigger">
                  Esqueceu a senha?
                </a>
              </div>

              <div
                id="form-feedback"
                className="form-feedback"
                role="status"
                aria-live="polite"
                hidden={!formFeedback}
              >
                {formFeedback}
              </div>

              <button
                type="submit"
                id="submit-button"
                className="submit-button"
                disabled={loading}
                aria-busy={loading}
              >
                <span className="submit-text">{loading ? 'Entrando...' : 'Entrar'}</span>
                <svg className="submit-arrow" viewBox="0 0 28 24" aria-hidden="true">
                  <path
                    d="M 2 12 H 25 M 16 3 L 25 12 L 16 21"
                    fill="none"
                    stroke="#FFFFFF"
                    strokeWidth="2.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </button>
            </form>

            <p className="access-note">Acesso restrito a usuários autorizados.</p>
          </section>
        </main>

        {/* Rodapé Institucional */}
        <footer className="institutional-footer">EMSERH • Chatbot institucional</footer>
      </div>
    </div>
  );
};
