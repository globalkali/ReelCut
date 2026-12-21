import type {
  AppSettings,
  BrowseResponse,
  ClipItem,
  JobInfo,
  LinkInfo,
  Project,
  ProjectSettings,
  SettingsUpdatePayload,
  StorageInfo,
  DetectKeyResponse,
  TestKeyResponse,
  TranscriptResponse,
} from './types';

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // ignore non-json error bodies
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  listProjects: () => request<Project[]>('/api/projects'),
  getProject: (id: string) => request<Project>(`/api/projects/${encodeURIComponent(id)}`),
  createProject: (payload: {
    source_path: string;
    name?: string;
    settings?: Partial<ProjectSettings>;
    auto_start?: boolean;
  }) =>
    request<Project>('/api/projects', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  linkInfo: (url: string) =>
    request<LinkInfo>('/api/link-info', { method: 'POST', body: JSON.stringify({ url }) }),
  createProjectFromLink: (url: string, settings: Partial<ProjectSettings>, autoStart: boolean) =>
    request<Project>('/api/projects/from-link', {
      method: 'POST',
      body: JSON.stringify({ url, settings, auto_start: autoStart }),
    }),
  uploadProject: (
    file: File,
    settings: Partial<ProjectSettings>,
    autoStart: boolean,
    onProgress?: (pct: number) => void
  ) =>
    new Promise<Project>((resolve, reject) => {
      const params = new URLSearchParams({
        filename: file.name,
        settings: JSON.stringify(settings),
        auto_start: autoStart ? 'true' : 'false',
      });
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `/api/projects/upload?${params.toString()}`);
      xhr.setRequestHeader('Content-Type', 'application/octet-stream');
      xhr.upload.onprogress = (evt) => {
        if (evt.lengthComputable && onProgress) {
          onProgress(Math.round((evt.loaded / evt.total) * 100));
        }
      };
      xhr.onload = () => {
        try {
          const data = JSON.parse(xhr.responseText || '{}');
          if (xhr.status >= 200 && xhr.status < 300) {
            resolve(data as Project);
          } else {
            reject(new Error(data?.detail || `Upload failed (${xhr.status})`));
          }
        } catch {
          reject(new Error(`Upload failed (${xhr.status})`));
        }
      };
      xhr.onerror = () => reject(new Error('Network error while uploading video'));
      xhr.send(file);
    }),
  deleteProject: (id: string) =>
    request<{ deleted: string }>(`/api/projects/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  runProject: (id: string, settings?: Partial<ProjectSettings>) =>
    request<JobInfo>(`/api/projects/${encodeURIComponent(id)}/run`, {
      method: 'POST',
      body: JSON.stringify({ settings: settings ?? null }),
    }),
  getMusic: () => request<{ folder: string; tracks: string[] }>('/api/music'),
  openMusicFolder: () =>
    request<{ opened: string }>('/api/music/open-folder', { method: 'POST' }),
  openFolder: (id: string) =>
    request<{ opened: string }>(`/api/projects/${encodeURIComponent(id)}/open-folder`, {
      method: 'POST',
    }),
  patchClip: (projectId: string, clipId: number, patch: Partial<ClipItem>) =>
    request<ClipItem>(
      `/api/projects/${encodeURIComponent(projectId)}/clips/${clipId}`,
      {
        method: 'PATCH',
        body: JSON.stringify(patch),
      }
    ),
  createClip: (
    projectId: string,
    payload: {
      start: number;
      end: number;
      text?: string;
      score?: number;
      layout?: string;
      tighten?: boolean;
      auto_render?: boolean;
    }
  ) =>
    request<{ clip: ClipItem; job: JobInfo | null }>(
      `/api/projects/${encodeURIComponent(projectId)}/clips`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),
  renderClip: (projectId: string, clipId: number, recut = false) =>
    request<JobInfo>(
      `/api/projects/${encodeURIComponent(projectId)}/clips/${clipId}/render`,
      {
        method: 'POST',
        body: JSON.stringify({ recut }),
      }
    ),
  deleteClip: (projectId: string, clipId: number) =>
    request<{ deleted: number }>(
      `/api/projects/${encodeURIComponent(projectId)}/clips/${clipId}`,
      { method: 'DELETE' }
    ),
  getTranscript: (projectId: string) =>
    request<TranscriptResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/transcript`
    ),
  listJobs: () => request<JobInfo[]>('/api/jobs'),
  cancelJob: (jobId: string) =>
    request<JobInfo>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: 'POST',
    }),
  browse: (path = '') =>
    request<BrowseResponse>(`/api/browse?path=${encodeURIComponent(path)}`),
  pickFile: (initialPath?: string) =>
    request<{ path: string | null }>('/api/pick-file', {
      method: 'POST',
      body: JSON.stringify({ initial_path: initialPath || null }),
    }),
  getStorage: () => request<StorageInfo>('/api/storage'),
  cleanupStorage: (projectId?: string, includeBase = false) =>
    request<{ freed_bytes: number; storage: StorageInfo }>('/api/storage/cleanup', {
      method: 'POST',
      body: JSON.stringify({ project_id: projectId ?? null, include_base: includeBase }),
    }),
  getSettings: () => request<AppSettings>('/api/settings'),
  saveSettings: (payload: SettingsUpdatePayload) =>
    request<AppSettings>('/api/settings', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  testKey: (provider: string, apiKey: string) =>
    request<TestKeyResponse>('/api/settings/test', {
      method: 'POST',
      body: JSON.stringify({ provider, api_key: apiKey }),
    }),
  /** Which company a transcription key belongs to (Deepgram, ElevenLabs or Groq), tested live. */
  detectKey: (apiKey: string) =>
    request<DetectKeyResponse>('/api/settings/detect-key', {
      method: 'POST',
      body: JSON.stringify({ api_key: apiKey }),
    }),
};

export function mediaUrl(projectId: string, relPath: string, version?: number | null): string {
  const encodedRel = relPath
    .split('/')
    .map((part) => encodeURIComponent(part))
    .join('/');
  const base = `/media/${encodeURIComponent(projectId)}/${encodedRel}`;
  return version ? `${base}?v=${version}` : base;
}

export function sourceVideoUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/source`;
}

export function downloadUrl(projectId: string, clipId: number): string {
  return `/api/projects/${encodeURIComponent(projectId)}/clips/${clipId}/download`;
}

export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0:00';
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m`;
  return `${m}:${String(s).padStart(2, '0')}`;
}

export function formatTimecode(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let val = bytes / 1024;
  let u = 0;
  while (val >= 1024 && u < units.length - 1) {
    val /= 1024;
    u++;
  }
  return `${val.toFixed(val >= 100 ? 0 : 1)} ${units[u]}`;
}
