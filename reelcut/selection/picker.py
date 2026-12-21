"""Pick the best non-overlapping clips from a transcript, using scoring rules."""

import re

from reelcut.models import Clip, Sentence, Word

SENTENCE_END = (".", "?", "!")
SENTENCE_GAP = 0.8      # a pause this long also ends a sentence
LONG_PAUSE = 1.5        # a pause this long is a fully clean edge (a topic change)

HOOK_PHRASES = (
    "the truth", "the secret", "nobody", "no one", "biggest mistake", "mistake",
    "here is", "here's", "how to", "the reason", "what if", "imagine",
    "stop doing", "never", "most people", "let me tell you", "the problem",
    "you need to", "you don't need", "you do not need", "real example",
)
WEAK_OPENERS = {"and", "but", "so", "because", "or", "which", "then"}

HOOK_QUESTION = 2.0
HOOK_PHRASE = 2.0
HOOK_NUMBER = 1.0
CLEAN_START = 1.5
WEAK_OPENER_PENALTY = 2.0
CLEAN_END_PUNCTUATION = 1.0
DANGLING_QUESTION_PENALTY = 1.5
CLEAN_END_PAUSE = 1.5
INTERNAL_GAP_SOFT = 1.5      # pauses inside a clip longer than this start losing score
INTERNAL_GAP_PENALTY = 1.2   # score lost per second of internal pause above soft limit
MAX_INTERNAL_GAP = 3.5       # do not stitch two scenes across a dead gap longer than this
MAX_WORDS_PER_SECOND = 3.5
EMPHASIS_PER_MARK = 0.5
MAX_EMPHASIS = 2.0


def build_sentences(words: list[Word], gap: float = SENTENCE_GAP) -> list[Sentence]:
    sentences: list[Sentence] = []
    current: list[Word] = []
    for word in words:
        if current and word.start - current[-1].end > gap:
            sentences.append(Sentence(tuple(current)))
            current = []
        current.append(word)
        if word.text.endswith(SENTENCE_END):
            sentences.append(Sentence(tuple(current)))
            current = []
    if current:
        sentences.append(Sentence(tuple(current)))
    return sentences


def _pause_credit(gap: float) -> float:
    """0 to 1: how much a pause of `gap` seconds counts as a clean edge.

    Graded rather than a cut-off, so the long pause between topics beats the
    short breath between sentences whatever the speaker's pace.
    """
    return min(max(gap, 0.0) / LONG_PAUSE, 1.0)


def score_window(sentences: list[Sentence], i: int, j: int, target: float, energy=None) -> float:
    """Score sentences i..j (inclusive) as one clip. Higher is better.

    `energy` is an optional `energy.EnergyProfile`: livelier-than-usual audio scores higher.
    """
    first, last = sentences[i], sentences[j]
    duration = last.end - first.start
    opening = first.text.lower()
    score = 0.0

    # Hook: does the clip open with something that makes people stay?
    if first.text.endswith("?"):
        score += HOOK_QUESTION
    if any(phrase in opening for phrase in HOOK_PHRASES):
        score += HOOK_PHRASE
    if re.search(r"\d", opening):
        score += HOOK_NUMBER

    # Clean start: begins after a pause, and not mid-thought.
    before = LONG_PAUSE if i == 0 else first.start - sentences[i - 1].end
    score += CLEAN_START * _pause_credit(before)
    if first.words[0].text.lower().strip(",.") in WEAK_OPENERS:
        score -= WEAK_OPENER_PENALTY

    # Clean end: finishes a sentence, then a pause.
    # A question at the very end sets up an answer the viewer never gets.
    if last.text.endswith("?"):
        score -= DANGLING_QUESTION_PENALTY
    elif last.text.endswith(SENTENCE_END):
        score += CLEAN_END_PUNCTUATION
    after = LONG_PAUSE if j == len(sentences) - 1 else sentences[j + 1].start - last.end
    score += CLEAN_END_PAUSE * _pause_credit(after)

    # Energy, emphasis, and internal continuity (penalise dead air inside the clip).
    window = sentences[i : j + 1]
    for a, b in zip(window, window[1:]):
        gap = b.start - a.end
        if gap > INTERNAL_GAP_SOFT:
            score -= (gap - INTERNAL_GAP_SOFT) * INTERNAL_GAP_PENALTY
    word_count = sum(len(s.words) for s in window)
    if duration > 0:
        score += min(word_count / duration, MAX_WORDS_PER_SECOND)
    marks = sum(s.text.count("?") + s.text.count("!") for s in window)
    score += min(marks * EMPHASIS_PER_MARK, MAX_EMPHASIS)
    if energy is not None:
        score += energy.bonus(first.start, last.end)

    # Prefer clips near the middle of the allowed length.
    score -= abs(duration - target) / target
    return score


def _collect_candidates(
    sentences: list[Sentence],
    min_len: float,
    max_len: float,
    target: float,
    max_gap: float | None,
    energy=None,
) -> list[tuple[float, int, int]]:
    candidates: list[tuple[float, int, int]] = []
    for i in range(len(sentences)):
        for j in range(i, len(sentences)):
            if j > i and max_gap is not None:
                if sentences[j].start - sentences[j - 1].end > max_gap:
                    break
            duration = sentences[j].end - sentences[i].start
            if duration > max_len:
                break
            if duration >= min_len:
                candidates.append((score_window(sentences, i, j, target, energy), i, j))
    return candidates


def pick_with_candidates(
    words: list[Word],
    count: int = 7,
    min_len: float = 20,
    max_len: float = 60,
    max_candidates: int = 15,
    max_gap: float | None = MAX_INTERNAL_GAP,
    energy=None,
) -> tuple[list[Clip], list[Clip]]:
    """Return `(picked, runner_ups)`:
    - `picked`: up to `count` best non-overlapping clips, sorted in time order.
    - `runner_ups`: up to `max_candidates` next-best non-overlapping moments that do
      not overlap any picked clip, sorted best score first.
    """
    sentences = build_sentences(words)
    target = (min_len + max_len) / 2

    candidates = _collect_candidates(sentences, min_len, max_len, target, max_gap, energy)
    if not candidates and max_gap is not None:
        # Sparse video where every stretch has long pauses: retry without the hard cap.
        candidates = _collect_candidates(sentences, min_len, max_len, target, None, energy)

    # Best first; earlier in the video wins ties so results are repeatable.
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))

    taken: list[tuple[float, int, int]] = []
    runners: list[tuple[float, int, int]] = []
    for score, i, j in candidates:
        if len(taken) < count:
            if all(j < ti or i > tj for _, ti, tj in taken):
                taken.append((score, i, j))
        elif len(runners) < max_candidates:
            if all(j < ti or i > tj for _, ti, tj in taken) and all(
                j < ri or i > rj for _, ri, rj in runners
            ):
                runners.append((score, i, j))
        else:
            break

    def _to_clip(entry: tuple[float, int, int]) -> Clip:
        score, i, j = entry
        return Clip(
            start=sentences[i].start,
            end=sentences[j].end,
            score=round(score, 3),
            text=" ".join(s.text for s in sentences[i : j + 1]),
        )

    picked = sorted((_to_clip(e) for e in taken), key=lambda c: c.start)
    runner_clips = [_to_clip(e) for e in runners]
    return picked, runner_clips


def pick_clips(
    words: list[Word],
    count: int = 7,
    min_len: float = 20,
    max_len: float = 60,
    max_gap: float | None = MAX_INTERNAL_GAP,
) -> list[Clip]:
    picked, _ = pick_with_candidates(
        words, count=count, min_len=min_len, max_len=max_len, max_candidates=0, max_gap=max_gap
    )
    return picked
