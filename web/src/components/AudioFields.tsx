import React, { useCallback, useEffect, useState } from 'react';
import { FolderOpen, Music, RefreshCw } from 'lucide-react';
import { api } from '../api';

interface Props {
  music: string;
  sfx: boolean;
  onMusic: (value: string) => void;
  onSfx: (value: boolean) => void;
}

/** Background music + sound effects controls, shared by the New video screen and the clip editor. */
export const AudioFields: React.FC<Props> = ({ music, sfx, onMusic, onSfx }) => {
  const [tracks, setTracks] = useState<string[]>([]);
  const [folder, setFolder] = useState('');
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .getMusic()
      .then((r) => {
        setTracks(r.tracks);
        setFolder(r.folder);
        setError(null);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  useEffect(load, [load]);

  const missing = music !== 'none' && music !== 'auto' && music && !tracks.includes(music);

  return (
    <>
      <div className="field">
        <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <Music size={15} style={{ color: 'var(--accent)' }} /> Background music
        </label>
        <div className="input-with-btn">
          <select className="select" value={music || 'none'} onChange={(e) => onMusic(e.target.value)}>
            <option value="none">None</option>
            <option value="auto" disabled={tracks.length === 0}>
              Auto: a different track per clip
            </option>
            {tracks.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
            {missing && <option value={music}>{music} (missing)</option>}
          </select>
          <button type="button" className="btn btn-icon" title="Reload the track list" onClick={load}>
            <RefreshCw size={14} />
          </button>
          <button
            type="button"
            className="btn"
            title={folder}
            onClick={() => api.openMusicFolder().then(load).catch(() => undefined)}
          >
            <FolderOpen size={15} />
            Music folder
          </button>
        </div>
        <span className="muted" style={{ fontSize: 12 }}>
          {error
            ? `Couldn't load the music list: ${error}`
            : tracks.length === 0
            ? 'No tracks yet. Put .mp3 or .wav files in the music folder, then reload.'
            : 'Mixed quietly and turned down further while someone is talking.'}
        </span>
      </div>

      <label className="checkbox-row">
        <input type="checkbox" checked={sfx} onChange={(e) => onSfx(e.target.checked)} />
        <span>Sound effects: a whoosh on punch-in zooms, a soft pop on emphasis moments</span>
      </label>
    </>
  );
};
