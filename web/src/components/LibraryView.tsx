import React, { useEffect, useMemo, useState } from 'react';
import { Film, FolderOpen, Loader2, MoreVertical, Play, Plus, Search, Trash2 } from 'lucide-react';
import { api, formatDuration, mediaUrl } from '../api';
import type { Project } from '../types';
import { ProgressPill } from './ProgressPill';

interface Props {
  projects: Project[];
  loading: boolean;
  onOpenProject: (id: string) => void;
  onNewVideo: () => void;
  onRunProject: (project: Project) => void;
  onProjectDeleted?: () => void;
}

export const LibraryView: React.FC<Props> = ({
  projects,
  loading,
  onOpenProject,
  onNewVideo,
  onRunProject,
  onProjectDeleted,
}) => {
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<'all' | 'ready' | 'working' | 'new'>('all');
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);

  useEffect(() => {
    const handleDocumentClick = () => {
      setOpenMenuId(null);
    };
    window.addEventListener('click', handleDocumentClick);
    return () => window.removeEventListener('click', handleDocumentClick);
  }, []);

  const handleDeleteProject = async (proj: Project) => {
    const isActive = proj.status === 'working' || proj.status === 'queued';
    if (isActive) {
      alert('Please cancel the running job before deleting this project.');
      return;
    }
    if (
      !window.confirm(
        `Delete project "${proj.name}" and all of its clips? This will permanently delete the project folder on disk.`
      )
    ) {
      return;
    }
    try {
      await api.deleteProject(proj.id);
      if (onProjectDeleted) onProjectDeleted();
    } catch (err) {
      alert(err instanceof Error ? err.message : String(err));
    }
  };

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return projects.filter((p) => {
      if (q && !p.name.toLowerCase().includes(q)) return false;
      if (filter === 'ready') return p.status === 'ready';
      if (filter === 'working') return p.status === 'working' || p.status === 'queued';
      if (filter === 'new') return p.status === 'new' || p.status === 'error';
      return true;
    });
  }, [projects, query, filter]);

  return (
    <div>
      <div className="toolbar">
        <div className="toolbar-group">
          <button className="btn btn-primary" onClick={onNewVideo}>
            <Plus size={16} />
            New video
          </button>
          <div className="chip-group">
            {(
              [
                ['all', 'All'],
                ['ready', 'Ready'],
                ['working', 'Working'],
                ['new', 'New'],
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
        </div>

        <div className="search-box">
          <Search size={14} />
          <input
            className="search-input"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search videos..."
          />
        </div>
      </div>

      {loading && projects.length === 0 ? (
        <div className="empty-state">
          <Loader2 size={24} className="spin" />
          <h3>Loading library...</h3>
        </div>
      ) : visible.length === 0 ? (
        <div className="empty-state">
          <Film size={32} />
          <h3>{projects.length === 0 ? 'No videos yet' : 'No matching videos'}</h3>
          <p>
            {projects.length === 0
              ? 'Add a local video to transcribe it and pull out a week of vertical clips.'
              : 'Try a different search term or status filter.'}
          </p>
          {projects.length === 0 && (
            <button className="btn btn-primary" onClick={onNewVideo}>
              <Plus size={16} /> Add your first video
            </button>
          )}
        </div>
      ) : (
        <div className="library-grid">
          {visible.map((proj) => {
            const job = proj.active_job;
            const isActive = proj.status === 'working' || proj.status === 'queued';
            const keptCount = proj.clips.filter((c) => c.status === 'kept').length;

            return (
              <div
                key={proj.id}
                className={`project-card ${openMenuId === proj.id ? 'menu-open' : ''}`}
                onClick={() => onOpenProject(proj.id)}
              >
                <div className="project-thumb-wrap">
                  {proj.thumbnail ? (
                    <img
                      className="project-thumb"
                      src={mediaUrl(proj.id, proj.thumbnail)}
                      alt={proj.name}
                      loading="lazy"
                      style={isActive ? { filter: 'brightness(0.55)' } : undefined}
                    />
                  ) : (
                    <div className="project-thumb-empty" style={isActive ? { filter: 'brightness(0.55)' } : undefined}>
                      <Film size={32} />
                    </div>
                  )}

                  {/* Shaded black thumbnail overlay & centered Progress Capsule while project is clipping */}
                  {isActive && (
                    <div className="project-thumb-clipping-overlay">
                      <ProgressPill
                        job={
                          job || {
                            percent: 5,
                            elapsed: 0,
                            message: 'Starting clipping pipeline...',
                          }
                        }
                      />
                    </div>
                  )}

                  {!isActive && proj.duration > 0 && (
                    <span className="thumb-duration mono">{formatDuration(proj.duration)}</span>
                  )}
                </div>

                <div className="project-body">
                  <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 6 }}>
                    <h3 className="project-title" title={proj.name}>
                      {proj.name}
                    </h3>
                    <div className="dropdown-wrapper" onClick={(e) => e.stopPropagation()}>
                      <button
                        className={`btn btn-sm btn-icon ${openMenuId === proj.id ? 'active' : ''}`}
                        style={{ height: 26, width: 26, padding: 0, flexShrink: 0 }}
                        onClick={(e) => {
                          e.stopPropagation();
                          setOpenMenuId(openMenuId === proj.id ? null : proj.id);
                        }}
                        title="Project options"
                      >
                        <MoreVertical size={14} />
                      </button>
                      {openMenuId === proj.id && (
                        <div
                          className="dropdown-menu"
                          style={{ right: 0, top: '100%', bottom: 'auto' }}
                          onClick={(e) => e.stopPropagation()}
                        >
                          <button
                            className="dropdown-item"
                            onClick={() => {
                              setOpenMenuId(null);
                              api.openFolder(proj.id).catch(() => { });
                            }}
                          >
                            <FolderOpen size={13} />
                            <span>Open Folder</span>
                          </button>
                          <div className="dropdown-divider" />
                          <button
                            className="dropdown-item danger"
                            onClick={() => {
                              setOpenMenuId(null);
                              handleDeleteProject(proj);
                            }}
                          >
                            <Trash2 size={13} />
                            <span>Delete Project</span>
                          </button>
                        </div>
                      )}
                    </div>
                  </div>

                  {isActive ? (
                    <div className="project-meta" style={{ marginTop: 'auto' }}>
                      <span
                        style={{
                          fontSize: 12,
                          color: '#34d399',
                          fontWeight: 500,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                          display: 'flex',
                          alignItems: 'center',
                          gap: 6,
                          maxWidth: '75%',
                        }}
                        title={job?.message || 'Clipping in progress...'}
                      >
                        <span
                          style={{
                            width: 6,
                            height: 6,
                            borderRadius: '50%',
                            background: '#34d399',
                            boxShadow: '0 0 6px #34d399',
                            flexShrink: 0,
                          }}
                        />
                        {job?.stage === 'queued' ? 'Queued' : job?.message || 'Clipping video...'}
                      </span>
                      <span className="badge badge-working" style={{ flexShrink: 0 }}>
                        Clipping
                      </span>
                    </div>
                  ) : (
                    <div className="project-meta" style={{ marginTop: 'auto' }}>
                      <span>
                        {proj.clips.length} clip{proj.clips.length === 1 ? '' : 's'}
                        {keptCount > 0 ? ` • ${keptCount} kept` : ''}
                      </span>
                      <span className={`badge badge-${proj.status}`}>{proj.status}</span>
                    </div>
                  )}

                  {proj.status === 'new' && (proj.source_path || proj.source_url) && (
                    <button
                      className="btn btn-sm btn-primary"
                      onClick={(e) => {
                        e.stopPropagation();
                        onRunProject(proj);
                      }}
                    >
                      <Play size={13} /> Make clips
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
