import { useEffect, useState } from 'react';
import { AlertCircle, Check, KeyRound, Loader2, X } from 'lucide-react';
import { api } from '../api';
import type { AppSettings, TranscriptionProvider } from '../types';
import { ApiKeyCard } from './ApiKeyCard';
import { type Detection, TranscriptionKeyCard, providerName } from './TranscriptionKeyCard';

interface SettingsModalProps {
  onClose: () => void;
  onSaved?: (settings: AppSettings) => void;
}

export function SettingsModal({ onClose, onSaved }: SettingsModalProps) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [provider, setProvider] = useState<TranscriptionProvider>('deepgram');
  const [speechKey, setSpeechKey] = useState('');
  const [detection, setDetection] = useState<Detection | null>(null);
  const [geminiKey, setGeminiKey] = useState('');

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

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      const payload: Record<string, string> = { transcription_provider: provider };
      const key = speechKey.trim();
      let added: TranscriptionProvider | null = null;
      if (key) {
        // Use the result of the live check, or run it now if it has not finished yet.
        const found = detection?.key === key ? detection : { key, ...(await api.detectKey(key)) };
        setDetection(found);
        if (!found.ok || !found.provider) {
          setError(found.message || 'This key could not be matched to Deepgram, ElevenLabs or Groq.');
          return;
        }
        added = found.provider;
        payload[`${found.provider}_api_key`] = key;
        payload.transcription_provider = found.provider; // a newly added key becomes the one in use
      }
      if (geminiKey.trim()) payload.gemini_api_key = geminiKey.trim();

      const updated = await api.saveSettings(payload);
      setSettings(updated);
      setProvider(updated.transcription_provider);
      setSaveSuccess(added ? `Saved your ${providerName(added)} key.` : 'Saved successfully!');
      if (onSaved) onSaved(updated);
      setTimeout(() => onClose(), 900);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" style={{ maxWidth: 580 }} onClick={(e) => e.stopPropagation()}>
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
                Only the audio track is sent for transcription, never the video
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

              <TranscriptionKeyCard
                settings={settings}
                provider={provider}
                onProviderChange={setProvider}
                value={speechKey}
                onChange={setSpeechKey}
                detection={detection}
                onDetection={setDetection}
              />

              <ApiKeyCard
                provider="gemini"
                title="Google Gemini API Key"
                note="(Optional • Post kits & viral picking)"
                icon={<KeyRound size={16} style={{ color: 'var(--text-muted)' }} />}
                active={Boolean(settings?.has_gemini)}
                masked={settings?.gemini_masked ?? ''}
                optional
                emptyBadge="Optional"
                placeholder="Paste Google Gemini API Key"
                keyUrl="https://aistudio.google.com/app/apikey"
                keyUrlLabel="Get free Gemini API key"
                value={geminiKey}
                onChange={setGeminiKey}
              />
            </div>
          )}
        </div>

        <div className="modal-footer" style={{ justifyContent: 'space-between' }}>
          <div>
            {saveSuccess && (
              <span style={{ fontSize: 13, color: '#00e699', display: 'flex', alignItems: 'center', gap: 6 }}>
                <Check size={15} /> {saveSuccess}
              </span>
            )}
          </div>
          <div style={{ display: 'flex', gap: 10 }}>
            <button className="btn" onClick={onClose} disabled={saving}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={handleSave} disabled={saving || loading}>
              {saving ? <Loader2 size={14} className="spin" /> : <Check size={14} />}
              Save Settings
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
