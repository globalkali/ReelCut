import React, { useState } from 'react';
import { AlertCircle, Check, CheckCircle2, ExternalLink, Eye, EyeOff, Loader2 } from 'lucide-react';
import { api } from '../api';

interface Props {
  /** Provider id sent to /api/settings/test, e.g. "deepgram". */
  provider: string;
  title: string;
  icon: React.ReactNode;
  /** Small grey text after the title, e.g. "(Optional)". */
  note?: string;
  /** Saved key exists. */
  active: boolean;
  masked: string;
  /** Badge text when no key is saved. */
  emptyBadge?: string;
  optional?: boolean;
  /** Draw the accent border (the chosen transcription provider). */
  highlighted?: boolean;
  placeholder: string;
  keyUrl: string;
  keyUrlLabel: string;
  value: string;
  onChange: (value: string) => void;
}

const badge: React.CSSProperties = { fontSize: 11, padding: '2px 8px', borderRadius: 12 };

/** One API key: status badge, masked input with show/hide, link to get a key, and a connection test. */
export const ApiKeyCard: React.FC<Props> = ({
  provider,
  title,
  icon,
  note,
  active,
  masked,
  emptyBadge = 'Not configured',
  optional = false,
  highlighted = false,
  placeholder,
  keyUrl,
  keyUrlLabel,
  value,
  onChange,
}) => {
  const [show, setShow] = useState(false);
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; msg: string } | null>(null);

  const test = async () => {
    const key = value.trim();
    if (!key) {
      setResult({ ok: false, msg: 'Please enter an API key to test.' });
      return;
    }
    setTesting(true);
    setResult(null);
    try {
      const res = await api.testKey(provider, key);
      setResult({ ok: res.ok, msg: res.message });
    } catch (err) {
      setResult({ ok: false, msg: err instanceof Error ? err.message : String(err) });
    } finally {
      setTesting(false);
    }
  };

  return (
    <div
      style={{
        background: 'var(--bg-elevated)',
        border: highlighted ? '1px solid rgba(255, 229, 0, 0.3)' : '1px solid var(--border)',
        borderRadius: 10,
        padding: 16,
        display: 'flex',
        flexDirection: 'column',
        gap: 12,
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {icon}
          <div>
            <span style={{ fontWeight: 600, fontSize: 14 }}>{title}</span>
            {note && <span style={{ fontSize: 11, color: 'var(--text-muted)', marginLeft: 6 }}>{note}</span>}
          </div>
        </div>
        {active ? (
          <span style={{ ...badge, background: 'rgba(0, 230, 153, 0.15)', color: '#00e699', fontWeight: 600 }}>
            Active ({masked})
          </span>
        ) : optional ? (
          <span style={{ ...badge, background: 'rgba(255, 255, 255, 0.05)', color: 'var(--text-muted)' }}>
            {emptyBadge}
          </span>
        ) : (
          <span style={{ ...badge, background: 'rgba(255, 180, 0, 0.15)', color: '#ffb400' }}>{emptyBadge}</span>
        )}
      </div>

      <div style={{ position: 'relative' }}>
        <input
          type={show ? 'text' : 'password'}
          className="input"
          placeholder={active ? 'Enter new key to replace existing' : placeholder}
          value={value}
          onChange={(e) => {
            onChange(e.target.value);
            setResult(null);
          }}
          style={{ paddingRight: 75, fontFamily: show ? 'var(--font-mono)' : 'inherit' }}
        />
        <div style={{ position: 'absolute', right: 8, top: '50%', transform: 'translateY(-50%)', display: 'flex', gap: 4 }}>
          <button
            type="button"
            className="btn btn-icon btn-sm"
            onClick={() => setShow((v) => !v)}
            title={show ? 'Hide key' : 'Show key'}
          >
            {show ? <EyeOff size={14} /> : <Eye size={14} />}
          </button>
        </div>
      </div>

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <a
          href={keyUrl}
          target="_blank"
          rel="noopener noreferrer"
          style={{
            fontSize: 12,
            color: 'var(--accent)',
            display: 'inline-flex',
            alignItems: 'center',
            gap: 4,
            textDecoration: 'none',
          }}
        >
          {keyUrlLabel} <ExternalLink size={12} />
        </a>
        <button type="button" className="btn btn-sm" disabled={!value.trim() || testing} onClick={test}>
          {testing ? <Loader2 size={13} className="spin" /> : <CheckCircle2 size={13} />}
          Test Connection
        </button>
      </div>

      {result && (
        <div
          style={{
            fontSize: 12,
            padding: '6px 10px',
            borderRadius: 6,
            background: result.ok ? 'rgba(0, 230, 153, 0.12)' : 'rgba(255, 75, 75, 0.12)',
            color: result.ok ? '#00e699' : '#ff6b6b',
            display: 'flex',
            alignItems: 'center',
            gap: 6,
          }}
        >
          {result.ok ? <Check size={13} /> : <AlertCircle size={13} />}
          {result.msg}
        </div>
      )}
    </div>
  );
};
