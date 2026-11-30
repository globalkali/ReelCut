import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Film, Globe, Link2, Loader2, Play, Upload, X } from 'lucide-react';
import { api, formatBytes, formatDuration } from '../api';
import { CAPTION_LANGUAGES } from '../languages';
import { DEFAULT_SETTINGS, LAYOUT_OPTIONS, PUNCH_IN_OPTIONS, type PunchIn, type Project, type LinkInfo, type ProjectSettings, type StorageInfo } from '../types';
import { AudioFields } from './AudioFields';

interface Props {
  storage: StorageInfo | null;
  existingProject?: Project | null;
  onCreatedOrStarted: (projectId: string) => void;
  onClose: () => void;
}

export const NewVideoModal: React.FC<Props> = ({
  storage,
  existingProject,
  onCreatedOrStarted,
  onClose,
}) => {
  const isRerun = Boolean(existingProject);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [settings, setSettings] = useState<ProjectSettings>({
    ...DEFAULT_SETTINGS,
    ...(existingProject?.settings ?? {}),
    language:
      existingProject?.settings?.language ??
      existingProject?.language ??
      DEFAULT_SETTINGS.language,
  });
  const [submitting, setSubmitting] = useState(false);
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [sourceKind, setSourceKind] = useState<'file' | 'link'>('file');
  const [linkUrl, setLinkUrl] = useState('');
  const [linkInfo, setLinkInfo] = useState<LinkInfo | null>(null);
  const [linkChecking, setLinkChecking] = useState(false);
  const [linkError, setLinkError] = useState<string | null>(null);
  const checkedUrl = useRef('');

  const looksLikeLink = (text: string) => /^https?:\/\/\S+\.\S+/i.test(text.trim());

  const checkLink = async (url: string) => {
    const clean = url.trim();
    if (!looksLikeLink(clean) || clean === checkedUrl.current) return;
    checkedUrl.current = clean;
    setLinkChecking(true);
    setLinkError(null);
    setLinkInfo(null);
    try {
      const info = await api.linkInfo(clean);
      if (checkedUrl.current === clean) setLinkInfo(info);
    } catch (err) {
      if (checkedUrl.current === clean) setLinkError(err instanceof Error ? err.message : String(err));
    } finally {
      if (checkedUrl.current === clean) setLinkChecking(false);
    }
  };

  // Check a pasted or typed link shortly after the user stops typing.
  useEffect(() => {
    if (sourceKind !== 'link') return;
    const t = window.setTimeout(() => void checkLink(linkUrl), 600);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [linkUrl, sourceKind]);

  const update = <K extends keyof ProjectSettings>(key: K, val: ProjectSettings[K]) => {
    setSettings((prev) => ({ ...prev, [key]: val }));
  };

  const fileTooBigForDisk =
    sourceKind === 'file' &&
    selectedFile &&
    storage &&
    selectedFile.size > Math.max(0, storage.free_bytes - 300 * 1024 * 1024);

  const handleSubmit = async (autoStart: boolean) => {
    setError(null);
    if (!isRerun && sourceKind === 'file' && !selectedFile) {
      setError('Click Browse to choose a video file.');
      return;
    }
    if (!isRerun && sourceKind === 'link' && !looksLikeLink(linkUrl)) {
      setError('Paste a video link, for example https://www.youtube.com/watch?v=...');
      return;
    }
    if (settings.min <= 0 || settings.max < settings.min) {
      setError('Minimum length must be positive and not larger than maximum length.');
      return;
    }
    setSubmitting(true);
    setUploadPct(null);
    try {
      if (isRerun && existingProject) {
        await api.runProject(existingProject.id, settings);
        onCreatedOrStarted(existingProject.id);
      } else if (sourceKind === 'link') {
        const created = await api.createProjectFromLink(linkUrl.trim(), settings, autoStart);
        onCreatedOrStarted(created.id);
      } else if (selectedFile) {
        setUploadPct(0);
        const created = await api.uploadProject(
          selectedFile,
          settings,
          autoStart,
          (pct) => setUploadPct(pct)
        );
        onCreatedOrStarted(created.id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setSubmitting(false);
      setUploadPct(null);
    }
  };

  return (
    <>
      <div className="modal-backdrop" onClick={() => !submitting && onClose()}>
        <div className="modal" onClick={(e) => e.stopPropagation()}>
          <div className="modal-header">
            <h2>{isRerun ? `Run pipeline — ${existingProject?.name}` : 'New video'}</h2>
            <button
              className="btn btn-icon"
              onClick={onClose}
              disabled={submitting}
              aria-label="Close"
            >
              <X size={16} />
            </button>
          </div>

          <div className="modal-body">
            {storage?.low_space && (
              <div className="alert alert-warn">
                <AlertTriangle size={16} />
                <span>
                  Low disk space ({formatBytes(storage.free_bytes)} free on {storage.drive}). Uploading
                  copies the video, so consider cleaning old work files first.
                </span>
              </div>
            )}

            {fileTooBigForDisk && (
              <div className="alert alert-error">
                <AlertTriangle size={16} />
                <span>
                  This file ({formatBytes(selectedFile!.size)}) is close to your free space (
                  {formatBytes(storage!.free_bytes)}). Free some space before uploading it.
                </span>
              </div>
            )}

            {error && <div className="alert alert-error">{error}</div>}

            {!isRerun && (
              <div className="segmented-group" role="tablist" style={{ alignSelf: 'flex-start' }}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={sourceKind === 'file'}
                  className={`segmented-btn ${sourceKind === 'file' ? 'active' : ''}`}
                  style={{ gap: 6, padding: '6px 12px', fontSize: 13 }}
                  disabled={submitting}
                  onClick={() => { setSourceKind('file'); setError(null); }}
                >
                  <Upload size={14} /> From this PC
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={sourceKind === 'link'}
                  className={`segmented-btn ${sourceKind === 'link' ? 'active' : ''}`}
                  style={{ gap: 6, padding: '6px 12px', fontSize: 13 }}
                  disabled={submitting}
                  onClick={() => { setSourceKind('link'); setError(null); }}
                >
                  <Link2 size={14} /> From a link
                </button>
              </div>
            )}

            {!isRerun && sourceKind === 'link' && (
              <div className="field">
                <label htmlFor="video-link">YouTube or other video link</label>
                <div className="input-with-btn">
                  <input
                    id="video-link"
                    className="input"
                    type="url"
                    autoFocus
                    placeholder="https://www.youtube.com/watch?v=..."
                    value={linkUrl}
                    disabled={submitting}
                    onChange={(e) => {
                      setLinkUrl(e.target.value);
                      setError(null);
                      if (e.target.value.trim() !== checkedUrl.current) {
                        setLinkInfo(null);
                        setLinkError(null);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') void checkLink(linkUrl);
                    }}
                  />
                  {linkUrl && !submitting && (
                    <button
                      type="button"
                      className="btn btn-icon"
                      title="Clear link"
                      onClick={() => {
                        setLinkUrl('');
                        setLinkInfo(null);
                        setLinkError(null);
                        checkedUrl.current = '';
                      }}
                    >
                      <X size={14} />
                    </button>
                  )}
                </div>
                {linkChecking && (
                  <span className="muted" style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 6 }}>
                    <Loader2 size={13} className="spin" /> Checking the link...
                  </span>
                )}
                {linkInfo && !linkChecking && (
                  <span style={{ fontSize: 12.5, display: 'flex', alignItems: 'flex-start', gap: 6 }}>
                    <CheckCircle2 size={14} style={{ color: 'var(--accent)', flexShrink: 0, marginTop: 1 }} />
                    <span>
                      <strong>{linkInfo.title}</strong>
                      <span className="muted">
                        {' • '}
                        {formatDuration(linkInfo.duration)}
                        {linkInfo.size_bytes ? ` • about ${formatBytes(linkInfo.size_bytes)}` : ''}
                        {linkInfo.uploader ? ` • ${linkInfo.uploader}` : ''}
                      </span>
                    </span>
                  </span>
                )}
                {linkError && !linkChecking && (
                  <span style={{ fontSize: 12, color: 'var(--red)' }}>{linkError}</span>
                )}
                {!linkInfo && !linkError && !linkChecking && (
                  <span className="muted" style={{ fontSize: 12 }}>
                    Downloaded at up to 1080p when the job starts. Only use videos you have the rights to clip.
                  </span>
                )}
              </div>
            )}

            {!isRerun && sourceKind === 'file' && (
              <>
                <div className="field">
                  <label>Select video from Windows Explorer</label>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="video/*,.mp4,.mkv,.mov,.webm,.avi,.m4v"
                    style={{ display: 'none' }}
                    onChange={(e) => {
                      const f = e.target.files?.[0] ?? null;
                      if (f) {
                        setSelectedFile(f);
                        setError(null);
                      }
                    }}
                  />

                  <div className="input-with-btn">
                    <div
                      className="input"
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 8,
                        cursor: 'pointer',
                        color: selectedFile ? 'var(--text)' : 'var(--text-dim)',
                      }}
                      onClick={() => !submitting && fileInputRef.current?.click()}
                    >
                      <span
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 8,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        <Film size={15} style={{ color: selectedFile ? 'var(--accent)' : undefined, flexShrink: 0 }} />
                        {selectedFile
                          ? `${selectedFile.name} (${formatBytes(selectedFile.size)})`
                          : 'Click Browse to open Windows Explorer...'}
                      </span>
                      {selectedFile && !submitting && (
                        <button
                          type="button"
                          className="btn btn-icon"
                          style={{ padding: 2, border: 'none', background: 'none' }}
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelectedFile(null);
                            if (fileInputRef.current) fileInputRef.current.value = '';
                          }}
                          title="Clear file"
                        >
                          <X size={14} />
                        </button>
                      )}
                    </div>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={submitting}
                      onClick={() => fileInputRef.current?.click()}
                    >
                      <Upload size={15} />
                      Browse
                    </button>
                  </div>
                </div>

                {uploadPct !== null && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    <div className="project-meta">
                      <span style={{ color: 'var(--accent)', fontWeight: 600 }}>
                        {uploadPct < 100 ? 'Uploading video...' : 'Checking audio & creating thumbnail...'}
                      </span>
                      <span className="mono">{uploadPct}%</span>
                    </div>
                    <div className="progress-track">
                      <div className="progress-fill" style={{ width: `${uploadPct}%` }} />
                    </div>
                  </div>
                )}

              </>
            )}

            <div className="field-row-3">
              <div className="field">
                <label>Clips</label>
                <input
                  className="input mono"
                  type="number"
                  min={1}
                  max={25}
                  value={settings.clips}
                  onChange={(e) => update('clips', Math.max(1, Number(e.target.value) || 1))}
                />
              </div>
              <div className="field">
                <label>Min length (s)</label>
                <input
                  className="input mono"
                  type="number"
                  min={5}
                  max={180}
                  value={settings.min}
                  onChange={(e) => update('min', Math.max(5, Number(e.target.value) || 10))}
                />
              </div>
              <div className="field">
                <label>Max length (s)</label>
                <input
                  className="input mono"
                  type="number"
                  min={10}
                  max={300}
                  value={settings.max}
                  onChange={(e) => update('max', Math.max(10, Number(e.target.value) || 60))}
                />
              </div>
            </div>

            <div className="field">
              <label>Framing layout</label>
              <div className="layout-options">
                {LAYOUT_OPTIONS.map(([key, title, desc]) => (
                  <button
                    key={key}
                    type="button"
                    className={`layout-card ${settings.layout === key ? 'selected' : ''}`}
                    onClick={() => update('layout', key)}
                  >
                    <strong>{title}</strong>
                    <span>{desc}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="field">
              <label>Punch-in zooms</label>
              <select
                className="select"
                value={settings.punch_in ?? 'off'}
                onChange={(e) => update('punch_in', e.target.value as PunchIn)}
              >
                {PUNCH_IN_OPTIONS.map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
              <span className="muted" style={{ fontSize: 12 }}>
                Quick zoom when the speaker gets louder, held to the end of the sentence.
              </span>
            </div>

            {/* Caption Language Selection Before Starting Pipeline */}
            <div className="field">
              <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
                <Globe size={15} style={{ color: 'var(--accent)' }} /> Caption Language (Spoken Language)
              </label>
              <select
                className="select"
                style={{ fontSize: 13, height: 38 }}
                value={settings.language ?? ''}
                onChange={(e) => update('language', e.target.value || null)}
              >
                <option value="">Detect automatically</option>
                {CAPTION_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name}
                  </option>
                ))}
              </select>
              <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                Speech recognition and word-level timing will be optimized for this language.
              </span>
            </div>

            <AudioFields
              music={settings.music ?? 'none'}
              sfx={Boolean(settings.sfx)}
              onMusic={(v) => update('music', v)}
              onSfx={(v) => update('sfx', v)}
            />

            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={settings.tighten}
                onChange={(e) => update('tighten', e.target.checked)}
              />
              <span>Remove dead silences automatically (Auto-Editor)</span>
            </label>
          </div>

          <div className="modal-footer">
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              Runs locally on CPU • one job at a time
            </span>
            <div className="toolbar-group">
              <button className="btn" onClick={onClose} disabled={submitting}>
                Cancel
              </button>
              {!isRerun && (
                <button
                  className="btn"
                  onClick={() => handleSubmit(false)}
                  disabled={submitting || Boolean(fileTooBigForDisk) || (sourceKind === 'link' && Boolean(linkError))}
                >
                  Add only
                </button>
              )}
              <button
                className="btn btn-primary"
                onClick={() => handleSubmit(true)}
                disabled={submitting || Boolean(fileTooBigForDisk) || (!isRerun && sourceKind === 'link' && Boolean(linkError))}
              >
                {submitting ? <Loader2 size={15} className="spin" /> : <Play size={15} />}
                {isRerun
                  ? 'Start run'
                  : uploadPct !== null
                  ? `Uploading ${uploadPct}%`
                  : submitting && sourceKind === 'link'
                  ? 'Adding...'
                  : 'Start clipping'}
              </button>
            </div>
          </div>
        </div>
      </div>

    </>
  );
};
