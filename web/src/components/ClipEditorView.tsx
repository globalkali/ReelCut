import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  Check,
  Crop,
  FileText,
  Loader2,
  Pause,
  Play,
  RotateCcw,
  Scissors,
  Sparkles,
  Trash2,
  Type,
} from 'lucide-react';
import { api, formatDuration, formatTimecode, mediaUrl } from '../api';
import { buildTimedChunks } from '../captions';
import { QualityPanel } from './QualityPanel';
import { AudioFields } from './AudioFields';
import { LAYOUT_OPTIONS, PUNCH_IN_OPTIONS, type PunchIn, type CaptionStyle, type ClipItem, type JobInfo, type Project } from '../types';
import { CaptionStudio } from './CaptionStudio';
import { CaptionLayer } from './CaptionLayer';
import { ProgressPill } from './ProgressPill';

interface Props {
  project: Project;
  clipId: number;
  onBack: () => void;
  onProjectUpdated: () => Promise<void>;
}

export const ClipEditorView: React.FC<Props> = ({
  project,
  clipId,
  onBack,
  onProjectUpdated,
}) => {
  const clip = useMemo(
    () => project.clips.find((c) => c.id === clipId) ?? null,
    [project.clips, clipId]
  );

  const [activeTab, setActiveTab] = useState<'captions' | 'trim' | 'transcript' | 'framing' | 'check'>('captions');
  const [orientation, setOrientation] = useState<'9:16' | '1:1' | '4:5' | '16:9'>(
    clip?.orientation ?? '9:16'
  );
  const [start, setStart] = useState(clip?.start ?? 0);
  const [end, setEnd] = useState(clip?.end ?? 0);
  const [words, setWords] = useState<[string, number, number][]>(clip?.words ?? []);
  const [layout, setLayout] = useState(clip?.layout ?? 'auto');
  const [punchIn, setPunchIn] = useState<PunchIn>(clip?.punch_in ?? 'off');
  const [music, setMusic] = useState(clip?.music ?? project.settings?.music ?? 'none');
  const [sfx, setSfx] = useState(Boolean(clip?.sfx ?? project.settings?.sfx));
  const [tightened, setTightened] = useState(clip?.tightened ?? true);

  const [captionStyle, setCaptionStyle] = useState<CaptionStyle>(() => ({
    font: clip?.style?.font ?? 'Montserrat',
    highlight: clip?.style?.highlight ?? 'FFE500',
    color1: clip?.style?.color1 ?? '#FFFFFF',
    font_size: clip?.style?.font_size ?? 88,
    highlight_type: clip?.style?.highlight_type ?? 'color',
    box_color: clip?.style?.box_color,
    uppercase: clip?.style?.uppercase ?? true,
    position: clip?.style?.position ?? 'bottom',
    offset: clip?.style?.offset ?? 24,
    align: clip?.style?.align ?? 'center',
    valign: clip?.style?.valign ?? 'bottom',
    pos_x: clip?.style?.pos_x ?? 50,
    pos_y: clip?.style?.pos_y ?? 70,
    lines: clip?.style?.lines ?? 1,
    characters: clip?.style?.characters ?? 10,
    auto_rotation: clip?.style?.auto_rotation ?? false,
    words_per_caption: clip?.style?.words_per_caption ?? 3,
    shadow: clip?.style?.shadow ?? 'hard',
    bg_box: clip?.style?.bg_box ?? false,
  }));

  const [transcriptWords, setTranscriptWords] = useState<[string, number, number][]>([]);
  const [contextPad, setContextPad] = useState(18);
  const [trimMode, setTrimMode] = useState<'start' | 'end'>('start');
  const [editingWordIdx, setEditingWordIdx] = useState<number | null>(null);
  const [editingDraft, setEditingDraft] = useState('');

  const [previewMode, setPreviewMode] = useState<'live' | 'rendered'>(
    clip?.base_file ? 'live' : 'rendered'
  );
  const [currentTime, setCurrentTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  // Measured preview size, so captions scale exactly like the rendered frame.
  const stageRef = useRef<HTMLDivElement | null>(null);
  const [stageSize, setStageSize] = useState<{ w: number; h: number } | null>(null);
  useEffect(() => {
    const el = stageRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      const r = entries[0]?.contentRect;
      if (r && r.width > 0) setStageSize({ w: r.width, h: r.height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const [renderJob, setRenderJob] = useState<JobInfo | null>(null);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Sync local state whenever clip changes
  useEffect(() => {
    if (!clip) return;
    setOrientation(clip.orientation ?? '9:16');
    setStart(clip.start);
    setEnd(clip.end);
    setWords(clip.words ?? []);
    setLayout(clip.layout || 'auto');
    setPunchIn(clip.punch_in ?? 'off');
    setTightened(Boolean(clip.tightened));
    setCaptionStyle({
      font: clip.style?.font ?? 'Montserrat',
      highlight: clip.style?.highlight ?? 'FFE500',
      color1: clip.style?.color1 ?? '#FFFFFF',
      font_size: clip.style?.font_size ?? 88,
      highlight_type: clip.style?.highlight_type ?? 'color',
      box_color: clip.style?.box_color,
      uppercase: clip.style?.uppercase ?? true,
      position: clip.style?.position ?? 'bottom',
      offset: clip.style?.offset ?? 24,
      align: clip.style?.align ?? 'center',
      valign: clip.style?.valign ?? 'bottom',
      pos_x: clip.style?.pos_x ?? 50,
      pos_y: clip.style?.pos_y ?? 70,
      lines: clip.style?.lines ?? 1,
      characters: clip.style?.characters ?? 10,
      auto_rotation: clip.style?.auto_rotation ?? false,
      words_per_caption: clip.style?.words_per_caption ?? 3,
      shadow: clip.style?.shadow ?? 'hard',
      bg_box: clip.style?.bg_box ?? false,
    });
    if (clip.base_file) setPreviewMode('live');
  }, [clip?.id, clip?.rendered_at]);

  // Load project transcript for context trimming
  useEffect(() => {
    api
      .getTranscript(project.id)
      .then((res) => setTranscriptWords(res.words || []))
      .catch(() => setTranscriptWords([]));
  }, [project.id]);

  // Subscribe to SSE while rendering
  const activeJobId =
    renderJob && (renderJob.status === 'queued' || renderJob.status === 'running')
      ? renderJob.id
      : null;

  useEffect(() => {
    if (!activeJobId) return;
    const es = new EventSource(`/api/jobs/${encodeURIComponent(activeJobId)}/events`);
    es.onmessage = (msg) => {
      try {
        const evt = JSON.parse(msg.data);
        if (evt.type === 'progress' || evt.type === 'status') {
          setRenderJob((prev) => ({ ...(prev ?? evt), ...evt }));
        } else if (evt.type === 'done') {
          setRenderJob((prev) => ({ ...(prev ?? evt), ...evt }));
          setNotice('Clip rendered and updated.');
          onProjectUpdated();
          es.close();
        } else if (evt.type === 'error' || evt.type === 'cancelled') {
          setRenderJob((prev) => ({ ...(prev ?? evt), ...evt }));
          if (evt.type === 'error') setError(evt.message || 'Render failed');
          es.close();
        }
      } catch {
        // ignore
      }
    };
    es.onerror = () => es.close();
    return () => es.close();
  }, [activeJobId]);

  const chunks = useMemo(() => {
    const charLimit = captionStyle.characters || 10;
    const dynamicMaxWords = Math.max(
      captionStyle.words_per_caption || 3,
      Math.ceil(charLimit / 3.5)
    );
    return buildTimedChunks(words, dynamicMaxWords, charLimit);
  }, [words, captionStyle.words_per_caption, captionStyle.characters]);

  const activeChunk = useMemo(
    () => chunks.find((c) => currentTime >= c.start && currentTime < c.end) ?? null,
    [chunks, currentTime]
  );

  const activeWordInChunk = useMemo(() => {
    if (!activeChunk) return -1;
    let idx = 0;
    activeChunk.words.forEach((w, i) => {
      if (currentTime >= w.start) idx = i;
    });
    return idx;
  }, [activeChunk, currentTime]);

  const contextWords = useMemo(() => {
    if (transcriptWords.length === 0) return [];
    const lo = Math.max(0, start - contextPad);
    const hi = end + contextPad;
    return transcriptWords
      .map((w, idx) => ({ text: w[0], start: w[1], end: w[2], idx }))
      .filter((w) => w.end >= lo && w.start <= hi);
  }, [transcriptWords, start, end, contextPad]);

  if (!clip) {
    return (
      <div className="empty-state">
        <h3>Clip not found</h3>
        <button className="btn" onClick={onBack}>
          <ArrowLeft size={15} /> Back to project
        </button>
      </div>
    );
  }

  const orientationChanged = orientation !== (clip.orientation || '9:16');
  const trimChanged =
    Math.abs(start - clip.start) > 0.05 ||
    Math.abs(end - clip.end) > 0.05 ||
    layout !== clip.layout ||
    punchIn !== (clip.punch_in ?? 'off') ||
    tightened !== Boolean(clip.tightened) ||
    orientationChanged;

  const needsRecut = trimChanged || !clip.base_file;
  const hasBase = Boolean(clip.base_file);

  const videoSrc =
    previewMode === 'live' && clip.base_file
      ? mediaUrl(project.id, clip.base_file, clip.rendered_at)
      : mediaUrl(project.id, clip.file, clip.rendered_at);

  const showOverlay = previewMode === 'live';

  const seekTo = (t: number) => {
    const v = videoRef.current;
    if (!v) return;
    v.currentTime = Math.max(0, t);
    setCurrentTime(Math.max(0, t));
  };

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      v.play().catch(() => { });
    } else {
      v.pause();
    }
  };

  const handleReset = () => {
    setOrientation(clip.orientation ?? '9:16');
    setStart(clip.start);
    setEnd(clip.end);
    setWords(clip.words ?? []);
    setLayout(clip.layout || 'auto');
    setPunchIn(clip.punch_in ?? 'off');
    setTightened(Boolean(clip.tightened));
    setCaptionStyle({
      font: clip.style?.font ?? 'Montserrat',
      highlight: clip.style?.highlight ?? 'FFE500',
      color1: clip.style?.color1 ?? '#FFFFFF',
      font_size: clip.style?.font_size ?? 88,
      highlight_type: clip.style?.highlight_type ?? 'color',
      box_color: clip.style?.box_color,
      uppercase: clip.style?.uppercase ?? true,
      position: clip.style?.position ?? 'bottom',
      offset: clip.style?.offset ?? 24,
      align: clip.style?.align ?? 'center',
      valign: clip.style?.valign ?? 'bottom',
      pos_x: clip.style?.pos_x ?? 50,
      pos_y: clip.style?.pos_y ?? 70,
      lines: clip.style?.lines ?? 1,
      characters: clip.style?.characters ?? 10,
      auto_rotation: clip.style?.auto_rotation ?? false,
      words_per_caption: clip.style?.words_per_caption ?? 3,
      shadow: clip.style?.shadow ?? 'hard',
      bg_box: clip.style?.bg_box ?? false,
    });
    setNotice(null);
    setError(null);
  };

  const commitWordEdit = (idx: number, nextText: string) => {
    const trimmed = nextText.trim();
    setWords((prev) => {
      if (!trimmed) {
        return prev.filter((_, i) => i !== idx);
      }
      return prev.map((w, i) => (i === idx ? [trimmed, w[1], w[2]] : w));
    });
    setEditingWordIdx(null);
  };

  const handleSaveAndRender = async () => {
    if (end <= start + 1) {
      setError('Clip end must be at least 1 second after start.');
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await api.patchClip(project.id, clip.id, {
        start: Number(start.toFixed(2)),
        end: Number(end.toFixed(2)),
        words,
        layout,
        punch_in: punchIn,
        music,
        sfx,
        tightened,
        orientation,
        style: captionStyle,
      });
      const startedJob = await api.renderClip(project.id, clip.id, needsRecut);
      setRenderJob(startedJob);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleApplyToAll = async (newStyle: CaptionStyle) => {
    if (!window.confirm(`Apply this caption style to all ${project.clips.length} clips in this project?`)) return;
    setSaving(true);
    setError(null);
    try {
      for (const c of project.clips) {
        await api.patchClip(project.id, c.id, { style: newStyle });
      }
      setNotice(`Applied "${newStyle.name || 'custom'}" style to all clips in this project.`);
      await onProjectUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteClip = async () => {
    if (!window.confirm(`Delete Clip #${clip.id} from this project?`)) return;
    try {
      await api.deleteClip(project.id, clip.id);
      await onProjectUpdated();
      onBack();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const isRendering = Boolean(activeJobId);

  // Scaled font size based on 330px reference width (vs 1080px video)
  const previewFontPx = Math.max(15, Math.round(((captionStyle.font_size || 88) / 1080) * 330));

  const stageAspect = {
    '9:16': '9 / 16',
    '1:1': '1 / 1',
    '4:5': '4 / 5',
    '16:9': '16 / 9',
  }[orientation];

  const stageMaxWidth = {
    '9:16': 330,
    '1:1': 410,
    '4:5': 360,
    '16:9': 540,
  }[orientation];

  return (
    <div>
      {/* Editor Header */}
      <div className="project-header" style={{ flexWrap: 'wrap', gap: 14 }}>
        <div className="project-header-left" style={{ minWidth: 260 }}>
          <button className="btn btn-sm" onClick={onBack}>
            <ArrowLeft size={15} /> {project.name}
          </button>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <h1 style={{ margin: 0 }}>Clip #{clip.id} Editor</h1>
            </div>
            <div className="project-sub mono" style={{ marginTop: 2 }}>
              {formatTimecode(start)} – {formatTimecode(end)} ({(end - start).toFixed(1)}s)
              {needsRecut
                ? ' • Settings changed (will re-cut ~1 min)'
                : ' • Fast caption-only render (~20s)'}
            </div>
          </div>
        </div>

        {/* Orientation Switcher Pills Matching Spec */}
        <div
          className="orientation-switcher"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            background: 'var(--surface-2)',
            padding: '3px 4px',
            borderRadius: 8,
            border: '1px solid var(--border)',
            gap: 4,
          }}
          title="Change aspect ratio. Re-cuts video frame on next render."
        >
          {(['9:16', '1:1', '4:5', '16:9'] as const).map((r) => (
            <button
              key={r}
              type="button"
              className={`chip ${orientation === r ? 'active' : ''}`}
              style={{
                padding: '4px 10px',
                fontSize: 12,
                fontWeight: orientation === r ? 700 : 500,
              }}
              onClick={() => setOrientation(r)}
            >
              {r}
            </button>
          ))}
        </div>

        {/* Actions & Progress Pill */}
        <div className="toolbar-group" style={{ marginLeft: 'auto' }}>
          {isRendering && renderJob && (
            <ProgressPill
              job={renderJob}
              showCancel
              onCancel={() => api.cancelJob(renderJob.id)}
            />
          )}

          <button
            className="btn btn-sm btn-danger"
            onClick={handleDeleteClip}
            disabled={isRendering || saving}
            title="Delete this clip"
          >
            <Trash2 size={14} />
          </button>
          <button
            className="btn btn-sm"
            onClick={handleReset}
            disabled={isRendering || saving}
          >
            <RotateCcw size={14} /> Reset
          </button>
          <button
            className="btn btn-primary"
            onClick={handleSaveAndRender}
            disabled={isRendering || saving}
          >
            {isRendering || saving ? (
              <Loader2 size={15} className="spin" />
            ) : (
              <Sparkles size={15} />
            )}
            {needsRecut ? 'Re-cut & Render' : 'Render clip'}
          </button>
        </div>
      </div>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          {error}
        </div>
      )}
      {notice && !isRendering && (
        <div className="alert alert-warn" style={{ marginBottom: 16 }}>
          <Check size={15} /> {notice}
        </div>
      )}

      {/* Main Grid: Preview Stage on Left, Tabbed Studio on Right */}
      <div className="editor-grid">
        {/* Left: Preview Stage Card */}
        <div className="editor-stage-card">
          <div className="editor-stage-header">
            <div className="chip-group">
              <button
                className={`chip ${previewMode === 'live' ? 'active' : ''}`}
                onClick={() => setPreviewMode('live')}
                title={
                  hasBase
                    ? 'Plays un-captioned clip with instant live caption styling'
                    : 'Overlays live caption edits on top of the clip'
                }
              >
                Live preview
              </button>
              <button
                className={`chip ${previewMode === 'rendered' ? 'active' : ''}`}
                onClick={() => setPreviewMode('rendered')}
              >
                Rendered MP4
              </button>
            </div>
            <button className="btn btn-sm btn-icon" onClick={togglePlay} title="Play / Pause">
              {playing ? <Pause size={14} /> : <Play size={14} />}
            </button>
          </div>

          <div
            ref={stageRef}
            className="editor-video-stage"
            style={{
              aspectRatio: stageAspect,
              maxWidth: stageMaxWidth,
              margin: '0 auto',
            }}
            onClick={togglePlay}
          >
            <video
              key={videoSrc}
              ref={videoRef}
              src={videoSrc}
              controls
              playsInline
              onClick={(e) => e.stopPropagation()}
              onPlay={() => setPlaying(true)}
              onPause={() => setPlaying(false)}
              onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
            />

            {/* Floating Progress Pill overlay matching Image 1 */}
            {isRendering && renderJob && (
              <div
                style={{
                  position: 'absolute',
                  top: 14,
                  left: 14,
                  zIndex: 25,
                  pointerEvents: 'auto',
                }}
              >
                <ProgressPill
                  job={renderJob}
                  showCancel
                  onCancel={() => api.cancelJob(renderJob.id)}
                />
              </div>
            )}

            {/* Live Caption Overlay Layer */}
            {showOverlay && activeChunk && (
              <CaptionLayer
                activeChunk={activeChunk}
                currentTime={currentTime}
                style={captionStyle}
                // font_size is px on the rendered frame's short side (1080), so the
                // preview scale is the stage's short side / 1080.
                scale={
                  stageSize
                    ? Math.min(stageSize.w, stageSize.h) / 1080
                    : Math.min(stageMaxWidth, stageMaxWidth / ({ '9:16': 9 / 16, '1:1': 1, '4:5': 4 / 5, '16:9': 16 / 9 }[orientation] ?? 1)) / 1080
                }
              />
            )}
          </div>

          <div className="editor-stage-footer mono">
            <span>
              {formatDuration(currentTime)} / {formatDuration(clip.duration)}
            </span>
            <span>{hasBase ? 'Clean base ready' : 'Legacy clip (re-cuts on render)'}</span>
          </div>
        </div>

        {/* Right: Tabbed Editing Panels matching Image 2 & spec */}
        <div className="editor-panels">
          {/* Top Panel Tabs */}
          <div
            className="editor-tabs"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              background: 'var(--surface-2)',
              padding: 4,
              borderRadius: 22,
              border: '1px solid var(--border)',
              width: 'fit-content',
              marginBottom: 4,
            }}
          >
            <button
              type="button"
              className={`tab-btn ${activeTab === 'captions' ? 'active' : ''}`}
              style={{
                padding: '6px 18px',
                borderRadius: 18,
                fontWeight: activeTab === 'captions' ? 700 : 500,
                fontSize: 13,
                background: activeTab === 'captions' ? '#000000' : 'transparent',
                color: activeTab === 'captions' ? '#ffffff' : 'var(--text-muted)',
                boxShadow: activeTab === 'captions' ? '0 1px 4px rgba(0,0,0,0.4)' : 'none',
              }}
              onClick={() => setActiveTab('captions')}
            >
              Captions
            </button>
            <button
              type="button"
              className={`tab-btn ${activeTab === 'transcript' ? 'active' : ''}`}
              style={{
                padding: '6px 18px',
                borderRadius: 18,
                fontWeight: activeTab === 'transcript' ? 700 : 500,
                fontSize: 13,
                background: activeTab === 'transcript' ? '#000000' : 'transparent',
                color: activeTab === 'transcript' ? '#ffffff' : 'var(--text-muted)',
                boxShadow: activeTab === 'transcript' ? '0 1px 4px rgba(0,0,0,0.4)' : 'none',
              }}
              onClick={() => setActiveTab('transcript')}
            >
              Transcript
            </button>
            <button
              type="button"
              className={`tab-btn ${activeTab === 'trim' ? 'active' : ''}`}
              style={{
                padding: '6px 14px',
                borderRadius: 18,
                fontWeight: activeTab === 'trim' ? 700 : 500,
                fontSize: 12,
                background: activeTab === 'trim' ? '#000000' : 'transparent',
                color: activeTab === 'trim' ? '#ffffff' : 'var(--text-muted)',
              }}
              onClick={() => setActiveTab('trim')}
            >
              Trim
            </button>
            <button
              type="button"
              className={`tab-btn ${activeTab === 'framing' ? 'active' : ''}`}
              style={{
                padding: '6px 14px',
                borderRadius: 18,
                fontWeight: activeTab === 'framing' ? 700 : 500,
                fontSize: 12,
                background: activeTab === 'framing' ? '#000000' : 'transparent',
                color: activeTab === 'framing' ? '#ffffff' : 'var(--text-muted)',
              }}
              onClick={() => setActiveTab('framing')}
            >
              Framing &amp; audio
            </button>
            <button
              type="button"
              className={`tab-btn ${activeTab === 'check' ? 'active' : ''}`}
              style={{
                padding: '6px 14px',
                borderRadius: 18,
                fontWeight: activeTab === 'check' ? 700 : 500,
                fontSize: 12,
                background: activeTab === 'check' ? '#000000' : 'transparent',
                color: activeTab === 'check' ? '#ffffff' : 'var(--text-muted)',
              }}
              onClick={() => setActiveTab('check')}
            >
              Check
              {clip.quality && clip.quality.passed < clip.quality.total
                ? ` ⚠ ${clip.quality.total - clip.quality.passed}`
                : ''}
            </button>
          </div>

          {/* TAB 5: QUALITY CHECK */}
          {activeTab === 'check' && (
            <div className="editor-panel">
              <div className="editor-panel-head">
                <h3 style={{ margin: 0 }}>Quality check</h3>
              </div>
              <QualityPanel
                report={clip.quality}
                onSeek={(t) => {
                  if (videoRef.current) videoRef.current.currentTime = t;
                }}
                onFix={(patch) => {
                  setCaptionStyle((s) => ({ ...s, ...patch }));
                  setNotice('Captions moved. Render the clip to apply it.');
                }}
              />
            </div>
          )}

          {/* TAB 1: CAPTIONS STUDIO */}
          {activeTab === 'captions' && (
            <div className="editor-panel">
              <CaptionStudio
                style={captionStyle}
                onChange={setCaptionStyle}
                onApplyToAll={handleApplyToAll}
              />
            </div>
          )}

          {/* TAB 2: TRIM */}
          {activeTab === 'trim' && (
            <div className="editor-panel">
              <div className="editor-panel-head">
                <h3 style={{ display: 'flex', alignItems: 'center', gap: 6, margin: 0 }}>
                  <Scissors size={14} /> Trim Edges (Click word to set Start or End)
                </h3>
                <div className="chip-group">
                  <button
                    className={`chip ${trimMode === 'start' ? 'active' : ''}`}
                    onClick={() => setTrimMode('start')}
                  >
                    Click sets Start
                  </button>
                  <button
                    className={`chip ${trimMode === 'end' ? 'active' : ''}`}
                    onClick={() => setTrimMode('end')}
                  >
                    Click sets End
                  </button>
                </div>
              </div>

              {contextWords.length > 0 ? (
                <>
                  <div className="word-flow">
                    {contextWords.map((w) => {
                      const inRange = w.end > start && w.start < end;
                      const isStart = inRange && Math.abs(w.start - start) < 0.35;
                      const isEnd = inRange && Math.abs(w.end - end) < 0.35;
                      return (
                        <button
                          key={w.idx}
                          type="button"
                          className={`word-token ${inRange ? 'in-range' : ''} ${isStart ? 'edge-start' : ''
                            } ${isEnd ? 'edge-end' : ''}`}
                          title={`${w.start.toFixed(2)}s – ${w.end.toFixed(2)}s (click to set ${trimMode})`}
                          onClick={() => {
                            if (trimMode === 'start') {
                              const nextStart = Math.max(0, w.start - 0.15);
                              if (nextStart < end - 1) setStart(Number(nextStart.toFixed(2)));
                            } else {
                              const nextEnd = w.end + 0.25;
                              if (nextEnd > start + 1) setEnd(Number(nextEnd.toFixed(2)));
                            }
                          }}
                        >
                          {w.text}
                        </button>
                      );
                    })}
                  </div>
                  <div className="project-meta">
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => setContextPad((p) => p + 20)}
                    >
                      Show more surrounding words
                    </button>
                    <span style={{ fontSize: 12 }}>
                      {project.source_path
                        ? 'Tip: nudge edges by a sentence, then click Re-cut & Render.'
                        : 'Source video path unavailable — re-cutting requires the original video.'}
                    </span>
                  </div>
                </>
              ) : (
                <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
                  No full transcript available; use the start/end time fields below.
                </div>
              )}

              <div className="field-row-3" style={{ marginTop: 8 }}>
                <div className="field">
                  <label>Start (seconds)</label>
                  <input
                    className="input mono"
                    type="number"
                    step={0.1}
                    min={0}
                    value={start}
                    onChange={(e) => setStart(Math.max(0, Number(e.target.value) || 0))}
                  />
                </div>
                <div className="field">
                  <label>End (seconds)</label>
                  <input
                    className="input mono"
                    type="number"
                    step={0.1}
                    min={0}
                    value={end}
                    onChange={(e) => setEnd(Math.max(0, Number(e.target.value) || 0))}
                  />
                </div>
                <div className="field">
                  <label>Selected length</label>
                  <div
                    className="input mono"
                    style={{ background: 'var(--surface-2)', color: 'var(--accent)' }}
                  >
                    {Math.max(0, end - start).toFixed(1)}s
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 3: TRANSCRIPT & SPELLING FIXES */}
          {activeTab === 'transcript' && (
            <div className="editor-panel">
              <div className="editor-panel-head">
                <h3 style={{ margin: 0 }}>Fix Word Spellings</h3>
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                  {words.length} words • {chunks.length} captions
                </span>
              </div>
              <p style={{ fontSize: 12, color: 'var(--text-muted)', margin: 0 }}>
                Click any word below to fix typos or seek video to that moment. Empty text removes the word.
              </p>

              {chunks.length > 0 ? (
                <div className="chunk-flow" style={{ marginTop: 6 }}>
                  {chunks.map((chunk, cIdx) => {
                    const isActiveChunk = activeChunk === chunk;
                    return (
                      <div
                        key={cIdx}
                        className={`chunk-group ${isActiveChunk ? 'active' : ''}`}
                      >
                        {chunk.words.map((w, wIdx) => {
                          const isEditing = editingWordIdx === w.index;
                          const isSpeaking = isActiveChunk && wIdx === activeWordInChunk;
                          if (isEditing) {
                            return (
                              <input
                                key={w.index}
                                autoFocus
                                className="caption-word-input"
                                value={editingDraft}
                                onChange={(e) => setEditingDraft(e.target.value)}
                                onBlur={() => commitWordEdit(w.index, editingDraft)}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter') {
                                    commitWordEdit(w.index, editingDraft);
                                  } else if (e.key === 'Escape') {
                                    setEditingWordIdx(null);
                                  }
                                }}
                              />
                            );
                          }
                          return (
                            <button
                              key={w.index}
                              type="button"
                              className={`caption-word-btn ${isSpeaking ? 'speaking' : ''}`}
                              title={`${w.start.toFixed(2)}s — click to edit & seek`}
                              onClick={() => {
                                seekTo(w.start);
                                setEditingWordIdx(w.index);
                                setEditingDraft(w.rawText);
                              }}
                            >
                              {w.text}
                            </button>
                          );
                        })}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
                  No word timestamps loaded for this clip yet.
                </div>
              )}
            </div>
          )}

          {/* TAB 4: FRAMING & SILENCE */}
          {activeTab === 'framing' && (
            <div className="editor-panel">
              <div className="editor-panel-head">
                <h3 style={{ margin: 0 }}>Framing & Auto-Editor</h3>
              </div>

              <div className="field-row">
                <div className="field">
                  <label>Framing Layout</label>
                  <select
                    className="select"
                    value={layout}
                    onChange={(e) => setLayout(e.target.value)}
                  >
                    {LAYOUT_OPTIONS.map(([key, title, desc]) => (
                      <option key={key} value={key}>
                        {title} ({desc.toLowerCase()})
                      </option>
                    ))}
                  </select>
                </div>

                <div className="field" style={{ justifyContent: 'flex-end' }}>
                  <label className="checkbox-row" style={{ paddingBottom: 8 }}>
                    <input
                      type="checkbox"
                      checked={tightened}
                      onChange={(e) => setTightened(e.target.checked)}
                    />
                    <span>Remove dead silences (Auto-Editor)</span>
                  </label>
                </div>
              </div>

              <div className="field">
                <label>Punch-in zooms</label>
                <select
                  className="select"
                  value={punchIn}
                  onChange={(e) => setPunchIn(e.target.value as PunchIn)}
                >
                  {PUNCH_IN_OPTIONS.map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
                <span className="muted" style={{ fontSize: 12 }}>
                  Zooms in when the speaker gets louder (Smart track and Centre crop only).
                </span>
              </div>
              <AudioFields music={music} sfx={sfx} onMusic={setMusic} onSfx={setSfx} />
              {clip.layout === 'auto' && clip.layout_used && (
                <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                  Auto chose: {LAYOUT_OPTIONS.find(([k]) => k === clip.layout_used)?.[1] ?? clip.layout_used}
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
