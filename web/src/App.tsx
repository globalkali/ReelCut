import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, HardDrive, Layers, Loader2, Scissors, Settings } from 'lucide-react';
import { api, formatBytes } from './api';
import { LibraryView } from './components/LibraryView';
import { NewVideoModal } from './components/NewVideoModal';
import { ProjectView } from './components/ProjectView';
import { SettingsModal } from './components/SettingsModal';
import { StorageModal } from './components/StorageModal';
import type { AppSettings, Project, StorageInfo } from './types';

export default function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [storage, setStorage] = useState<StorageInfo | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showNewModal, setShowNewModal] = useState(false);
  const [rerunProject, setRerunProject] = useState<Project | null>(null);
  const [showStorage, setShowStorage] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [settings, setSettings] = useState<AppSettings | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [projs, stor, sett] = await Promise.all([
        api.listProjects(),
        api.getStorage(),
        api.getSettings().catch(() => null),
      ]);
      setProjects(projs);
      setStorage(stor);
      if (sett) setSettings(sett);
    } catch {
      // keep existing state on transient error
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const activeJobsCount = projects.filter(
    (p) => p.status === 'working' || p.status === 'queued'
  ).length;

  // Poll library gently while any job is running so Library progress bars stay live.
  useEffect(() => {
    if (activeJobsCount === 0) return;
    const id = window.setInterval(refresh, 2500);
    return () => window.clearInterval(id);
  }, [activeJobsCount, refresh]);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <button
            className="brand"
            onClick={() => {
              setSelectedId(null);
              refresh();
            }}
          >
            <span className="brand-mark">
              <Scissors size={14} strokeWidth={2.5} />
            </span>
            REELCUT
          </button>

          <nav className="nav-links">
            <button
              className={`nav-btn ${selectedId === null ? 'active' : ''}`}
              onClick={() => {
                setSelectedId(null);
                refresh();
              }}
            >
              <Layers size={14} /> Library
            </button>
          </nav>
        </div>

        <div className="topbar-right">
          {activeJobsCount > 0 && (
            <button
              className="queue-pill"
              onClick={() => {
                const running = projects.find(
                  (p) => p.status === 'working' || p.status === 'queued'
                );
                if (running) setSelectedId(running.id);
              }}
            >
              <Loader2 size={13} className="spin" />
              {activeJobsCount} job{activeJobsCount === 1 ? '' : 's'} active
            </button>
          )}

          {storage && (
            <button
              className={`disk-pill ${storage.low_space ? 'low' : ''}`}
              onClick={() => setShowStorage(true)}
              title="Inspect storage and clean work files"
            >
              {storage.low_space ? <AlertTriangle size={14} /> : <HardDrive size={14} />}
              <span className="mono">
                Disk {formatBytes(storage.free_bytes)} free
              </span>
            </button>
          )}

          <button
            className="nav-btn"
            style={{
              position: 'relative',
              border: !settings?.has_deepgram && !settings?.has_elevenlabs && !settings?.has_groq ? '1px solid rgba(255, 75, 75, 0.4)' : undefined,
            }}
            onClick={() => setShowSettings(true)}
            title="Configure Cloud APIs & Settings"
          >
            <Settings size={14} />
            <span>Settings</span>
            {!settings?.has_deepgram && !settings?.has_elevenlabs && !settings?.has_groq && (
              <span
                style={{
                  fontSize: 10,
                  background: '#ff4b4b',
                  color: '#fff',
                  padding: '1px 5px',
                  borderRadius: 4,
                  fontWeight: 600,
                }}
              >
                API Key
              </span>
            )}
          </button>
        </div>
      </header>

      <main className="main-content">
        {selectedId ? (
          <ProjectView
            projectId={selectedId}
            onBack={() => {
              setSelectedId(null);
              refresh();
            }}
            onRerunModal={(proj) => setRerunProject(proj)}
            onProjectMutated={refresh}
          />
        ) : (
          <LibraryView
            projects={projects}
            loading={loading}
            onOpenProject={(id) => setSelectedId(id)}
            onNewVideo={() => setShowNewModal(true)}
            onRunProject={(proj) => setRerunProject(proj)}
            onProjectDeleted={refresh}
          />
        )}
      </main>

      {(showNewModal || rerunProject) && (
        <NewVideoModal
          storage={storage}
          existingProject={rerunProject}
          onCreatedOrStarted={async (id) => {
            setShowNewModal(false);
            setRerunProject(null);
            await refresh();
            setSelectedId(id);
          }}
          onClose={() => {
            setShowNewModal(false);
            setRerunProject(null);
          }}
        />
      )}

      {showStorage && (
        <StorageModal
          storage={storage}
          onUpdated={refresh}
          onClose={() => setShowStorage(false)}
        />
      )}

      {showSettings && (
        <SettingsModal
          onClose={() => setShowSettings(false)}
          onSaved={(s) => setSettings(s)}
        />
      )}
    </div>
  );
}
