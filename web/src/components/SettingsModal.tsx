import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ExternalLink,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Sparkles,
  Volume2,
  X,
} from 'lucide-react';
import { api } from '../api';
import type { AppSettings } from '../types';

interface SettingsModalProps {
  onClose: () => void;
  onSaved?: (settings: AppSettings) => void;
}

export function SettingsModal({ onClose, onSaved }: SettingsModalProps) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState(false);

  // Form states
  const [provider, setProvider] = useState<'deepgram' | 'groq'>('deepgram');
  const [deepgramKey, setDeepgramKey] = useState('');
  const [groqKey, setGroqKey] = useState('');
  const [geminiKey, setGeminiKey] = useState('');

  // Visibility toggles
  const [showDg, setShowDg] = useState(false);
  const [showGroq, setShowGroq] = useState(false);
  const [showGemini, setShowGemini] = useState(false);

  // Connection testing states
  const [testingDg, setTestingDg] = useState(false);
  const [dgTestResult, setDgTestResult] = useState<{ ok: boolean; msg: string } | null>(null);

  const [testingGroq, setTestingGroq] = useState(false);
  const [groqTestResult, setGroqTestResult] = useState<{ ok: boolean; msg: string } | null>(null);

  const [testingGemini, setTestingGemini] = useState(false);
  const [geminiTestResult, setGeminiTestResult] = useState<{ ok: boolean; msg: string } | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const s = await api.getSettings();
        setSettings(s);
        setProvider(s.transcription_provider || 'deepgram');
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const handleTestKey = async (targetProvider: 'deepgram' | 'groq' | 'gemini') => {
    let key = '';
    if (targetProvider === 'deepgram') {
      key = deepgramKey.trim();
      setTestingDg(true);
      setDgTestResult(null);
    } else if (targetProvider === 'groq') {
      key = groqKey.trim();
      setTestingGroq(true);
      setGroqTestResult(null);
    } else {
      key = geminiKey.trim();
      setTestingGemini(true);
      setGeminiTestResult(null);
    }

    if (!key) {
      const msg = 'Please enter an API key to test.';
      if (targetProvider === 'deepgram') {
        setTestingDg(false);
        setDgTestResult({ ok: false, msg });
      } else if (targetProvider === 'groq') {
        setTestingGroq(false);
        setGroqTestResult({ ok: false, msg });
      } else {
        setTestingGemini(false);
        setGeminiTestResult({ ok: false, msg });
      }
      return;
    }

    try {
      const res = await api.testKey(targetProvider, key);
      const resPayload = { ok: res.ok, msg: res.message };
      if (targetProvider === 'deepgram') setDgTestResult(resPayload);
      else if (targetProvider === 'groq') setGroqTestResult(resPayload);
      else setGeminiTestResult(resPayload);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (targetProvider === 'deepgram') setDgTestResult({ ok: false, msg });
      else if (targetProvider === 'groq') setGroqTestResult({ ok: false, msg });
      else setGeminiTestResult({ ok: false, msg });
    } finally {
      if (targetProvider === 'deepgram') setTestingDg(false);
      else if (targetProvider === 'groq') setTestingGroq(false);
      else setTestingGemini(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      const payload: Record<string, string> = {
        transcription_provider: provider,
      };
      if (deepgramKey.trim()) payload.deepgram_api_key = deepgramKey.trim();
      if (groqKey.trim()) payload.groq_api_key = groqKey.trim();
      if (geminiKey.trim()) payload.gemini_api_key = geminiKey.trim();

      const updated = await api.saveSettings(payload);
      setSettings(updated);
      setSaveSuccess(true);
      if (onSaved) onSaved(updated);
      setTimeout(() => {
        onClose();
      }, 700);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card"
        style={{ maxWidth: 580 }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <div
              style={{
                width: 32,
                height: 32,
                borderRadius: 8,
                background: 'rgba(255, 229, 0, 0.12)',
                color: 'var(--accent)',
                display: 'grid',
                placeItems: 'center',
              }}
            >
              <KeyRound size={17} />
            </div>
            <div>
              <h2 style={{ fontSize: 16, margin: 0 }}>API Keys & Cloud Settings</h2>
              <p style={{ fontSize: 12, color: 'var(--text-muted)', margin: '2px 0 0' }}>
                Zero local WhisperX / PyTorch overhead — ultra fast cloud speech APIs
              </p>
            </div>
          </div>
          <button className="btn btn-icon" onClick={onClose} title="Close">
            <X size={16} />
          </button>
        </div>

        <div className="modal-body" style={{ maxHeight: '72vh', overflowY: 'auto' }}>
          {loading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}>
              <Loader2 size={24} className="spin" style={{ color: 'var(--accent)' }} />
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
              {error && (
                <div
                  style={{
                    padding: '10px 14px',
                    borderRadius: 8,
                    background: 'rgba(255, 75, 75, 0.12)',
                    color: '#ff6b6b',
                    fontSize: 13,
                    display: 'flex',
                    alignItems: 'center',
                    gap: 8,
                  }}
                >
                  <AlertCircle size={16} /> {error}
                </div>
              )}

              {/* Provider Selection */}
              <div>
                <label className="field-label" style={{ marginBottom: 8, display: 'block' }}>
                  Default Transcription Provider
                </label>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                  <button
                    type="button"
                    className={`btn ${provider === 'deepgram' ? 'btn-primary' : ''}`}
                    style={{
                      justifyContent: 'flex-start',
                      padding: '10px 12px',
                      height: 'auto',
                      textAlign: 'left',
                      border: provider === 'deepgram' ? '1px solid var(--accent)' : '1px solid var(--border)',
                    }}
                    onClick={() => setProvider('deepgram')}
                  >
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>Deepgram Nova-2</div>
                      <div style={{ fontSize: 11, opacity: 0.8 }}>
                        Recommended • Fast & exact word sync
                      </div>
                    </div>
                  </button>

                  <button
                    type="button"
                    className={`btn ${provider === 'groq' ? 'btn-primary' : ''}`}
                    style={{
                      justifyContent: 'flex-start',
                      padding: '10px 12px',
                      height: 'auto',
                      textAlign: 'left',
                      border: provider === 'groq' ? '1px solid var(--accent)' : '1px solid var(--border)',
                    }}
                    onClick={() => setProvider('groq')}
                  >
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>Groq Whisper</div>
                      <div style={{ fontSize: 11, opacity: 0.8 }}>
                        Whisper Large v3 Turbo • Free tier
                      </div>
                    </div>
                  </button>
                </div>
              </div>

              {/* Deepgram Key Card */}
              <div
                style={{
                  background: 'var(--bg-elevated)',
                  border: provider === 'deepgram' ? '1px solid rgba(255, 229, 0, 0.3)' : '1px solid var(--border)',
                  borderRadius: 10,
                  padding: 16,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Volume2 size={16} style={{ color: 'var(--accent)' }} />
                    <span style={{ fontWeight: 600, fontSize: 14 }}>Deepgram API Key</span>
                  </div>
                  {settings?.has_deepgram ? (
                    <span
                      style={{
                        fontSize: 11,
                        padding: '2px 8px',
                        borderRadius: 12,
                        background: 'rgba(0, 230, 153, 0.15)',
                        color: '#00e699',
                        fontWeight: 600,
                      }}
                    >
                      Active ({settings.deepgram_masked})
                    </span>
                  ) : (
                    <span
                      style={{
                        fontSize: 11,
                        padding: '2px 8px',
                        borderRadius: 12,
                        background: 'rgba(255, 180, 0, 0.15)',
                        color: '#ffb400',
                      }}
                    >
                      Not configured
                    </span>
                  )}
                </div>

                <div style={{ position: 'relative' }}>
                  <input
                    type={showDg ? 'text' : 'password'}
                    className="input"
                    placeholder={
                      settings?.has_deepgram
                        ? 'Enter new key to replace existing'
                        : 'Paste your Deepgram API Key (starts with dg_...)'
                    }
                    value={deepgramKey}
                    onChange={(e) => {
                      setDeepgramKey(e.target.value);
                      setDgTestResult(null);
                    }}
                    style={{ paddingRight: 75, fontFamily: showDg ? 'var(--font-mono)' : 'inherit' }}
                  />
                  <div
                    style={{
                      position: 'absolute',
                      right: 8,
                      top: '50%',
                      transform: 'translateY(-50%)',
                      display: 'flex',
                      gap: 4,
                    }}
                  >
                    <button
                      type="button"
                      className="btn btn-icon btn-sm"
                      onClick={() => setShowDg((v) => !v)}
                      title={showDg ? 'Hide key' : 'Show key'}
                    >
                      {showDg ? <EyeOff size={14} /> : <Eye size={14} />}
                    </button>
                  </div>
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <a
                    href="https://console.deepgram.com"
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
                    Get free Deepgram key ($200 free credit) <ExternalLink size={12} />
                  </a>

                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!deepgramKey.trim() || testingDg}
                    onClick={() => handleTestKey('deepgram')}
                  >
                    {testingDg ? (
                      <Loader2 size={13} className="spin" />
                    ) : (
                      <CheckCircle2 size={13} />
                    )}
                    Test Connection
                  </button>
                </div>

                {dgTestResult && (
                  <div
                    style={{
                      fontSize: 12,
                      padding: '6px 10px',
                      borderRadius: 6,
                      background: dgTestResult.ok ? 'rgba(0, 230, 153, 0.12)' : 'rgba(255, 75, 75, 0.12)',
                      color: dgTestResult.ok ? '#00e699' : '#ff6b6b',
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                    }}
                  >
                    {dgTestResult.ok ? <Check size={13} /> : <AlertCircle size={13} />}
                    {dgTestResult.msg}
                  </div>
                )}
              </div>

              {/* Groq Key Card */}
              <div
                style={{
                  background: 'var(--bg-elevated)',
                  border: provider === 'groq' ? '1px solid rgba(255, 229, 0, 0.3)' : '1px solid var(--border)',
                  borderRadius: 10,
                  padding: 16,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Sparkles size={16} style={{ color: 'var(--accent)' }} />
                    <span style={{ fontWeight: 600, fontSize: 14 }}>Groq Cloud API Key</span>
                  </div>
                  {settings?.has_groq ? (
                    <span
                      style={{
                        fontSize: 11,
                        padding: '2px 8px',
                        borderRadius: 12,
                        background: 'rgba(0, 230, 153, 0.15)',
                        color: '#00e699',
                        fontWeight: 600,
                      }}
                    >
                      Active ({settings.groq_masked})
                    </span>
                  ) : (
                    <span
                      style={{
                        fontSize: 11,
                        padding: '2px 8px',
                        borderRadius: 12,
                        background: 'rgba(255, 180, 0, 0.15)',
                        color: '#ffb400',
                      }}
                    >
                      Not configured
                    </span>
                  )}
                </div>

                <div style={{ position: 'relative' }}>
                  <input
                    type={showGroq ? 'text' : 'password'}
                    className="input"
                    placeholder={
                      settings?.has_groq
                        ? 'Enter new key to replace existing'
                        : 'Paste your Groq API Key (starts with gsk_...)'
                    }
                    value={groqKey}
                    onChange={(e) => {
                      setGroqKey(e.target.value);
                      setGroqTestResult(null);
                    }}
                    style={{ paddingRight: 75, fontFamily: showGroq ? 'var(--font-mono)' : 'inherit' }}
                  />
                  <div
                    style={{
                      position: 'absolute',
                      right: 8,
                      top: '50%',
                      transform: 'translateY(-50%)',
                      display: 'flex',
                      gap: 4,
                    }}
                  >
                    <button
                      type="button"
                      className="btn btn-icon btn-sm"
                      onClick={() => setShowGroq((v) => !v)}
                      title={showGroq ? 'Hide key' : 'Show key'}
                    >
                      {showGroq ? <EyeOff size={14} /> : <Eye size={14} />}
                    </button>
                  </div>
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <a
                    href="https://console.groq.com/keys"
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
                    Get free Groq API key <ExternalLink size={12} />
                  </a>

                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!groqKey.trim() || testingGroq}
                    onClick={() => handleTestKey('groq')}
                  >
                    {testingGroq ? (
                      <Loader2 size={13} className="spin" />
                    ) : (
                      <CheckCircle2 size={13} />
                    )}
                    Test Connection
                  </button>
                </div>

                {groqTestResult && (
                  <div
                    style={{
                      fontSize: 12,
                      padding: '6px 10px',
                      borderRadius: 6,
                      background: groqTestResult.ok ? 'rgba(0, 230, 153, 0.12)' : 'rgba(255, 75, 75, 0.12)',
                      color: groqTestResult.ok ? '#00e699' : '#ff6b6b',
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                    }}
                  >
                    {groqTestResult.ok ? <Check size={13} /> : <AlertCircle size={13} />}
                    {groqTestResult.msg}
                  </div>
                )}
              </div>

              {/* Gemini Key Card (Optional) */}
              <div
                style={{
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border)',
                  borderRadius: 10,
                  padding: 16,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <KeyRound size={16} style={{ color: 'var(--text-muted)' }} />
                    <div>
                      <span style={{ fontWeight: 600, fontSize: 14 }}>Google Gemini API Key</span>
                      <span style={{ fontSize: 11, color: 'var(--text-muted)', marginLeft: 6 }}>
                        (Optional • Post kits & viral picking)
                      </span>
                    </div>
                  </div>
                  {settings?.has_gemini ? (
                    <span
                      style={{
                        fontSize: 11,
                        padding: '2px 8px',
                        borderRadius: 12,
                        background: 'rgba(0, 230, 153, 0.15)',
                        color: '#00e699',
                        fontWeight: 600,
                      }}
                    >
                      Active ({settings.gemini_masked})
                    </span>
                  ) : (
                    <span
                      style={{
                        fontSize: 11,
                        padding: '2px 8px',
                        borderRadius: 12,
                        background: 'rgba(255, 255, 255, 0.05)',
                        color: 'var(--text-muted)',
                      }}
                    >
                      Optional
                    </span>
                  )}
                </div>

                <div style={{ position: 'relative' }}>
                  <input
                    type={showGemini ? 'text' : 'password'}
                    className="input"
                    placeholder={
                      settings?.has_gemini
                        ? 'Enter new key to replace existing'
                        : 'Paste Google Gemini API Key'
                    }
                    value={geminiKey}
                    onChange={(e) => {
                      setGeminiKey(e.target.value);
                      setGeminiTestResult(null);
                    }}
                    style={{ paddingRight: 75, fontFamily: showGemini ? 'var(--font-mono)' : 'inherit' }}
                  />
                  <div
                    style={{
                      position: 'absolute',
                      right: 8,
                      top: '50%',
                      transform: 'translateY(-50%)',
                      display: 'flex',
                      gap: 4,
                    }}
                  >
                    <button
                      type="button"
                      className="btn btn-icon btn-sm"
                      onClick={() => setShowGemini((v) => !v)}
                      title={showGemini ? 'Hide key' : 'Show key'}
                    >
                      {showGemini ? <EyeOff size={14} /> : <Eye size={14} />}
                    </button>
                  </div>
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <a
                    href="https://aistudio.google.com/app/apikey"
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
                    Get free Gemini API key <ExternalLink size={12} />
                  </a>

                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!geminiKey.trim() || testingGemini}
                    onClick={() => handleTestKey('gemini')}
                  >
                    {testingGemini ? (
                      <Loader2 size={13} className="spin" />
                    ) : (
                      <CheckCircle2 size={13} />
                    )}
                    Test Connection
                  </button>
                </div>

                {geminiTestResult && (
                  <div
                    style={{
                      fontSize: 12,
                      padding: '6px 10px',
                      borderRadius: 6,
                      background: geminiTestResult.ok ? 'rgba(0, 230, 153, 0.12)' : 'rgba(255, 75, 75, 0.12)',
                      color: geminiTestResult.ok ? '#00e699' : '#ff6b6b',
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                    }}
                  >
                    {geminiTestResult.ok ? <Check size={13} /> : <AlertCircle size={13} />}
                    {geminiTestResult.msg}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        <div className="modal-footer" style={{ justifyContent: 'space-between' }}>
          <div>
            {saveSuccess && (
              <span
                style={{
                  fontSize: 13,
                  color: '#00e699',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                }}
              >
                <Check size={15} /> Saved successfully!
              </span>
            )}
          </div>
          <div style={{ display: 'flex', gap: 10 }}>
            <button className="btn" onClick={onClose} disabled={saving}>
              Cancel
            </button>
            <button
              className="btn btn-primary"
              onClick={handleSave}
              disabled={saving || loading}
            >
              {saving ? <Loader2 size={14} className="spin" /> : <Check size={14} />}
              Save Settings
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
