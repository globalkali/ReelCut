import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronUp,
  Download,
  FileText,
  Film,
  FolderOpen,
  Loader2,
  MoreVertical,
  Pencil,
  Play,
  Plus,
  Square,
  Terminal,
  Trash2,
  X,
} from 'lucide-react';
import { api, downloadUrl, formatDuration, formatTimecode, mediaUrl } from '../api';
import { QualityBadge } from './QualityPanel';
import { LAYOUT_LABELS, type CandidateItem, type ClipItem, type JobInfo, type Project } from '../types';
import { ClipEditorView } from './ClipEditorView';
import { ProgressPill } from './ProgressPill';
import { TranscriptExplorer } from './TranscriptExplorer';

interface Props {
  projectId: string;
  onBack: () => void;
  onRerunModal: (project: Project) => void;
  onProjectMutated: () => void;
}

export const ProjectView: React.FC<Props> = ({
  projectId,
  onBack,
  onRerunModal,
  onProjectMutated,
}) => {
  const [project, setProject] = useState<Project | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobInfo | null>(null);
  const [showLogs, setShowLogs] = useState(false);

  const [tab, setTab] = useState<'clips' | 'transcript'>('clips');
  const [editingClipId, setEditingClipId] = useState<number | null>(null);
  const [addingCandidateIdx, setAddingCandidateIdx] = useState<number | null>(null);

  const [filter, setFilter] = useState<'all' | 'kept' | 'new' | 'rejected'>('all');
  const [sortBy, setSortBy] = useState<'time' | 'score'>('time');
  const [expandedClip, setExpandedClip] = useState<number | null>(null);
  const [openMenuClipId, setOpenMenuClipId] = useState<number | null>(null);
  const [openProjectMenu, setOpenProjectMenu] = useState(false);

  useEffect(() => {
    const handleDocumentClick = () => {
      setOpenMenuClipId(null);
      setOpenProjectMenu(false);
    };
    window.addEventListener('click', handleDocumentClick);
    return () => window.removeEventListener('click', handleDocumentClick);
  }, []);

  const loadProject = async () => {
    try {
      const p = await api.getProject(projectId);
      setProject(p);
      setJob(p.active_job ?? null);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setLoading(true);
    setEditingClipId(null);
    setTab('clips');
    loadProject();
  }, [projectId]);

  // Subscribe to SSE live progress stream whenever a job is queued or running.
  const activeJobId =
    job && (job.status === 'queued' || job.status === 'running') ? job.id : null;

  useEffect(() => {
    if (!activeJobId) return;
    const es = new EventSource(`/api/jobs/${encodeURIComponent(activeJobId)}/events`);

    es.onmessage = (msg) => {
      try {
        const evt = JSON.parse(msg.data);
        if (evt.type === 'progress' || evt.type === 'status') {
          setJob((prev) => ({
            ...(prev ?? evt),
            ...evt,
            logs: evt.logs ?? prev?.logs ?? [],
          }));
        } else if (evt.type === 'log') {
          setJob((prev) =>
            prev ? { ...prev, logs: [...prev.logs.slice(-149), evt.line] } : prev
          );
        } else if (evt.type === 'clip_done') {
          loadProject();
          onProjectMutated();
        } else if (evt.type === 'done' || evt.type === 'cancelled' || evt.type === 'error') {
          setJob((prev) => ({ ...(prev ?? evt), ...evt }));
          loadProject();
          onProjectMutated();
          es.close();
        }
      } catch {
        // ignore keepalive
      }
    };

    es.onerror = () => {
      es.close();
    };

    return () => es.close();
  }, [activeJobId]);

  const handleToggleStatus = async (clip: ClipItem, target: 'kept' | 'rejected') => {
    if (!project) return;
    const nextStatus: ClipItem['status'] = clip.status === target ? 'new' : target;
    setProject((prev) =>
      prev
        ? {
          ...prev,
          clips: prev.clips.map((c) =>
            c.id === clip.id ? { ...c, status: nextStatus } : c
          ),
        }
        : prev
    );
    try {
      await api.patchClip(project.id, clip.id, { status: nextStatus });
      onProjectMutated();
    } catch {
      loadProject();
    }
  };

  const handleDeleteClip = async (clip: ClipItem) => {
    if (!project) return;
    if (!window.confirm(`Delete Clip #${clip.id}? This will permanently remove its video file.`)) {
      return;
    }
    setProject((prev) =>
      prev
        ? {
          ...prev,
          clips: prev.clips.filter((c) => c.id !== clip.id),
        }
        : prev
    );
    try {
      await api.deleteClip(project.id, clip.id);
      onProjectMutated();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      loadProject();
    }
  };

  const handleAddCandidate = async (candidate: CandidateItem, idx: number) => {
    if (!project) return;
    setAddingCandidateIdx(idx);
    setError(null);
    try {
      const res = await api.createClip(project.id, {
        start: candidate.start,
        end: candidate.end,
        text: candidate.text,
        score: candidate.score,
        auto_render: Boolean(project.source_path),
      });
      if (res.job) setJob(res.job);
      await loadProject();
      onProjectMutated();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAddingCandidateIdx(null);
    }
  };

  const handleCancel = async () => {
    if (!job) return;
    try {
      const updated = await api.cancelJob(job.id);
      setJob(updated);
    } catch {
      // ignore
    }
  };

  const handleOpenFolder = async () => {
    if (!project) return;
    try {
      await api.openFolder(project.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDeleteWholeProject = async () => {
    if (!project) return;
    const isRunning = job && (job.status === 'queued' || job.status === 'running');
    if (isRunning) {
      alert('Please cancel the running job before deleting this project.');
      return;
    }
    if (
      !window.confirm(
        `Delete project "${project.name}" and all of its clips? This will permanently delete the project folder on disk.`
      )
    ) {
      return;
    }
    try {
      await api.deleteProject(project.id);
      onProjectMutated();
      onBack();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const visibleClips = useMemo(() => {
    if (!project) return [];
    const list = project.clips.filter((c) => {
      if (filter === 'all') return true;
      return c.status === filter;
    });
    if (sortBy === 'score') {
      return [...list].sort((a, b) => b.score - a.score);
    }
    return [...list].sort((a, b) => a.start - b.start);
  }, [project, filter, sortBy]);

  if (loading && !project) {
    return (
      <div className="empty-state">
        <Loader2 size={24} className="spin" />
        <h3>Loading project...</h3>
      </div>
    );
  }

  if (error && !project) {
    return (
      <div className="empty-state">
        <h3>Could not open project</h3>
        <p>{error}</p>
        <button className="btn" onClick={onBack}>
          <ArrowLeft size={15} /> Back to Library
        </button>
      </div>
    );
  }

  if (!project) return null;

  // Clip Editor sub-screen
  if (editingClipId !== null) {
    return (
      <ClipEditorView
        project={project}
        clipId={editingClipId}
        onBack={() => {
          setEditingClipId(null);
          loadProject();
        }}
        onProjectUpdated={async () => {
          await loadProject();
          onProjectMutated();
        }}
      />
    );
  }

  const isRunning = job && (job.status === 'queued' || job.status === 'running');
  const keptCount = project.clips.filter((c) => c.status === 'kept').length;
  const rejectedCount = project.clips.filter((c) => c.status === 'rejected').length;

  return (
    <div>
      <div className="project-header">
        <div className="project-header-left">
          <button className="btn btn-sm" onClick={onBack}>
            <ArrowLeft size={15} /> Library
          </button>
          <div style={{ minWidth: 0 }}>
            <h1 title={project.name}>{project.name}</h1>
            <div className="project-sub mono">
              {project.duration > 0 ? formatDuration(project.duration) : '—'}
              {project.language ? ` • ${project.language.toUpperCase()}` : ''}
              {project.word_count > 0 ? ` • ${project.word_count.toLocaleString()} words` : ''}
              {` • ${project.clips.length} clips (${keptCount} kept)`}
            </div>
          </div>
        </div>

        <div className="toolbar-group">
          <div className="tabs">
            <button
              className={`tab-btn ${tab === 'clips' ? 'active' : ''}`}
              onClick={() => setTab('clips')}
            >
              <Film size={14} /> Clips
            </button>
            <button
              className={`tab-btn ${tab === 'transcript' ? 'active' : ''}`}
              onClick={() => setTab('transcript')}
            >
              <FileText size={14} /> Transcript
            </button>
          </div>

          {/* Live Progress Pill in Header Toolbar */}
          {isRunning && job && (
            <ProgressPill
              job={job}
              onClick={() => setShowLogs((s) => !s)}
              showCancel
              onCancel={handleCancel}
            />
          )}

          <button className="btn btn-sm" onClick={handleOpenFolder}>
            <FolderOpen size={14} /> Open folder
          </button>
          {(project.source_path || project.source_url) && project.clips.length === 0 && (
            <button
              className="btn btn-sm btn-primary"
              disabled={Boolean(isRunning)}
              onClick={() => onRerunModal(project)}
            >
              <Play size={14} /> Make clips
            </button>
          )}
          <button
            className="btn btn-sm btn-danger"
            onClick={handleDeleteWholeProject}
            title="Delete whole project and all files from disk"
          >
            <Trash2 size={14} /> Delete Project
          </button>

          {/* Project actions 3-dots dropdown */}
          <div className="dropdown-wrapper" onClick={(e) => e.stopPropagation()}>
            <button
              className={`btn btn-sm btn-icon ${openProjectMenu ? 'active' : ''}`}
              onClick={(e) => {
                e.stopPropagation();
                setOpenProjectMenu((v) => !v);
              }}
              title="Project actions"
            >
              <MoreVertical size={14} />
            </button>

            {openProjectMenu && (
              <div
                className="dropdown-menu"
                style={{ right: 0, top: 'calc(100% + 4px)', bottom: 'auto' }}
                onClick={(e) => e.stopPropagation()}
              >
                <button
                  className="dropdown-item"
                  onClick={() => {
                    setOpenProjectMenu(false);
                    handleOpenFolder();
                  }}
                >
                  <FolderOpen size={13} />
                  <span>Open Folder</span>
                </button>
                <div className="dropdown-divider" />
                <button
                  className="dropdown-item danger"
                  onClick={() => {
                    setOpenProjectMenu(false);
                    handleDeleteWholeProject();
                  }}
                >
                  <Trash2 size={13} />
                  <span>Delete Project</span>
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          {error}
        </div>
      )}

      {/* Live Job Progress / Error Banner */}
      {job && (isRunning || job.status === 'error') && (
        <div className={`job-banner ${job.status === 'error' ? 'error' : ''}`}>
          <div className="job-banner-top">
            <div className="job-banner-title">
              {isRunning && <Loader2 size={16} className="spin" style={{ color: 'var(--accent)' }} />}
              <span>{job.message}</span>
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                {Math.round(job.percent)}% • {formatDuration(job.elapsed)} elapsed
              </span>
            </div>
            <div className="toolbar-group">
              <button className="btn btn-sm" onClick={() => setShowLogs((s) => !s)}>
                <Terminal size={13} />
                Logs ({job.logs.length})
                {showLogs ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
              </button>
              {isRunning && (
                <button className="btn btn-sm btn-danger" onClick={handleCancel}>
                  <Square size={12} /> Cancel
                </button>
              )}
            </div>
          </div>

          {isRunning && (
            <div className="progress-track">
              <div className="progress-fill" style={{ width: `${Math.max(3, job.percent)}%` }} />
            </div>
          )}

          {showLogs && (
            <div className="job-logs mono">
              {job.logs.length === 0
                ? 'Waiting for worker output...'
                : job.logs.map((line, i) => <div key={i}>{line}</div>)}
            </div>
          )}
        </div>
      )}

      {tab === 'transcript' ? (
        <TranscriptExplorer
          project={project}
          onEditClip={(cid) => setEditingClipId(cid)}
          onClipCreated={async (createdJob) => {
            if (createdJob) setJob(createdJob);
            setTab('clips');
            await loadProject();
            onProjectMutated();
          }}
        />
      ) : (
        <>
          {/* Filter & Sort Bar */}
          {project.clips.length > 0 && (
            <div className="toolbar" style={{ marginBottom: 16 }}>
              <div className="chip-group">
                {(
                  [
                    ['all', `All (${project.clips.length})`],
                    ['kept', `Kept (${keptCount})`],
                    ['new', `Unreviewed (${project.clips.length - keptCount - rejectedCount})`],
                    ['rejected', `Rejected (${rejectedCount})`],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    className={`chip ${filter === key ? 'active' : ''}`}
                    onClick={() => setFilter(key)}
                  >
                    {label}
                  </button>
                ))}
              </div>

              <div className="toolbar-group">
                <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>Sort:</span>
                <select
                  className="select"
                  style={{ width: 'auto', padding: '5px 10px', fontSize: 12 }}
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as 'time' | 'score')}
                >
                  <option value="time">Video order</option>
                  <option value="score">Highest score</option>
                </select>
              </div>
            </div>
          )}

          {/* Clip Review Grid */}
          {visibleClips.length > 0 ? (
            <div className="clips-grid">
              {visibleClips.map((clip) => {
                const isExpanded = expandedClip === clip.id;
                return (
                  <div key={clip.id} className={`clip-card ${clip.status}`}>
                    <div className="clip-video-wrap">
                      <video
                        key={`${clip.id}-${clip.rendered_at ?? 0}`}
                        className="clip-video"
                        controls
                        preload="metadata"
                        poster={
                          clip.thumbnail
                            ? mediaUrl(project.id, clip.thumbnail, clip.rendered_at)
                            : undefined
                        }
                        src={mediaUrl(project.id, clip.file, clip.rendered_at)}
                      />
                      <div className="clip-overlay-badges">
                        <span className="clip-pill mono">{formatDuration(clip.duration)}</span>
                        {clip.ai_score ? (
                          <span className="clip-pill score mono" style={{ background: '#7c3aed', color: '#fff' }} title={clip.reason || 'AI Score'}>
                            ✨ {clip.ai_score.toFixed(1)}
                          </span>
                        ) : (
                          <span className="clip-pill score mono">★ {clip.score.toFixed(1)}</span>
                        )}
                        <QualityBadge report={clip.quality} />
                      </div>
                    </div>

                    <div className="clip-body">
                      <div className="clip-time-row mono">
                        <span>
                          Clip #{clip.id} • {formatTimecode(clip.start)}–{formatTimecode(clip.end)}
                        </span>
                        <span title={clip.layout === 'auto' ? 'Auto layout' : undefined}>
                          {LAYOUT_LABELS[clip.layout_used || clip.layout] || clip.layout}
                        </span>
                      </div>

                      {clip.reason && (
                        <div style={{ fontSize: 11, color: '#f59e0b', marginBottom: 6, lineHeight: 1.3 }}>
                          <span>💡 {clip.reason}</span>
                        </div>
                      )}

                      <p
                        className={`clip-text ${isExpanded ? '' : 'clamped'}`}
                        onClick={() => setExpandedClip(isExpanded ? null : clip.id)}
                        title="Click to expand or collapse full text"
                      >
                        “{clip.text}”
                      </p>

                      <div className="clip-actions">
                        <button
                          className={`btn btn-sm btn-keep ${clip.status === 'kept' ? 'active' : ''}`}
                          onClick={() => handleToggleStatus(clip, 'kept')}
                        >
                          <Check size={14} /> Keep
                        </button>
                        <button
                          className={`btn btn-sm btn-reject ${clip.status === 'rejected' ? 'active' : ''
                            }`}
                          onClick={() => handleToggleStatus(clip, 'rejected')}
                        >
                          <X size={14} /> Reject
                        </button>
                        <button
                          className="btn btn-sm btn-icon"
                          onClick={() => setEditingClipId(clip.id)}
                          title="Edit trim, captions & style"
                        >
                          <Pencil size={14} />
                        </button>

                        {/* 3-dots dropdown menu */}
                        <div className="dropdown-wrapper">
                          <button
                            className={`btn btn-sm btn-icon ${openMenuClipId === clip.id ? 'active' : ''}`}
                            onClick={(e) => {
                              e.stopPropagation();
                              setOpenMenuClipId(openMenuClipId === clip.id ? null : clip.id);
                            }}
                            title="More actions"
                          >
                            <MoreVertical size={14} />
                          </button>

                          {openMenuClipId === clip.id && (
                            <div
                              className="dropdown-menu"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <button
                                className="dropdown-item"
                                onClick={() => {
                                  setOpenMenuClipId(null);
                                  setEditingClipId(clip.id);
                                }}
                              >
                                <Pencil size={13} />
                                <span>Edit Clip</span>
                              </button>
                              <a
                                className="dropdown-item"
                                href={downloadUrl(project.id, clip.id)}
                                download
                                onClick={() => setOpenMenuClipId(null)}
                              >
                                <Download size={13} />
                                <span>Download MP4</span>
                              </a>
                              <div className="dropdown-divider" />
                              <button
                                className="dropdown-item danger"
                                onClick={() => {
                                  setOpenMenuClipId(null);
                                  handleDeleteClip(clip);
                                }}
                              >
                                <Trash2 size={13} />
                                <span>Delete Clip</span>
                              </button>
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="empty-state">
              {isRunning && project.thumbnail && (
                <div
                  style={{
                    position: 'relative',
                    width: 340,
                    maxWidth: '100%',
                    aspectRatio: '16 / 9',
                    borderRadius: 10,
                    overflow: 'hidden',
                    margin: '0 auto 18px',
                    boxShadow: '0 8px 24px rgba(0, 0, 0, 0.5)',
                    background: '#08090c',
                  }}
                >
                  <img
                    src={mediaUrl(project.id, project.thumbnail)}
                    alt={project.name}
                    style={{
                      width: '100%',
                      height: '100%',
                      objectFit: 'cover',
                      filter: 'brightness(0.55)',
                    }}
                  />
                  <div className="project-thumb-clipping-overlay">
                    {job && <ProgressPill job={job} />}
                  </div>
                </div>
              )}
              <h3>{isRunning ? 'Making your clips...' : 'No clips to show'}</h3>
              <p>
                {isRunning
                  ? 'Clips will appear here as soon as each one finishes rendering.'
                  : project.clips.length === 0
                    ? 'Click "Make clips" above to run the pipeline on this video.'
                    : 'No clips match the current filter.'}
              </p>
            </div>
          )}

          {/* Runner-up Moments (Swap-in!) */}
          {project.candidates && project.candidates.length > 0 && (
            <div className="candidates-section">
              <h3>Other strong moments not picked ({project.candidates.length})</h3>
              <div className="candidate-list">
                {project.candidates.slice(0, 8).map((c, idx) => (
                  <div key={idx} className="candidate-row">
                    <span className="mono" style={{ color: 'var(--accent)', fontSize: 12 }}>
                      {formatTimecode(c.start)}
                    </span>
                    <span className="candidate-text">“{c.text}”</span>
                    <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      {c.ai_score ? `✨ ${c.ai_score.toFixed(1)} • ` : ''}{Math.round(c.duration)}s • ★ {c.score.toFixed(1)}
                    </span>
                    <button
                      className="btn btn-sm"
                      disabled={addingCandidateIdx !== null || !project.source_path}
                      onClick={() => handleAddCandidate(c, idx)}
                      title={
                        project.source_path
                          ? 'Render and add this moment as a clip'
                          : 'Source video path required to cut new clips'
                      }
                    >
                      {addingCandidateIdx === idx ? (
                        <Loader2 size={13} className="spin" />
                      ) : (
                        <Plus size={13} />
                      )}
                      Add
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
