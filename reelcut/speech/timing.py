"""Turn WhisperX segments into a flat word list where every word has a time.

WhisperX leaves `start`/`end` off words it cannot align (digits, symbols), and
when no alignment model exists for a language a segment has no words at all.
"""

import re

from reelcut.models import Word

MAX_REPEAT_RUN = 4       # 4+ identical consecutive words = Whisper hallucination loop
MAX_WORD_DURATION = 2.5  # single word stretched over silence/music
CLAMPED_WORD_DURATION = 1.5


def _norm_token(text: str) -> str:
    cleaned = re.sub(r"[^\w']", "", text.lower())
    return cleaned or text.lower()


def clean_words(
    words: list[Word],
    max_repeat: int = MAX_REPEAT_RUN,
    max_word_duration: float = MAX_WORD_DURATION,
) -> list[Word]:
    """Remove Whisper repetition hallucinations and clamp stretched word times."""
    if not words:
        return []

    # 1. Drop 1-word repetition loops (e.g. "Hey," x 85, "No," x 74).
    filtered: list[Word] = []
    i = 0
    while i < len(words):
        token = _norm_token(words[i].text)
        j = i + 1
        while j < len(words) and _norm_token(words[j].text) == token:
            j += 1
        if j - i < max_repeat:
            filtered.extend(words[i:j])
        i = j

    # 2. Drop 2-word repetition loops (e.g. "thank you" x 4+).
    deduped: list[Word] = []
    i = 0
    while i < len(filtered):
        if i + 1 < len(filtered):
            pair = (_norm_token(filtered[i].text), _norm_token(filtered[i + 1].text))
            reps = 1
            while (
                i + (reps + 1) * 2 <= len(filtered)
                and (
                    _norm_token(filtered[i + reps * 2].text),
                    _norm_token(filtered[i + reps * 2 + 1].text),
                )
                == pair
            ):
                reps += 1
            if reps >= max_repeat:
                i += reps * 2
                continue
        deduped.append(filtered[i])
        i += 1

    # 3. Clamp abnormally long single-word durations (e.g. aligned over silence).
    #    If the word is attached to the next word (gap_next < 0.4s) and does not
    #    end a sentence, its start drifted backward into leading silence; clamp start.
    #    Otherwise its end drifted forward into trailing silence; clamp end.
    out: list[Word] = []
    for idx, w in enumerate(deduped):
        if w.end - w.start > max_word_duration:
            next_w = deduped[idx + 1] if idx + 1 < len(deduped) else None
            attached_to_next = (
                next_w is not None
                and (next_w.start - w.end) < 0.4
                and not w.text.endswith((".", "?", "!"))
            )
            if attached_to_next:
                new_start = round(max(w.start, w.end - CLAMPED_WORD_DURATION), 3)
                out.append(Word(w.text, new_start, w.end, speaker=w.speaker))
            else:
                out.append(Word(w.text, w.start, round(w.start + CLAMPED_WORD_DURATION, 3), speaker=w.speaker))
        else:
            out.append(w)
    return out


def words_from_segments(segments: list[dict]) -> list[Word]:
    words: list[Word] = []
    for segment in segments:
        words.extend(_segment_words(segment))
    return clean_words(sorted(words, key=lambda w: w.start))


def words_in_range(words: list[Word], start: float, end: float) -> list[Word]:
    """Words that fall inside [start, end], re-timed so `start` becomes 0."""
    out = []
    for w in words:
        if w.end <= start or w.start >= end:
            continue
        out.append(Word(
            w.text,
            round(max(w.start, start) - start, 3),
            round(min(w.end, end) - start, 3),
            speaker=w.speaker,
        ))
    return out


def _segment_words(segment: dict) -> list[Word]:
    seg_start, seg_end = float(segment["start"]), float(segment["end"])
    raw = segment.get("words")
    if raw is None:
        raw = [{"word": token} for token in segment.get("text", "").split()]

    # (text, start | None, end | None), with empty words dropped
    items = [
        (w["word"].strip(), w.get("start"), w.get("end"))
        for w in raw
        if w.get("word", "").strip()
    ]

    out: list[Word] = []
    i = 0
    while i < len(items):
        text, start, end = items[i]
        if start is not None and end is not None:
            out.append(Word(text, float(start), max(float(start), float(end))))
            i += 1
            continue

        # A run of untimed words: spread it evenly across the gap around it.
        j = i
        while j < len(items) and (items[j][1] is None or items[j][2] is None):
            j += 1
        gap_start = out[-1].end if out else seg_start
        gap_end = float(items[j][1]) if j < len(items) else seg_end
        gap_end = max(gap_end, gap_start)
        step = (gap_end - gap_start) / (j - i)
        for k in range(i, j):
            n = k - i
            out.append(Word(items[k][0], gap_start + n * step, gap_start + (n + 1) * step))
        i = j
    return out
