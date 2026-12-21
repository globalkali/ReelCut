import React, { useEffect, useRef, useState } from 'react';
import { AlertCircle, AudioLines, Check, ExternalLink, Eye, EyeOff, Loader2 } from 'lucide-react';
import { api } from '../api';
import type { AppSettings, TranscriptionProvider } from '../types';

/** Transcription providers, in the order shown. Add one here (and in the backend's PROVIDERS). */
export const TRANSCRIPTION_PROVIDERS: {
  id: TranscriptionProvider;
  name: string;
  tagline: string;
  keyUrl: string;
}[] = [
  { id: 'deepgram', name: 'Deepgram', tagline: 'Nova-2 • fast, exact word sync', keyUrl: 'https://console.deepgram.com' },
  { id: 'elevenlabs', name: 'ElevenLabs', tagline: 'Scribe • very accurate, speaker labels', keyUrl: 'https://elevenlabs.io/app/settings/api-keys' },
  { id: 'groq', name: 'Groq', tagline: 'Whisper Large v3 Turbo • free tier', keyUrl: 'https://console.groq.com/keys' },
];

export const providerName = (id: TranscriptionProvider | null | undefined) =>
  TRANSCRIPTION_PROVIDERS.find((p) => p.id === id)?.name ?? 'Unknown';

export interface Detection {
  key: string;
  provider: TranscriptionProvider | null;
  ok: boolean;
  message: string;
}

interface Props {
  settings: AppSettings | null;
  /** Provider used for transcription (one of the saved keys). */
  provider: TranscriptionProvider;
  onProviderChange: (p: TranscriptionProvider) => void;
  value: string;
  onChange: (value: string) => void;
  detection: Detection | null;
  onDetection: (d: Detection | null) => void;
}

/** One box for any transcription key: works out whether it is Deepgram, ElevenLabs or Groq. */
export const TranscriptionKeyCard: React.FC<Props> = ({
  settings,
  provider,
  onProviderChange,
  value,
  onChange,
  detection,
  onDetection,
}) => {
  const [show, setShow] = useState(false);
  const [checking, setChecking] = useState(false);
  const latest = useRef('');

  const detect = async (raw: string) => {
    const key = raw.trim();
    if (key.length < 12 || key === detection?.key) return;
    latest.current = key;
    setChecking(true);
    onDetection(null);
    try {
      const res = await api.detectKey(key);
      if (latest.current === key) onDetection({ key, ...res });
    } catch (err) {
      if (latest.current === key)
        onDetection({ key, provider: null, ok: false, message: err instanceof Error ? err.message : String(err) });
    } finally {
      if (latest.current === key) setChecking(false);
    }
  };

  // Check a pasted or typed key shortly after the user stops typing.
  useEffect(() => {
    const t = window.setTimeout(() => void detect(value), 700);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  const saved = TRANSCRIPTION_PROVIDERS.filter((p) => settings?.[`has_${p.id}`]);

  return (
    <div
      style={{
        background: 'var(--bg-elevated)',
        border: '1px solid rgba(255, 229, 0, 0.3)',
        borderRadius: 10,
        padding: 16,
        display: 'flex',
        flexDirection: 'column',
        gap: 12,
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <AudioLines size={16} style={{ color: 'var(--accent)' }} />
          <span style={{ fontWeight: 600, fontSize: 14 }}>Transcription API Key</span>
        </div>
        <span
          style={{
            fontSize: 11,
            padding: '2px 8px',
            borderRadius: 12,
            ...(saved.length
              ? { background: 'rgba(0, 230, 153, 0.15)', color: '#00e699', fontWeight: 600 }
              : { background: 'rgba(255, 180, 0, 0.15)', color: '#ffb400' }),
          }}
        >
          {saved.length ? `${saved.length} saved` : 'Not configured'}
        </span>
      </div>

      <div style={{ position: 'relative' }}>
        <input
          type={show ? 'text' : 'password'}
          className="input"
          placeholder="Paste a Deepgram, ElevenLabs or Groq key"
          value={value}
          onChange={(e) => {
            onChange(e.target.value);
            if (e.target.value.trim() !== detection?.key) onDetection(null);
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') void detect(value);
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

      {checking && (
        <div style={{ fontSize: 12, color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: 6 }}>
          <Loader2 size={13} className="spin" /> Checking which service this key is for...
        </div>
      )}
      {detection && !checking && (
        <div
          style={{
            fontSize: 12,
            padding: '6px 10px',
            borderRadius: 6,
            background: detection.ok ? 'rgba(0, 230, 153, 0.12)' : 'rgba(255, 75, 75, 0.12)',
            color: detection.ok ? '#00e699' : '#ff6b6b',
            display: 'flex',
            alignItems: 'center',
            gap: 6,
          }}
        >
          {detection.ok ? <Check size={13} /> : <AlertCircle size={13} />}
          {detection.message}
          {detection.ok && ' Click Save to store it.'}
        </div>
      )}

      {saved.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>Saved keys: pick the one to use</span>
          {saved.map((p) => (
            <label
              key={p.id}
              className="checkbox-row"
              style={{
                padding: '6px 10px',
                borderRadius: 6,
                border: provider === p.id ? '1px solid var(--accent)' : '1px solid var(--border)',
                cursor: 'pointer',
              }}
            >
              <input
                type="radio"
                name="transcription-provider"
                checked={provider === p.id}
                onChange={() => onProviderChange(p.id)}
              />
              <span style={{ flex: 1 }}>
                <strong style={{ fontSize: 13 }}>{p.name}</strong>
                <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}> • {p.tagline}</span>
              </span>
              <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                {settings?.[`${p.id}_masked`]}
              </span>
            </label>
          ))}
        </div>
      )}

      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', fontSize: 12 }}>
        <span style={{ color: 'var(--text-muted)' }}>Get a key:</span>
        {TRANSCRIPTION_PROVIDERS.map((p) => (
          <a
            key={p.id}
            href={p.keyUrl}
            target="_blank"
            rel="noopener noreferrer"
            style={{ color: 'var(--accent)', display: 'inline-flex', alignItems: 'center', gap: 4, textDecoration: 'none' }}
          >
            {p.name} <ExternalLink size={12} />
          </a>
        ))}
      </div>
    </div>
  );
};
