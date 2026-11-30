import type { CaptionStyle, QualityReport } from '../types';

/** Small card badge: "✓ 7/7" or "⚠ 2 issues". */
export function QualityBadge({ report }: { report?: QualityReport | null }) {
  if (!report || !report.total) return null;
  const issues = report.total - report.passed;
  const failing = report.checks.filter((c) => !c.ok).map((c) => `• ${c.message}`);
  return (
    <span
      className={`clip-pill mono quality-badge ${issues ? 'warn' : 'ok'}`}
      title={issues ? failing.join('\n') : 'All quality checks passed'}
    >
      {issues ? `⚠ ${issues} issue${issues > 1 ? 's' : ''}` : `✓ ${report.passed}/${report.total}`}
    </span>
  );
}

function formatAt(t: number) {
  const m = Math.floor(t / 60);
  const s = (t % 60).toFixed(1).padStart(4, '0');
  return `${m}:${s}`;
}

/** Editor tab: every check with its result, a jump-to-time link and a Fix button where one exists. */
export function QualityPanel({
  report,
  onFix,
  onSeek,
}: {
  report?: QualityReport | null;
  onFix: (style: Partial<CaptionStyle>) => void;
  onSeek: (seconds: number) => void;
}) {
  if (!report) {
    return (
      <p className="muted" style={{ fontSize: 13 }}>
        This clip hasn't been checked yet. Render it once and the check runs automatically.
      </p>
    );
  }
  const issues = report.total - report.passed;
  return (
    <div className="quality-panel">
      <p className="quality-summary">
        {issues
          ? `${issues} of ${report.total} checks need attention.`
          : `All ${report.total} checks passed.`}
      </p>
      <ul className="quality-list">
        {report.checks.map((c) => (
          <li key={c.id} className={c.ok ? 'ok' : 'warn'}>
            <span className="quality-icon" aria-hidden>
              {c.ok ? '✓' : '⚠'}
            </span>
            <div className="quality-body">
              <strong>{c.label}</strong>
              <span>{c.message}</span>
              {!c.ok && (c.at !== undefined || c.fix?.style) && (
                <div className="quality-actions">
                  {c.at !== undefined && (
                    <button type="button" className="btn btn-sm" onClick={() => onSeek(c.at!)}>
                      Go to {formatAt(c.at)}
                    </button>
                  )}
                  {c.fix?.style && (
                    <button type="button" className="btn btn-sm btn-primary" onClick={() => onFix(c.fix!.style!)}>
                      Fix: move captions to the {String(c.fix.style.valign ?? 'new position')}
                    </button>
                  )}
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
