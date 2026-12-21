from reelcut.cli import _cache_key, _load_cached_transcript, _save_transcript
from reelcut.models import Word


def make_video(tmp_path):
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"not really a video")
    return video


def test_saved_transcript_is_reused_for_same_video_and_settings(tmp_path):
    video = make_video(tmp_path)
    cache = tmp_path / "transcript.json"
    words = [Word("héllo", 0.0, 0.5), Word("there", 0.5, 1.0)]
    _save_transcript(cache, _cache_key(video, "small", None), "en", words)
    assert _load_cached_transcript(cache, _cache_key(video, "small", None)) == ("en", words)


def test_saved_transcript_is_not_reused_for_another_model(tmp_path):
    video = make_video(tmp_path)
    cache = tmp_path / "transcript.json"
    _save_transcript(cache, _cache_key(video, "base", None), "en", [Word("a", 0.0, 0.5)])
    assert _load_cached_transcript(cache, _cache_key(video, "small", None)) is None


def test_saved_transcript_is_not_reused_for_another_language(tmp_path):
    video = make_video(tmp_path)
    cache = tmp_path / "transcript.json"
    _save_transcript(cache, _cache_key(video, "small", None), "en", [Word("a", 0.0, 0.5)])
    assert _load_cached_transcript(cache, _cache_key(video, "small", "hi")) is None


def test_saved_transcript_is_not_reused_when_the_video_changes(tmp_path):
    video = make_video(tmp_path)
    cache = tmp_path / "transcript.json"
    _save_transcript(cache, _cache_key(video, "small", None), "en", [Word("a", 0.0, 0.5)])
    video.write_bytes(b"a different, longer file")
    assert _load_cached_transcript(cache, _cache_key(video, "small", None)) is None


def test_damaged_cache_file_is_ignored(tmp_path):
    video = make_video(tmp_path)
    cache = tmp_path / "transcript.json"
    cache.write_text("{not json", encoding="utf-8")
    assert _load_cached_transcript(cache, _cache_key(video, "small", None)) is None
