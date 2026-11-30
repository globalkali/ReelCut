import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronDown,
  ChevronUp,
  Film,
  Loader2,
  Plus,
  Scissors,
  Search,
  X,
} from 'lucide-react';
import { api, formatTimecode, sourceVideoUrl } from '../api';
import type { JobInfo, Project } from '../types';

interface Props {
  project: Project;
  onEditClip: (clipId: number) => void;
  onClipCreated: (job: JobInfo | null) => void;
}

interface Paragraph {
  start: number;
  items: { idx: number; text: string; start: number; end: number }[];
}

export const TranscriptExplorer: React.FC<Props> = ({
  project,
  onEditClip,
  onClipCreated,
}) => {
  const [words, setWords] = useState<[string, number, number][]>([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState('');
  const [matchCursor, setMatchCursor] = useState(0);

  const [selStartIdx, setSelStartIdx] = useState<number | null>(null);
  const [selEndIdx, setSelEndIdx] = useState<number | null>(null);
  const [selectMode, setSelectMode] = useState(false);

  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [videoTime, setVideoTime] = useState(0);
  const [videoPlayError, setVideoPlayError] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const wordRefs = useRef<Record<number, HTMLButtonElement | null>>({});

  useEffect(() => {
    setLoading(true);
    api
      .getTranscript(project.id)
      .then((res) => setWords(res.words || []))
      .catch((err) => setError(err instanceof Error ? err.message : String(err)))
      .finally(() => setLoading(false));
  }, [project.id]);

  // Group words into readable paragraphs split on pauses >= 1.5s or ~35 words.
  const paragraphs = useMemo<Paragraph[]>(() => {
    const out: Paragraph[] = [];
    let current: Paragraph | null = null;
    words.forEach(([text, start, end], idx) => {
      const prev = idx > 0 ? words[idx - 1] : null;
      const gap = prev ? start - prev[2] : 0;
      const needBreak =
        !current ||
        gap >= 1.5 ||
        (current.items.length >= 32 && /[.?!]$/.test(prev?.[0] ?? ''));
      if (needBreak) {
        current = { start, items: [] };
        out.push(current);
      }
      current!.items.push({ idx, text, start, end });
    });
    return out;
  }, [words]);

  const matchIndices = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    const hits: number[] = [];
    words.forEach(([text], idx) => {
      if (text.toLowerCase().includes(q)) hits.push(idx);
    });
    return hits;
  }, [words, query]);

  const matchSet = useMemo(() => new Set(matchIndices), [matchIndices]);

  useEffect(() => {
    setMatchCursor(0);
  }, [query]);

  const jumpToMatch = (nextIdx: number) => {
    if (matchIndices.length === 0) return;
    const wrapped = (nextIdx + matchIndices.length) % matchIndices.length;
    setMatchCursor(wrapped);
    const wordIdx = matchIndices[wrapped];
    wordRefs.current[wordIdx]?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    seekSource(words[wordIdx][1]);
  };

  const seekSource = (seconds: number) => {
    const v = videoRef.current;
    if (!v || videoPlayError) return;
    v.currentTime = Math.max(0, seconds);
    setVideoTime(Math.max(0, seconds));
  };

  const clipForTime = (t: number) =>
    project.clips.find((c) => t >= c.start && t <= c.end) ?? null;

  const selectionRange = useMemo(() => {
    if (selStartIdx === null) return null;
    const a = selEndIdx === null ? selStartIdx : Math.min(selStartIdx, selEndIdx);
    const b = selEndIdx === null ? selStartIdx : Math.max(selStartIdx, selEndIdx);
    const slice = words.slice(a, b + 1);
    if (slice.length === 0) return null;
    const start = Math.max(0, slice[0][1] - 0.15);
    const end = slice[slice.length - 1][2] + 0.25;
    return {
      a,
      b,
      start,
      end,
      duration: end - start,
      text: slice.map((w) => w[0]).join(' '),
    };
  }, [words, selStartIdx, selEndIdx]);

  const handleWordClick = (idx: number, e: React.MouseEvent) => {
    const w = words[idx];
    seekSource(w[1]);

    if (selectMode || e.shiftKey) {
      if (selStartIdx === null) {
        setSelStartIdx(idx);
        setSelEndIdx(null);
      } else if (selEndIdx === null) {
        setSelEndIdx(idx);
      } else {
        setSelStartIdx(idx);
        setSelEndIdx(null);
      }
    }
  };

  const handleMakeManualClip = async () => {
    if (!selectionRange) return;
    if (selectionRange.duration < 2) {
      setError('Select at least 2 seconds of speech to make a clip.');
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const res = await api.createClip(project.id, {
        start: Number(selectionRange.start.toFixed(2)),
        end: Number(selectionRange.end.toFixed(2)),
        text: selectionRange.text,
        auto_render: Boolean(project.source_path),
      });
      setSelStartIdx(null);
      setSelEndIdx(null);
      setSelectMode(false);
      onClipCreated(res.job);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  if (loading) {
    return (
      <div className="empty-state">
        <Loader2 size={24} className="spin" />
        <h3>Loading transcript...</h3>
      </div>
    );
  }

  if (words.length === 0) {
    return (
      <div className="empty-state">
        <h3>No transcript saved yet</h3>
        <p>Run the pipeline on this video to generate its searchable word transcript.</p>
      </div>
    );
  }

  return (
    <div>
      <div className="toolbar" style={{ marginBottom: 16 }}>
        <div className="toolbar-group">
          <div className="search-box">
            <Search size={14} />
            <input
              className="search-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search words in transcript..."
              onKeyDown={(e) => {
                if (e.key === 'Enter' && matchIndices.length > 0) {
                  jumpToMatch(matchCursor + (e.shiftKey ? -1 : 1));
                }
              }}
            />
          </div>
          {query.trim() && (
            <div className="toolbar-group" style={{ gap: 6 }}>
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                {matchIndices.length === 0
                  ? '0 matches'
                  : `${matchCursor + 1} / ${matchIndices.length}`}
              </span>
              <button
                className="btn btn-sm btn-icon"
                disabled={matchIndices.length === 0}
                onClick={() => jumpToMatch(matchCursor - 1)}
              >
                <ChevronUp size={14} />
              </button>
              <button
                className="btn btn-sm btn-icon"
                disabled={matchIndices.length === 0}
                onClick={() => jumpToMatch(matchCursor + 1)}
              >
                <ChevronDown size={14} />
              </button>
            </div>
          )}
        </div>

        <div className="toolbar-group">
          <button
            className={`btn btn-sm ${selectMode ? 'btn-primary' : ''}`}
            onClick={() => {
              setSelectMode((s) => !s);
              if (selectMode) {
                setSelStartIdx(null);
                setSelEndIdx(null);
              }
            }}
          >
            <Scissors size={14} />
            {selectMode ? 'Selecting passage (click start & end word)' : 'Select passage to clip'}
          </button>
        </div>
      </div>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 14 }}>
          {error}
        </div>
      )}

      <div className="transcript-layout">
        {/* Left: Source Video & Manual Clip Selection Box */}
        <div className="transcript-sidebar">
          <div className="source-player-card">
            {project.source_path && !videoPlayError ? (
              <video
                ref={videoRef}
                controls
                preload="metadata"
                src={sourceVideoUrl(project.id)}
                onTimeUpdate={(e) => setVideoTime(e.currentTarget.currentTime)}
                onError={() => setVideoPlayError(true)}
              />
            ) : (
              <div style={{ padding: 28, textAlign: 'center', color: 'var(--text-muted)' }}>
                <Film size={24} />
                <div style={{ fontSize: 12.5, marginTop: 8 }}>
                  {project.source_path
                    ? 'Browser cannot play this source codec directly — you can still select passages from the transcript.'
                    : 'Original source video path not linked for this legacy project.'}
                </div>
              </div>
            )}
            <div className="editor-stage-footer mono">
              <span>Source @ {formatTimecode(videoTime)}</span>
              <span>{words.length.toLocaleString()} words</span>
            </div>
          </div>

          <div className="editor-panel">
            <div className="editor-panel-head">
              <h3>Make clip by hand</h3>
              {selectionRange && (
                <button
                  className="btn btn-sm btn-icon"
                  onClick={() => {
                    setSelStartIdx(null);
                    setSelEndIdx(null);
                  }}
                  title="Clear selection"
                >
                  <X size={13} />
                </button>
              )}
            </div>

            {selectionRange ? (
              <>
                <div className="mono" style={{ fontSize: 12, color: 'var(--accent)' }}>
                  {formatTimecode(selectionRange.start)} – {formatTimecode(selectionRange.end)} (
                  {selectionRange.duration.toFixed(1)}s)
                </div>
                <p
                  style={{
                    margin: 0,
                    fontSize: 12.5,
                    color: '#d1d5db',
                    maxHeight: 110,
                    overflowY: 'auto',
                    lineHeight: 1.45,
                  }}
                >
                  “{selectionRange.text}”
                </p>
                <button
                  className="btn btn-primary"
                  disabled={creating || !project.source_path}
                  onClick={handleMakeManualClip}
                >
                  {creating ? <Loader2 size={14} className="spin" /> : <Plus size={14} />}
                  Make clip from selection
                </button>
              </>
            ) : (
              <div style={{ fontSize: 12.5, color: 'var(--text-muted)', lineHeight: 1.5 }}>
                Click any word to jump the video there. Turn on{' '}
                <strong>Select passage</strong> (or hold <strong>Shift</strong> and click two
                words) to turn any moment into a vertical clip.
              </div>
            )}
          </div>

          {project.clips.length > 0 && (
            <div className="editor-panel">
              <div className="editor-panel-head">
                <h3>Picked clips</h3>
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {project.clips.map((c) => (
                  <button
                    key={c.id}
                    className="btn btn-sm mono"
                    onClick={() => onEditClip(c.id)}
                    title={`Open Clip #${c.id} in editor`}
                  >
                    #{c.id} {formatTimecode(c.start)}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Right: Clickable Full Transcript */}
        <div className="transcript-scroll">
          {paragraphs.map((para, pIdx) => (
            <div key={pIdx} className="transcript-block">
              <span className="transcript-ts mono">{formatTimecode(para.start)}</span>
              <div className="transcript-words">
                {para.items.map((w) => {
                  const inSelection =
                    selectionRange !== null &&
                    w.idx >= selectionRange.a &&
                    w.idx <= selectionRange.b;
                  const pickedClip = clipForTime(w.start);
                  const isHit = matchSet.has(w.idx);
                  const isPlayingHere =
                    videoTime > 0 && videoTime >= w.start && videoTime <= w.end;

                  return (
                    <button
                      key={w.idx}
                      ref={(el) => {
                        wordRefs.current[w.idx] = el;
                      }}
                      type="button"
                      className={`word-token ${inSelection ? 'in-range' : ''} ${
                        !inSelection && pickedClip ? 'in-clip' : ''
                      } ${isHit ? 'search-hit' : ''} ${isPlayingHere ? 'current-play' : ''}`}
                      title={
                        pickedClip
                          ? `${formatTimecode(w.start)} (in Clip #${pickedClip.id})`
                          : formatTimecode(w.start)
                      }
                      onClick={(e) => handleWordClick(w.idx, e)}
                    >
                      {w.text}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
