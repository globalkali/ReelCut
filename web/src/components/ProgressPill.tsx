import React, { useMemo } from 'react';
import { Clock } from 'lucide-react';
import { formatDuration } from '../api';
import type { JobInfo } from '../types';

interface ProgressPillProps {
  job: JobInfo | { percent: number; elapsed: number; message?: string; status?: string };
  onCancel?: () => void;
  onClick?: () => void;
  showCancel?: boolean;
}

export function ProgressPill({ job, onCancel, onClick, showCancel = false }: ProgressPillProps) {
  const percent = Math.max(0, Math.min(100, job.percent || 0));

  const etaText = useMemo(() => {
    if (percent < 5 || !job.elapsed || job.elapsed <= 1) {
      return 'calculating...';
    }
    const elapsed = job.elapsed;
    const totalEst = elapsed / (percent / 100);
    const rem = Math.max(0, totalEst - elapsed);

    if (rem < 60) {
      return `${Math.max(1, Math.round(rem))}s`;
    }
    const mins = Math.ceil(rem / 60);
    if (mins < 60) {
      return `${mins}m`;
    }
    const hrs = Math.floor(mins / 60);
    const remMins = mins % 60;
    return `${hrs}h ${remMins}m`;
  }, [percent, job.elapsed]);

  return (
    <div
      className="progress-pill-container"
      onClick={onClick}
      title={`${job.message || 'Processing video'} • Elapsed: ${formatDuration(job.elapsed || 0)}`}
      style={{
        position: 'relative',
        display: 'inline-flex',
        alignItems: 'center',
        background: '#0c1510',
        border: '1.5px solid #10b981',
        boxShadow: '0 0 12px rgba(16, 185, 129, 0.25), inset 0 1px 0 rgba(255, 255, 255, 0.05)',
        borderRadius: 8,
        height: 34,
        padding: '0 12px',
        overflow: 'hidden',
        cursor: onClick ? 'pointer' : 'default',
        userSelect: 'none',
        gap: 8,
      }}
    >
      {/* Dynamic progress fill bar matching reference image 1 */}
      <div
        className="progress-pill-fill"
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          bottom: 0,
          width: `${percent}%`,
          background: 'rgba(16, 185, 129, 0.22)',
          borderTop: '2px solid #34d399',
          boxShadow: 'inset 0 1px 0 rgba(52, 211, 153, 0.8), 0 0 8px rgba(52, 211, 153, 0.5)',
          transition: 'width 0.35s ease-out',
          pointerEvents: 'none',
        }}
      />

      {/* Clock icon in bright emerald/mint green */}
      <Clock size={16} strokeWidth={2.2} style={{ color: '#34d399', flexShrink: 0, zIndex: 1 }} />

      {/* Percentage and ETA label */}
      <span
        style={{
          color: '#34d399',
          fontWeight: 600,
          fontSize: 13.5,
          letterSpacing: '-0.01em',
          whiteSpace: 'nowrap',
          zIndex: 1,
        }}
      >
        {Math.round(percent)}% (ETA {etaText})
      </span>

      {showCancel && onCancel && (
        <button
          type="button"
          className="btn btn-sm btn-danger"
          style={{
            zIndex: 2,
            padding: '2px 8px',
            height: 22,
            fontSize: 11,
            marginLeft: 4,
          }}
          onClick={(e) => {
            e.stopPropagation();
            onCancel();
          }}
        >
          Cancel
        </button>
      )}
    </div>
  );
}
