import { useEffect, useState } from 'react';
import { apiRequest } from '../api';

export function SettingsPanel({ user, settings, onUserUpdated, onSettingsSaved, onNotify }) {
  const [profile, setProfile] = useState({ full_name: user?.full_name || '', email: user?.email || '' });
  const [passwords, setPasswords] = useState({ current_password: '', new_password: '' });
  const [botCfg, setBotCfg] = useState(settings || {});

  useEffect(() => {
    setProfile({ full_name: user?.full_name || '', email: user?.email || '' });
  }, [user]);

  useEffect(() => {
    if (settings) setBotCfg(settings);
  }, [settings]);

  const saveProfile = async (e) => {
    e.preventDefault();
    try {
      const res = await apiRequest('/api/auth/profile', { method: 'PATCH', body: JSON.stringify(profile) });
      onUserUpdated(res.user);
      onNotify('Profile updated', 'ok');
    } catch (err) {
      onNotify(err.message, 'err');
    }
  };

  const changePassword = async (e) => {
    e.preventDefault();
    try {
      await apiRequest('/api/auth/password', { method: 'POST', body: JSON.stringify(passwords) });
      setPasswords({ current_password: '', new_password: '' });
      onNotify('Password updated successfully', 'ok');
    } catch (err) {
      onNotify(err.message, 'err');
    }
  };

  const saveBotSettings = async (e) => {
    e.preventDefault();
    try {
      const res = await apiRequest('/api/settings', { method: 'PATCH', body: JSON.stringify({ settings: botCfg }) });
      onSettingsSaved(res.settings);
      onNotify('Trading bot settings saved', 'ok');
    } catch (err) {
      onNotify(err.message, 'err');
    }
  };

  const numField = (label, key, step = '0.05') => (
    <div className="field">
      <label>{label}</label>
      <input
        className="input mono"
        type="number"
        step={step}
        value={botCfg[key] ?? ''}
        onChange={(e) => setBotCfg({ ...botCfg, [key]: Number(e.target.value) })}
      />
    </div>
  );

  return (
    <div className="two-col">
      <div>
        <div className="panel">
          <div className="panel-header"><h2>Bot Weights, Thresholds &amp; Risk Limits</h2></div>
          <form className="panel-body" onSubmit={saveBotSettings}>
            <div className="settings-grid" style={{ marginBottom: 14 }}>
              {numField('Technical Weight', 'technical_weight', '0.05')}
              {numField('Fundamental Weight', 'fundamental_weight', '0.05')}
              {numField('Macro Weight', 'macro_weight', '0.05')}
              {numField('Min Confidence (%)', 'min_confidence_to_trade', '1')}
              {numField('Buy Threshold', 'buy_threshold', '1')}
              {numField('Sell Threshold', 'sell_threshold', '1')}
              {numField('Max Risk / Trade (%)', 'max_risk_per_trade_pct', '0.1')}
              {numField('Max Position (%)', 'max_position_pct', '1')}
              {numField('Max Open Positions', 'max_open_positions', '1')}
              {numField('Daily Loss Limit (%)', 'daily_loss_limit_pct', '0.5')}
              {numField('Max Drawdown Limit (%)', 'max_drawdown_limit_pct', '1')}
              {numField('ATR Stop Multiplier', 'atr_stop_multiplier', '0.1')}
            </div>
            <div className="inline-row" style={{ justifyContent: 'space-between' }}>
              <label className="toggle-wrap">
                <input
                  type="checkbox"
                  checked={Boolean(botCfg.trailing_stop_enabled)}
                  onChange={(e) => setBotCfg({ ...botCfg, trailing_stop_enabled: e.target.checked })}
                />
                <span className="toggle-track"><span className="toggle-thumb" /></span>
                <span>ATR Trailing Stop Enabled</span>
              </label>
              <button type="submit" className="btn btn-primary btn-sm">Save Bot Settings</button>
            </div>
          </form>
        </div>
      </div>

      <div>
        <div className="panel">
          <div className="panel-header">
            <h2>User Profile</h2>
            <span className="tag">{user?.role}</span>
          </div>
          <form className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }} onSubmit={saveProfile}>
            <div className="field">
              <label>Username</label>
              <input className="input mono" value={user?.username || ''} disabled />
            </div>
            <div className="field">
              <label>Full Name</label>
              <input className="input" value={profile.full_name} onChange={(e) => setProfile({ ...profile, full_name: e.target.value })} />
            </div>
            <div className="field">
              <label>Email Address</label>
              <input className="input" type="email" value={profile.email} onChange={(e) => setProfile({ ...profile, email: e.target.value })} />
            </div>
            <button type="submit" className="btn btn-secondary btn-sm">Update Profile</button>
          </form>
        </div>

        <div className="panel">
          <div className="panel-header"><h2>Security / Change Password</h2></div>
          <form className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }} onSubmit={changePassword}>
            <div className="field">
              <label>Current Password</label>
              <input
                className="input"
                type="password"
                value={passwords.current_password}
                onChange={(e) => setPasswords({ ...passwords, current_password: e.target.value })}
                required
              />
            </div>
            <div className="field">
              <label>New Password</label>
              <input
                className="input"
                type="password"
                minLength={6}
                value={passwords.new_password}
                onChange={(e) => setPasswords({ ...passwords, new_password: e.target.value })}
                required
              />
            </div>
            <button type="submit" className="btn btn-secondary btn-sm">Change Password</button>
          </form>
        </div>
      </div>
    </div>
  );
}
