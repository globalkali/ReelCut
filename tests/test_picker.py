from reelcut.models import Word
from reelcut.selection.picker import build_sentences, pick_clips, pick_with_candidates


def talk(sentences, start=0.0, word_len=0.4, pause=0.0):
    """Turn a list of sentence strings into evenly timed words.

    Each word lasts `word_len`; `pause` seconds are inserted after each sentence.
    """
    words, t = [], start
    for sentence in sentences:
        for token in sentence.split():
            words.append(Word(token, t, t + word_len))
            t += word_len
        t += pause
    return words


PLAIN = "this is a plain sentence about nothing much at all."  # 10 words = 4 s


def test_sentences_split_on_punctuation():
    words = talk(["one two three.", "four five?", "six!"])
    assert [s.text for s in build_sentences(words)] == ["one two three.", "four five?", "six!"]


def test_sentences_split_on_pause():
    words = [Word("one", 0.0, 0.4), Word("two", 0.4, 0.8), Word("three", 2.0, 2.4)]
    assert [s.text for s in build_sentences(words)] == ["one two", "three"]


def test_clips_within_length_bounds():
    words = talk([PLAIN] * 60)  # 240 s
    clips = pick_clips(words, count=3, min_len=20, max_len=60)
    assert len(clips) == 3
    for c in clips:
        assert 20 <= c.duration <= 60


def test_clips_do_not_overlap():
    words = talk([PLAIN] * 60)
    clips = pick_clips(words, count=4, min_len=20, max_len=40)
    for a, b in zip(clips, clips[1:]):
        assert a.end <= b.start


def test_clips_returned_in_time_order():
    words = talk([PLAIN] * 60)
    clips = pick_clips(words, count=4, min_len=20, max_len=40)
    assert [c.start for c in clips] == sorted(c.start for c in clips)


def test_question_hook_beats_plain_window():
    # 40 plain sentences, with one question placed at sentence 20 (t = 80 s).
    sentences = [PLAIN] * 40
    sentences[20] = "why does nobody ever talk about this simple thing?"
    words = talk(sentences)
    clips = pick_clips(words, count=1, min_len=20, max_len=30)
    assert len(clips) == 1
    assert clips[0].text.startswith("why does nobody")


def test_conjunction_start_is_penalised():
    sentences = ["and this is a weak way to open a short clip."] * 40
    sentences[20] = "this is a strong way to open a short clip."
    words = talk(sentences)
    clips = pick_clips(words, count=1, min_len=20, max_len=30)
    assert clips[0].text.startswith("this is a strong")


def test_clip_does_not_end_on_a_dangling_question():
    # Sentence 6 is a question that sets up what follows. A clip of sentences
    # 0-6 would end on it; the clip should stop a sentence earlier or go past it.
    sentences = [PLAIN] * 12
    sentences[6] = "so what should you really do about it instead?"
    words = talk(sentences)
    clips = pick_clips(words, count=1, min_len=20, max_len=30)
    assert not clips[0].text.endswith("?")


def test_clip_edges_prefer_the_long_pause_between_topics():
    # 12 sentences with a 0.8 s breath after each, except a 2 s topic change
    # after sentence 4. A clip should begin or end at that topic change (or at
    # the ends of the video), not in the middle of a topic.
    words, t = [], 0.0
    bounds = []
    for n in range(12):
        start = t
        for token in PLAIN.split():
            words.append(Word(token, t, t + 0.4))
            t += 0.4
        bounds.append((start, t))
        t += 2.0 if n == 4 else 0.8
    topic_starts = {bounds[0][0], bounds[5][0]}
    topic_ends = {bounds[4][1], bounds[11][1]}

    clip = pick_clips(words, count=1, min_len=20, max_len=40)[0]
    assert clip.start in topic_starts
    assert clip.end in topic_ends


def test_short_transcript_returns_fewer_clips():
    words = talk([PLAIN, PLAIN])  # 8 s
    assert pick_clips(words, count=3, min_len=20, max_len=60) == []


def test_asks_for_more_than_fit_returns_what_fits():
    words = talk([PLAIN] * 12)  # 48 s
    clips = pick_clips(words, count=7, min_len=20, max_len=30)
    assert 1 <= len(clips) <= 2


def test_empty_words_returns_empty():
    assert pick_clips([], count=3) == []


def test_sentence_longer_than_max_is_skipped():
    # One 100 s run-on with no punctuation or pauses, then normal speech.
    run_on = " ".join(["word"] * 250)
    words = talk([run_on + "."] + [PLAIN] * 10)
    clips = pick_clips(words, count=2, min_len=20, max_len=40)
    assert clips, "the normal speech after the run-on should still be clipped"
    for c in clips:
        assert c.start >= 100.0


def test_clip_does_not_stitch_across_long_dead_gap():
    # Two separate 24 s scenes separated by a 10 s silent/music gap.
    scene_a = talk([PLAIN] * 6, start=0.0)
    scene_b = talk([PLAIN] * 6, start=34.0)
    clips = pick_clips(scene_a + scene_b, count=2, min_len=20, max_len=45)
    assert len(clips) == 2
    for c in clips:
        assert not (c.start < 24.0 and c.end > 34.0)


def test_pick_with_candidates_returns_non_overlapping_runner_ups():
    words = talk([PLAIN] * 60)  # 240 s
    picked, runners = pick_with_candidates(words, count=2, min_len=20, max_len=35, max_candidates=5)
    assert len(picked) == 2
    assert len(runners) >= 2
    for r in runners:
        for p in picked:
            assert r.end <= p.start or r.start >= p.end
    assert [r.score for r in runners] == sorted((r.score for r in runners), reverse=True)
