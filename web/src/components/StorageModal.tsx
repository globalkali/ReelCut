import React, { useState } from 'react';
import { HardDrive, Loader2, Trash2, X } from 'lucide-react';
import { api, formatBytes } from '../api';
import type { StorageInfo } from '../types';

interface Props {
  storage: StorageInfo | null;
  onUpdated: () => void;
  onClose: () => void;
}

export const StorageModal: React.FC<Props> = ({ storage, onUpdated, onClose }) => {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const handleCleanup = async (includeBase: boolean) => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await api.cleanupStorage(undefined, includeBase);
      setNotice(`Freed ${formatBytes(res.freed_bytes)}.`);
      onUpdated();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteProject = async (id: string) => {
    if (!window.confirm(`Delete project "${id}" and all its clips from disk?`)) return;
    setBusy(true);
    setNotice(null);
    try {
      await api.deleteProject(id);
      setNotice(`Deleted "${id}".`);
      onUpdated();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const usedPct = storage ? Math.round((storage.used_bytes / Math.max(1, storage.total_bytes)) * 100) : 0;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <HardDrive size={17} /> Storage
          </h2>
          <button className="btn btn-icon" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          {storage && (
            <>
              <div>
                <div className="project-meta" style={{ marginBottom: 6 }}>
                  <span>
                    Drive <strong>{storage.drive}</strong> ({usedPct}% used)
                  </span>
                  <span className="mono" style={{ color: storage.low_space ? '#fbbf24' : 'var(--text)' }}>
                    {formatBytes(storage.free_bytes)} free
                  </span>
                </div>
                <div className="progress-track">
                  <div
                    className="progress-fill"
                    style={{
                      width: `${usedPct}%`,
                      background: storage.low_space ? '#f59e0b' : 'var(--accent)',
                    }}
                  />
                </div>
                <div className="project-meta" style={{ marginTop: 8 }}>
                  <span>All projects in clips/: {formatBytes(storage.clips_bytes)}</span>
                  <span>Temp work files: {formatBytes(storage.work_bytes)}</span>
                </div>
              </div>

              {notice && <div className="alert alert-warn">{notice}</div>}

              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {storage.projects.map((p) => (
                  <div key={p.id} className="candidate-row">
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div
                        style={{
                          fontWeight: 600,
                          whiteSpace: 'nowrap',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                        }}
                      >
                        {p.id}
                      </div>
                      <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        Total {formatBytes(p.size_bytes)}
                        {p.base_bytes > 0 ? ` • editable copies ${formatBytes(p.base_bytes)}` : ''}
                        {p.work_bytes > 0 ? ` • temp ${formatBytes(p.work_bytes)}` : ''}
                      </div>
                    </div>
                    <button
                      className="btn btn-sm btn-danger"
                      disabled={busy}
                      onClick={() => handleDeleteProject(p.id)}
                      title="Delete project folder"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>

        <div className="modal-footer">
          <button
            className="btn btn-sm"
            disabled={busy}
            onClick={() => handleCleanup(false)}
          >
            {busy ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />}
            Clean temp work files
          </button>
          <button className="btn" onClick={onClose}>
            Done
          </button>
        </div>
      </div>
    </div>
  );
};
