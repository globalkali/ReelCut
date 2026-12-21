from reelcut.selection.llm import (
    build_evaluation_prompt,
    format_candidate_block,
    hybrid_pick_and_enrich,
    transcript_hash,
)
from reelcut.models import Sentence, Word


def test_transcript_hash_is_deterministic():
    w1 = [Word("hello", 0.0, 0.5), Word("world", 0.5, 1.0)]
    w2 = [Word("hello", 0.0, 0.5), Word("world", 0.5, 1.0)]
    w3 = [Word("hello", 0.0, 0.5), Word("there", 0.5, 1.0)]

    assert transcript_hash(w1) == transcript_hash(w2)
    assert transcript_hash(w1) != transcript_hash(w3)


def test_format_candidate_block():
    sents = [
        Sentence((Word("First", 0.0, 0.5), Word("sentence.", 0.5, 1.0))),
        Sentence((Word("Second", 1.5, 2.0), Word("one.", 2.0, 2.5))),
    ]
    block = format_candidate_block(1, sents)
    assert "=== Candidate #1 ===" in block
    assert "[1] First sentence." in block
    assert "[2] Second one." in block
    assert "0.0" not in block  # no raw timestamps exposed


def test_build_evaluation_prompt_contains_criteria():
    prompt = build_evaluation_prompt(["=== Candidate #1 ===\n[1] Sample."])
    assert "hook" in prompt
    assert "standalone" in prompt
    assert "suggested_start" in prompt
    assert "title" in prompt
    assert "hashtags" in prompt


def test_hybrid_pick_falls_back_gracefully_without_key():
    # Generate 40 seconds of words
    words = []
    t = 0.0
    for i in range(80):
        words.append(Word(f"word{i}.", t, t + 0.4))
        t += 0.5

    picked, runners = hybrid_pick_and_enrich(
        words, count=2, min_len=10.0, max_len=20.0, gemini_key=None
    )
    assert len(picked) > 0
    assert all("score" in p for p in picked)
    assert all(p["ai_score"] is None for p in picked)


def test_hybrid_pick_tightens_boundaries_with_mock_ai(monkeypatch):
    import reelcut.selection.llm as llm_mod

    words = []
    t = 0.0
    # 3 sentences: s1 (0-10s), s2 (10-20s), s3 (20-30s)
    for i in range(15):
        words.append(Word(f"w{i}", t, t + 0.6))
        t += 0.66
    words.append(Word("done1.", t, t + 0.5))
    t += 1.0

    for i in range(15):
        words.append(Word(f"w{i}", t, t + 0.6))
        t += 0.66
    words.append(Word("done2.", t, t + 0.5))
    t += 1.0

    for i in range(15):
        words.append(Word(f"w{i}", t, t + 0.6))
        t += 0.66
    words.append(Word("done3.", t, t + 0.5))

    # Mock evaluate_with_gemini
    def mock_eval(candidate_data, api_key, **kwargs):
        # candidate_data: [(cid, sentences)]
        return {
            1: {
                "candidate_id": 1,
                "ai_score": 9.5,
                "reason": "Outstanding hook",
                "title": "Mastery in 20 Hours",
                "description": "How to learn anything fast.",
                "hashtags": ["#learn", "#fast"],
                "suggested_start": 2,
                "suggested_end": 3,
            }
        }

    monkeypatch.setattr(llm_mod, "evaluate_with_gemini", mock_eval)

    picked, _ = hybrid_pick_and_enrich(
        words, count=1, min_len=10.0, max_len=40.0, gemini_key="mock_key"
    )
    assert len(picked) == 1
    top = picked[0]
    assert top["ai_score"] == 9.5
    assert top["title"] == "Mastery in 20 Hours"
    assert top["reason"] == "Outstanding hook"
    assert top["hashtags"] == ["#learn", "#fast"]


def _long_transcript(n_sentences=60, words_per=12):
    """Many ~8s sentences, so a 20-60s window spans 3-7 sentences."""
    words, t = [], 0.0
    for s in range(n_sentences):
        for k in range(words_per):
            text = f"s{s}w{k}" + ("." if k == words_per - 1 else "")
            words.append(Word(text, t, t + 0.55))
            t += 0.65
        t += 0.6
    return words


def test_ai_candidates_are_non_overlapping_and_enough_for_count(monkeypatch):
    import reelcut.selection.llm as llm_mod

    seen = {}

    def mock_eval(candidate_data, api_key, **kwargs):
        seen["ids"] = [cid for cid, _ in candidate_data]
        seen["spans"] = [(sents[0].start, sents[-1].end) for _, sents in candidate_data]
        return {cid: {"ai_score": 5.0} for cid, _ in candidate_data}

    monkeypatch.setattr(llm_mod, "evaluate_with_gemini", mock_eval)
    picked, runners = hybrid_pick_and_enrich(
        _long_transcript(), count=7, min_len=20.0, max_len=60.0, gemini_key="k"
    )
    spans = sorted(seen["spans"])
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), "candidates overlap"
    assert len(picked) == 7


def test_ai_failure_falls_back_to_plain_heuristic_result(monkeypatch):
    import reelcut.selection.llm as llm_mod
    from reelcut.selection.picker import pick_with_candidates

    monkeypatch.setattr(llm_mod, "evaluate_with_gemini", lambda *a, **k: None)
    words = _long_transcript()
    picked, runners = hybrid_pick_and_enrich(words, count=7, gemini_key="k")
    plain, plain_runners = pick_with_candidates(words, count=7)
    assert [(p["start"], p["end"]) for p in picked] == [(c.start, c.end) for c in plain]
    assert len(runners) == len(plain_runners)


def test_cache_is_not_reused_for_different_candidate_lists(monkeypatch, tmp_path):
    import reelcut.selection.llm as llm_mod

    calls = []

    def mock_eval(candidate_data, api_key, **kwargs):
        calls.append(len(candidate_data))
        return {cid: {"ai_score": 7.0} for cid, _ in candidate_data}

    monkeypatch.setattr(llm_mod, "evaluate_with_gemini", mock_eval)
    cache = tmp_path / "analysis.json"
    words = _long_transcript()
    hybrid_pick_and_enrich(words, count=3, min_len=20, max_len=60, gemini_key="k", analysis_cache_file=cache)
    hybrid_pick_and_enrich(words, count=3, min_len=20, max_len=60, gemini_key="k", analysis_cache_file=cache)
    assert len(calls) == 1  # second run served from cache
    hybrid_pick_and_enrich(words, count=3, min_len=5, max_len=10, gemini_key="k", analysis_cache_file=cache)
    assert len(calls) == 2  # different lengths -> different candidates -> fresh call


def test_parse_evaluations_is_defensive():
    from reelcut.selection.llm import parse_evaluations

    text = """```json
    {"evaluations": [
      {"candidate_id": "2", "ai_score": "8.5", "hashtags": "growth, #money", "suggested_start": 2.0},
      {"candidate_id": 3, "ai_score": "high"},
      "junk"
    ]}
    ```"""
    out = parse_evaluations(text)
    assert list(out) == [2]
    assert out[2]["ai_score"] == 8.5
    assert out[2]["hashtags"] == ["#growth", "#money"]
    assert out[2]["suggested_start"] == 2
