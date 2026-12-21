"""Gemini-powered AI clip evaluation, scoring, boundary refinement, and social post kit generation."""

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable

import httpx

from reelcut.models import Clip, Sentence, Word
from reelcut.selection.picker import build_sentences

logger = logging.getLogger("reelcut.selection.llm")

DEFAULT_GEMINI_MODEL = "gemini-3.7-flash"
MAX_AI_CANDIDATES = 30
PROMPT_VERSION = "v2"  # bump when the prompt or parsing changes, to invalidate cached verdicts


def transcript_hash(words: list[Word]) -> str:
    """Deterministic hash of words text and timing for cache invalidation."""
    raw = "|".join(f"{w.text}:{w.start:.2f}-{w.end:.2f}" for w in words)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def format_candidate_block(candidate_id: int, sentences: list[Sentence]) -> str:
    """Format candidate sentences for LLM review without confusing raw timestamps."""
    lines = [f"=== Candidate #{candidate_id} ==="]
    for idx, s in enumerate(sentences, 1):
        lines.append(f"[{idx}] {s.text.strip()}")
    return "\n".join(lines)


def build_evaluation_prompt(candidate_blocks: list[str]) -> str:
    blocks_text = "\n\n".join(candidate_blocks)
    return f"""You are an elite short-form video editor for TikTok, YouTube Shorts, and Instagram Reels.
Your task is to analyze candidate video segments extracted from a podcast or video transcript.

Candidates:
{blocks_text}

For EACH candidate, score these viral attributes from 0 to 10:
- hook: Does sentence [1] grab attention immediately (provocative question, bold claim, shocking fact)?
- story: Does the clip tell a coherent, complete narrative or deliver an insight?
- emotion: Energy, excitement, drama, humor, or conviction.
- value: Actionable advice, deep takeaway, or memorable learning.
- curiosity: Does it create an open information loop that keeps viewers watching?
- standalone: Can someone with ZERO context understand this clip completely?
- ending: Does it conclude cleanly without leaving a thought dangling mid-air?

Compute an overall `ai_score` from 0.0 to 10.0 (weighted average emphasizing hook, story, and standalone).

Also:
- If the clip would be punchier by starting a sentence or two later, set `suggested_start` to that sentence number (default 1).
- If the clip rambles at the end, set `suggested_end` to the best ending sentence number (default: last sentence).
- Write a high-CTR, click-worthy `title` (under 60 chars, in the same language as transcript).
- Write a 1-sentence `description` for social captions.
- Suggest 3 to 5 relevant `hashtags`.
- Provide a 1-sentence `reason` explaining why this clip works or what makes it weak.

Return STRICT JSON matching this schema:
{{
  "evaluations": [
    {{
      "candidate_id": 1,
      "scores": {{
        "hook": 9,
        "story": 8,
        "emotion": 7,
        "value": 9,
        "curiosity": 8,
        "standalone": 9,
        "ending": 9
      }},
      "ai_score": 8.6,
      "suggested_start": 1,
      "suggested_end": 4,
      "reason": "Captivating hook challenging common wisdom with actionable advice.",
      "title": "Why Hard Work Alone Fails",
      "description": "The counterintuitive reason talent beats hustle unless you have leverage.",
      "hashtags": ["#success", "#mindset", "#productivity"]
    }}
  ]
}}"""


def evaluate_with_gemini(
    candidate_data: list[tuple[int, list[Sentence]]],
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
    timeout: float = 90.0,  # 30 candidates with titles is several thousand output tokens
) -> dict[int, dict[str, Any]] | None:
    """Call Gemini to evaluate candidate sentence blocks. Returns mapping of candidate_id -> result."""
    key = api_key.strip()
    if not key:
        return None

    blocks = [format_candidate_block(cid, sents) for cid, sents in candidate_data]
    prompt = build_evaluation_prompt(blocks)

    models_to_try = [model, "gemini-3.7-flash", "gemini-2.5-flash", "gemini-3.5-flash", "gemini-flash-latest"]
    # De-duplicate while preserving order
    seen = set()
    unique_models = []
    for m in models_to_try:
        if m and m not in seen:
            seen.add(m)
            unique_models.append(m)

    for candidate_model in unique_models:
        # Key goes in a header, not the URL, so it never appears in logged errors.
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate_model}:generateContent"
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(
                    url,
                    headers={"x-goog-api-key": key},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"response_mime_type": "application/json"},
                    },
                )
            if resp.status_code == 200:
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                out = parse_evaluations(text)
                if out:
                    return out
                logger.warning(f"Gemini {candidate_model} returned no usable evaluations")
            elif resp.status_code in (401, 403):
                logger.warning(f"Gemini rejected the API key (HTTP {resp.status_code})")
                return None  # other models will fail the same way
            else:
                logger.warning(
                    f"Gemini {candidate_model} returned {resp.status_code}: {resp.text[:120]}"
                )
        except Exception as exc:
            logger.warning(f"Gemini evaluation error with {candidate_model}: {type(exc).__name__}")

    return None


def _num(value: Any) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # drop NaN


def _int(value: Any) -> int | None:
    f = _num(value)
    return int(f) if f is not None and f == int(f) else None


def parse_evaluations(text: str) -> dict[int, dict[str, Any]]:
    """Parse Gemini's JSON reply into {candidate_id: cleaned evaluation}. Bad items are skipped."""
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        # Tolerate a fenced ```json block.
        m = re.search(r"\{.*\}", text or "", re.S)
        if not m:
            return {}
        try:
            parsed = json.loads(m.group(0))
        except ValueError:
            return {}
    items = parsed.get("evaluations", []) if isinstance(parsed, dict) else parsed
    if not isinstance(items, list):
        return {}

    out: dict[int, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        cid = _int(item.get("candidate_id"))
        score = _num(item.get("ai_score"))
        if cid is None or score is None:
            continue
        tags = item.get("hashtags") or []
        if isinstance(tags, str):
            tags = tags.replace(",", " ").split()
        tags = [
            t if t.startswith("#") else f"#{t}"
            for t in (str(x).strip() for x in tags if x)
            if t and t != "#"
        ][:5]
        out[cid] = {
            "candidate_id": cid,
            "ai_score": round(max(0.0, min(10.0, score)), 2),
            "scores": item.get("scores") if isinstance(item.get("scores"), dict) else {},
            "suggested_start": _int(item.get("suggested_start")),
            "suggested_end": _int(item.get("suggested_end")),
            "reason": str(item.get("reason") or "").strip() or None,
            "title": str(item.get("title") or "").strip()[:100] or None,
            "description": str(item.get("description") or "").strip() or None,
            "hashtags": tags,
        }
    return out


def hybrid_pick_and_enrich(
    words: list[Word],
    count: int = 7,
    min_len: float = 20.0,
    max_len: float = 60.0,
    gemini_key: str | None = None,
    analysis_cache_file: Path | None = None,
    on_event: Callable[[str, dict], None] | None = None,
    max_runner_ups: int = 15,
    energy=None,
) -> tuple[list[dict], list[dict]]:
    """Hybrid selection combining heuristic candidate generation with optional Gemini evaluation.

    Returns (picked_clips_dicts, runner_up_dicts).
    Each dict contains: start, end, score, text, ai_score, reason, title, description, hashtags.
    """
    sentences = build_sentences(words)
    if not sentences:
        return [], []

    # 1. Candidate windows from the heuristic engine. The raw list is dominated by
    #    near-duplicate sliding windows over the same few moments, so take the best
    #    NON-OVERLAPPING windows; otherwise 30 candidates can cover only 3-4 regions
    #    and the final pick returns fewer clips than asked for.
    from reelcut.selection.picker import _collect_candidates, MAX_INTERNAL_GAP, pick_with_candidates

    target = (min_len + max_len) / 2.0
    raw_candidates = _collect_candidates(sentences, min_len, max_len, target, MAX_INTERNAL_GAP, energy)
    if not raw_candidates:
        raw_candidates = _collect_candidates(sentences, min_len, max_len, target, None, energy)

    raw_candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
    pool_size = max(MAX_AI_CANDIDATES, count + max_runner_ups)
    top_candidates: list[tuple[float, int, int]] = []
    for cand in raw_candidates:
        _, ci, cj = cand
        if all(cj < ti or ci > tj for _, ti, tj in top_candidates):
            top_candidates.append(cand)
            if len(top_candidates) >= pool_size:
                break
    ai_candidates = top_candidates[:MAX_AI_CANDIDATES]

    # The cache is only valid for the same transcript AND the same candidate list
    # (ids are positions in this list; different lengths/counts give different lists).
    t_hash = transcript_hash(words)
    c_sig = hashlib.sha256(
        (PROMPT_VERSION + "|" + ";".join(f"{i}-{j}" for _, i, j in ai_candidates)).encode()
    ).hexdigest()[:16]

    # 2. Check cached analysis
    ai_evaluations: dict[int, dict[str, Any]] | None = None
    cached_data: dict[str, Any] = {}
    if analysis_cache_file and analysis_cache_file.is_file():
        try:
            cached_data = json.loads(analysis_cache_file.read_text(encoding="utf-8"))
            llm_cache = cached_data.get("llm") or {}
            if (
                cached_data.get("transcript_hash") == t_hash
                and llm_cache.get("candidates_sig") == c_sig
            ):
                ai_evaluations = {int(k): v for k, v in llm_cache.get("evaluations", {}).items()}
                if on_event:
                    on_event("ai_analysis_cached", {"count": len(ai_evaluations)})
        except Exception:
            cached_data, ai_evaluations = {}, None

    # 3. Call Gemini if key provided and no cache
    if ai_evaluations is None and gemini_key and ai_candidates:
        if on_event:
            on_event("ai_evaluating_start", {"candidate_count": len(ai_candidates)})
        blocks_payload = [
            (idx + 1, sentences[i : j + 1]) for idx, (_, i, j) in enumerate(ai_candidates)
        ]
        ai_evaluations = evaluate_with_gemini(blocks_payload, gemini_key)
        if ai_evaluations and analysis_cache_file:
            try:
                # Merge, so other analysis sections (speakers, cuts, ...) are kept.
                if cached_data.get("transcript_hash") != t_hash:
                    cached_data = {}
                cached_data.update({
                    "version": 1,
                    "transcript_hash": t_hash,
                    "llm": {"candidates_sig": c_sig, "evaluations": ai_evaluations},
                })
                analysis_cache_file.parent.mkdir(parents=True, exist_ok=True)
                tmp = analysis_cache_file.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(cached_data, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.replace(analysis_cache_file)
            except Exception:
                pass
        if on_event:
            status_text = "AI ranking complete" if ai_evaluations else "AI ranking skipped (fallback to heuristics)"
            on_event("ai_evaluating_done", {"success": bool(ai_evaluations), "note": status_text})

    # No AI result: behave exactly like the plain heuristic picker.
    if not ai_evaluations:
        picked, runners = pick_with_candidates(
            words, count=count, min_len=min_len, max_len=max_len, max_candidates=max_runner_ups,
            energy=energy,
        )

        def _plain(c: Clip) -> dict:
            return {
                "start": c.start, "end": c.end, "score": c.score, "text": c.text,
                "heuristic_score": c.score, "ai_score": None, "reason": None,
                "title": None, "description": None, "hashtags": [],
            }

        return [_plain(c) for c in picked], [_plain(c) for c in runners]

    # 4. Score each candidate (Hybrid score = 0.6 * AI + 0.4 * Heuristic)
    max_h_score = max((c[0] for c in top_candidates), default=1.0)
    min_h_score = min((c[0] for c in top_candidates), default=0.0)
    h_span = max(1e-4, max_h_score - min_h_score)
    ai_values = [float(v["ai_score"]) for v in ai_evaluations.values() if v.get("ai_score") is not None]
    neutral_ai = sum(ai_values) / len(ai_values) if ai_values else 5.0

    scored_pool: list[dict] = []
    for idx, (h_score, i, j) in enumerate(top_candidates):
        cid = idx + 1
        ai_info = ai_evaluations.get(cid) if ai_evaluations else None

        # Tighter edges suggested by LLM if valid
        cur_i, cur_j = i, j
        if ai_info:
            s_start = ai_info.get("suggested_start")
            s_end = ai_info.get("suggested_end")
            total_sents = (j - i + 1)
            if isinstance(s_start, int) and 1 <= s_start <= total_sents:
                suggested_i = i + (s_start - 1)
            else:
                suggested_i = i
            if isinstance(s_end, int) and 1 <= s_end <= total_sents and s_end >= (s_start or 1):
                suggested_j = i + (s_end - 1)
            else:
                suggested_j = j

            new_dur = sentences[suggested_j].end - sentences[suggested_i].start
            if min_len * 0.8 <= new_dur <= max_len * 1.1:
                cur_i, cur_j = suggested_i, suggested_j

        clip_start = sentences[cur_i].start
        clip_end = sentences[cur_j].end
        clip_text = " ".join(s.text for s in sentences[cur_i : cur_j + 1])

        # Normalize heuristic score to [0, 10]
        norm_h = ((h_score - min_h_score) / h_span) * 10.0
        if ai_info and ai_info.get("ai_score") is not None:
            ai_score = float(ai_info["ai_score"])
            final_score = round(0.6 * ai_score + 0.4 * norm_h, 2)
        else:
            # Not reviewed by the AI (beyond the first 30, or missing from the reply):
            # treat as an average AI verdict so it can't outrank reviewed clips on
            # heuristics alone.
            ai_score = None
            final_score = round(0.6 * neutral_ai + 0.4 * norm_h, 2)

        scored_pool.append({
            "start": clip_start,
            "end": clip_end,
            "i": cur_i,
            "j": cur_j,
            "score": final_score,
            "heuristic_score": round(h_score, 2),
            "ai_score": ai_score,
            "reason": ai_info.get("reason") if ai_info else None,
            "title": ai_info.get("title") if ai_info else None,
            "description": ai_info.get("description") if ai_info else None,
            "hashtags": ai_info.get("hashtags") if ai_info else [],
            "text": clip_text,
        })

    # Sort descending by composite score
    scored_pool.sort(key=lambda x: -x["score"])

    # Greedily take non-overlapping clips
    taken: list[dict] = []
    runners: list[dict] = []
    for item in scored_pool:
        i, j = item["i"], item["j"]
        if len(taken) < count:
            if all(j < ti["i"] or i > ti["j"] for ti in taken):
                taken.append(item)
        elif len(runners) < max_runner_ups:
            if all(j < ti["i"] or i > ti["j"] for ti in taken) and all(
                j < ri["i"] or i > ri["j"] for ri in runners
            ):
                runners.append(item)

    taken.sort(key=lambda x: x["start"])
    return taken, runners
