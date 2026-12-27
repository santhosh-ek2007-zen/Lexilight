import { useId, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { TokenResponse } from '../types/api';

interface AuthViewProps {
  onAuthenticated: (auth: TokenResponse) => void;
}

export function AuthView({ onAuthenticated }: AuthViewProps) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const headingId = useId();
  const emailId = useId();
  const nameId = useId();
  const passwordId = useId();
  const passwordHelpId = useId();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const result =
        mode === 'login'
          ? await api.login(email.trim(), password)
          : await api.register(email.trim(), fullName.trim(), password);
      onAuthenticated(result);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Authentication failed.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-shell">
      <section className="auth-card" aria-labelledby={headingId}>
        <div className="brand-badge">LexiLight</div>
        <h1 id={headingId} className="auth-title">
          {mode === 'login' ? 'Sign in to your library' : 'Create your LexiLight account'}
        </h1>
        <p className="auth-subtitle">
          Transform non-fiction PDFs into grounded, interconnected story episodes.
        </p>

        <div className="mode-switch" role="group" aria-label="Authentication mode">
          <button
            type="button"
            className={mode === 'login' ? 'btn-tab active' : 'btn-tab'}
            aria-pressed={mode === 'login'}
            onClick={() => {
              setMode('login');
              setError(null);
            }}
          >
            Sign in
          </button>
          <button
            type="button"
            className={mode === 'register' ? 'btn-tab active' : 'btn-tab'}
            aria-pressed={mode === 'register'}
            onClick={() => {
              setMode('register');
              setError(null);
            }}
          >
            Register
          </button>
        </div>

        {error && (
          <div className="alert alert-error" role="alert">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="stack-form">
          {mode === 'register' && (
            <div className="field">
              <label htmlFor={nameId}>Full name</label>
              <input
                id={nameId}
                name="full_name"
                type="text"
                autoComplete="name"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
              />
            </div>
          )}

          <div className="field">
            <label htmlFor={emailId}>Email address</label>
            <input
              id={emailId}
              name="email"
              type="email"
              autoComplete="email"
              autoCapitalize="none"
              spellCheck={false}
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          <div className="field">
            <div className="field-header">
              <label htmlFor={passwordId}>Password</label>
              <button
                type="button"
                className="btn-link"
                aria-pressed={showPassword}
                onClick={() => setShowPassword((prev) => !prev)}
              >
                {showPassword ? 'Hide password' : 'Show password'}
              </button>
            </div>
            <input
              id={passwordId}
              name="password"
              type={showPassword ? 'text' : 'password'}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              minLength={mode === 'register' ? 8 : 1}
              aria-describedby={mode === 'register' ? passwordHelpId : undefined}
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {mode === 'register' && (
              <span id={passwordHelpId} className="field-hint">
                At least 8 characters.
              </span>
            )}
          </div>

          <button type="submit" className="btn-primary" disabled={submitting}>
            {submitting
              ? 'Please wait…'
              : mode === 'login'
                ? 'Sign in'
                : 'Create account'}
          </button>
        </form>
      </section>
    </main>
  );
}
