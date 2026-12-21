/** Client-side mirror of `reelcut/captions/ass.py` so the in-page preview matches FFmpeg closely. */

export interface TimedWord {
  index: number;
  rawText: string;
  text: string;
  start: number;
  end: number;
}

export interface TimedChunk {
  start: number;
  end: number;
  words: TimedWord[];
}

const CHUNK_END_RE = /[.?\,!]$/;
const HOLD_AFTER_LAST_WORD = 0.3;

export function cleanCaptionText(text: string): string {
  // Case is applied by CaptionLayer from the style's `uppercase` flag (as the renderers do).
  const cleaned = text.replace(/[{}\\\r\n]/g, '');
  return cleaned.replace(/[,.]+$/, '') || cleaned;
}

export function buildTimedChunks(
  words: [string, number, number][],
  maxWords = 3,
  maxChars = 18,
  gap = 0.4
): TimedChunk[] {
  const groups: TimedWord[][] = [];
  let current: TimedWord[] = [];

  words.forEach(([raw, start, end], idx) => {
    const trimmed = raw.trim();
    if (!trimmed) return;
    const item: TimedWord = {
      index: idx,
      rawText: trimmed,
      text: cleanCaptionText(trimmed),
      start,
      end,
    };

    if (current.length > 0) {
      const length =
        current.reduce((sum, w) => sum + w.rawText.length, 0) +
        current.length +
        item.rawText.length;
      const full = current.length >= maxWords || length > maxChars;
      const ended = CHUNK_END_RE.test(current[current.length - 1].rawText);
      const paused = item.start - current[current.length - 1].end > gap;
      if (full || ended || paused) {
        groups.push(current);
        current = [];
      }
    }
    current.push(item);
  });

  if (current.length > 0) groups.push(current);

  return groups.map((group, idx) => {
    let end = group[group.length - 1].end + HOLD_AFTER_LAST_WORD;
    if (idx + 1 < groups.length) {
      end = Math.min(end, groups[idx + 1][0].start);
    }
    end = Math.max(end, group[group.length - 1].end);
    return {
      start: group[0].start,
      end,
      words: group,
    };
  });
}
