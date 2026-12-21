export type Layout = 'auto' | 'smart' | 'split' | 'crop' | 'blur';

/** Name, short description, for every framing layout (pickers in New video and the editor). */
export const LAYOUT_OPTIONS: [Layout, string, string][] = [
  ['auto', 'Auto', 'Smart or split screen, chosen per clip'],
  ['smart', 'Smart track', 'Follows whoever is talking, per shot'],
  ['split', 'Split screen', 'Two speakers stacked top and bottom'],
  ['crop', 'Centre crop', 'Fixed middle crop'],
  ['blur', 'Whole picture', 'Full frame over blurred copy'],
];

export type PunchIn = 'off' | 'subtle' | 'strong';

export const PUNCH_IN_OPTIONS: [PunchIn, string][] = [
  ['off', 'Off'],
  ['subtle', 'Subtle (8% zoom)'],
  ['strong', 'Strong (15% zoom)'],
];

export const LAYOUT_LABELS: Record<string, string> = Object.fromEntries(
  LAYOUT_OPTIONS.map(([key, title]) => [key, title]),
);

export interface ProjectSettings {
  clips: number;
  min: number;
  max: number;
  layout: Layout;
  punch_in?: PunchIn;
  model: 'tiny' | 'base' | 'small' | 'medium';
  language: string | null;
  tighten: boolean;
  renderer: 'auto' | 'ffmpeg' | 'remotion';
  font: string;
  highlight: string;
  font_size?: number;
  music?: string; // 'none' | 'auto' | a file name in the music folder
  sfx?: boolean;
}

export interface CaptionStyle {
  name?: string;
  font: string;
  highlight: string;
  color1?: string;
  font_size: number;
  highlight_type?: 'color' | 'box' | 'glow' | 'underline' | 'scale' | 'none';
  box_color?: string;
  uppercase?: boolean;
  position?: 'bottom' | 'middle' | 'top';
  offset?: number;
  align?: 'left' | 'center' | 'right';
  valign?: 'top' | 'middle' | 'bottom';
  pos_x?: number;
  pos_y?: number;
  lines?: number;
  characters?: number;
  auto_rotation?: boolean;
  words_per_caption?: number;
  shadow?: 'none' | 'soft' | 'hard' | 'glow';
  bg_box?: boolean;
  italic?: boolean;
}

export interface QualityCheck {
  id: string;
  label: string;
  ok: boolean;
  message: string;
  /** Seconds into the clip where the problem is. */
  at?: number;
  /** A change that fixes it (currently caption position). */
  fix?: { style?: Partial<CaptionStyle> };
}

export interface QualityReport {
  passed: number;
  total: number;
  checks: QualityCheck[];
}

export interface ClipItem {
  id: number;
  file: string;
  base_file: string | null;
  thumbnail: string | null;
  start: number;
  end: number;
  duration: number;
  score: number;
  text: string;
  words: [string, number, number][];
  tightened: boolean;
  layout: string;
  /** What the framing actually used (auto resolves to smart or split). */
  layout_used?: string;
  punch_in?: PunchIn;
  music?: string;
  sfx?: boolean;
  orientation?: '9:16' | '1:1' | '4:5' | '16:9';
  style: CaptionStyle;
  status: 'new' | 'kept' | 'rejected';
  title: string;
  description: string;
  hashtags: string[];
  ai_score?: number | null;
  reason?: string | null;
  quality?: QualityReport | null;
  planned_day: string | null;
  posted: boolean;
  rendered_at?: number | null;
}

export interface TranscriptResponse {
  language: string | null;
  words: [string, number, number][];
}

export interface CandidateItem {
  start: number;
  end: number;
  duration: number;
  score: number;
  text: string;
  ai_score?: number | null;
  reason?: string | null;
  title?: string | null;
  description?: string | null;
  hashtags?: string[];
}

export interface JobInfo {
  id: string;
  project_id: string;
  status: 'queued' | 'running' | 'done' | 'cancelled' | 'error';
  stage: string;
  percent: number;
  message: string;
  elapsed: number;
  error: string | null;
  clip_index: number;
  clip_total: number;
  logs: string[];
}

export interface LinkInfo {
  url: string;
  title: string;
  duration: number;
  size_bytes: number | null;
  uploader: string | null;
}

export interface Project {
  id: string;
  name: string;
  source_path: string | null;
  /** Video link for a project that downloads its video (yt-dlp). */
  source_url?: string | null;
  duration: number;
  status: 'new' | 'queued' | 'working' | 'ready' | 'error';
  created_at: string;
  updated_at: string;
  settings: ProjectSettings;
  thumbnail: string | null;
  language: string | null;
  word_count: number;
  error: string | null;
  clips: ClipItem[];
  candidates: CandidateItem[];
  size_bytes?: number;
  active_job?: JobInfo | null;
}

export interface BrowseEntry {
  name: string;
  path: string;
  kind: 'drive' | 'dir' | 'video';
  size_bytes: number;
}

export interface BrowseResponse {
  current: string;
  parent: string | null;
  entries: BrowseEntry[];
}

export interface StorageProject {
  id: string;
  size_bytes: number;
  work_bytes: number;
  base_bytes: number;
}

export interface StorageInfo {
  drive: string;
  free_bytes: number;
  total_bytes: number;
  used_bytes: number;
  clips_bytes: number;
  work_bytes: number;
  low_space: boolean;
  projects: StorageProject[];
}

export const DEFAULT_SETTINGS: ProjectSettings = {
  clips: 7,
  min: 20,
  max: 60,
  layout: 'auto',
  punch_in: 'off',
  model: 'base',
  language: null,
  tighten: true,
  renderer: 'auto',
  font: 'Arial Black',
  highlight: 'FFE500',
  font_size: 88,
  music: 'none',
  sfx: false,
};

export type TranscriptionProvider = 'deepgram' | 'elevenlabs' | 'groq';

export interface AppSettings {
  transcription_provider: TranscriptionProvider;
  has_deepgram: boolean;
  deepgram_masked: string;
  has_elevenlabs: boolean;
  elevenlabs_masked: string;
  has_groq: boolean;
  groq_masked: string;
  has_gemini: boolean;
  gemini_masked: string;
  deepgram_model: string;
  elevenlabs_model: string;
  groq_model: string;
}

export interface SettingsUpdatePayload {
  transcription_provider?: TranscriptionProvider;
  deepgram_api_key?: string;
  elevenlabs_api_key?: string;
  groq_api_key?: string;
  gemini_api_key?: string;
  deepgram_model?: string;
  elevenlabs_model?: string;
  groq_model?: string;
}

export interface DetectKeyResponse {
  provider: TranscriptionProvider | null;
  ok: boolean;
  message: string;
}

export interface TestKeyResponse {
  ok: boolean;
  message: string;
}
