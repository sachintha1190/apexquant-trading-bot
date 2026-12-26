import { useState } from 'react';
import { apiRequest, setToken } from '../api';

export function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState('login'); // login | register
  const [identifier, setIdentifier] = useState('');
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [capital, setCapital] = useState(100000);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      let res;
      if (mode === 'login') {
        res = await apiRequest('/api/auth/login', {
          method: 'POST',
          body: JSON.stringify({ identifier, password }),
        });
      } else {
        res = await apiRequest('/api/auth/register', {
          method: 'POST',
          body: JSON.stringify({
            email,
            username,
            full_name: fullName,
            password,
            initial_capital: Number(capital) || 100000,
          }),
        });
      }
      setToken(res.access_token);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleDemoLogin = async () => {
    setError('');
    setLoading(true);
    try {
      const res = await apiRequest('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ identifier: 'demo@apexquant.io', password: 'demo12345' }),
      });
      setToken(res.access_token);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-brand">
          <div className="brand-mark">AQ</div>
          <div>
            <h1>ApexQuant</h1>
            <div className="brand-sub">Real-Time Multi-Asset Trading Bot</div>
          </div>
        </div>

        <div className="auth-tabs" role="tablist">
          <button
            type="button"
            className={`auth-tab ${mode === 'login' ? 'active' : ''}`}
            onClick={() => { setMode('login'); setError(''); }}
          >
            Sign In
          </button>
          <button
            type="button"
            className={`auth-tab ${mode === 'register' ? 'active' : ''}`}
            onClick={() => { setMode('register'); setError(''); }}
          >
            Create Account
          </button>
        </div>

        <form className="auth-form" onSubmit={handleSubmit}>
          {error && <div className="auth-error">{error}</div>}

          {mode === 'login' ? (
            <div className="field">
              <label htmlFor="auth-ident">Email or Username</label>
              <input
                id="auth-ident"
                className="input"
                type="text"
                placeholder="demo@apexquant.io"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                required
              />
            </div>
          ) : (
            <>
              <div className="field">
                <label htmlFor="auth-email">Email</label>
                <input
                  id="auth-email"
                  className="input"
                  type="email"
                  placeholder="trader@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </div>
              <div className="inline-row" style={{ flexWrap: 'nowrap' }}>
                <div className="field" style={{ flex: 1 }}>
                  <label htmlFor="auth-username">Username</label>
                  <input
                    id="auth-username"
                    className="input"
                    type="text"
                    placeholder="trader1"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    required
                  />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label htmlFor="auth-fullname">Full Name</label>
                  <input
                    id="auth-fullname"
                    className="input"
                    type="text"
                    placeholder="Alex Smith"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                  />
                </div>
              </div>
              <div className="field">
                <label htmlFor="auth-cap">Starting Paper Capital ($)</label>
                <input
                  id="auth-cap"
                  className="input mono"
                  type="number"
                  min="1000"
                  step="1000"
                  value={capital}
                  onChange={(e) => setCapital(e.target.value)}
                />
              </div>
            </>
          )}

          <div className="field">
            <label htmlFor="auth-password">Password</label>
            <input
              id="auth-password"
              className="input"
              type="password"
              placeholder={mode === 'login' ? 'Enter password' : 'Min 6 characters'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={mode === 'register' ? 6 : 1}
            />
          </div>

          <button type="submit" className="btn btn-primary btn-full" disabled={loading}>
            {loading ? 'Please wait…' : (mode === 'login' ? 'Sign In' : 'Create Trader Account')}
          </button>
        </form>

        <div className="auth-divider">or try instantly</div>
        <button type="button" className="btn btn-secondary btn-full" onClick={handleDemoLogin} disabled={loading}>
          Continue as Demo Trader
        </button>
        <div className="auth-demo-hint mono">
          demo@apexquant.io / demo12345
        </div>
      </div>
    </div>
  );
}
