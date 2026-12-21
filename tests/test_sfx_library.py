from reelcut.audio import sfx
from reelcut.paths import BUNDLED_SFX_DIR


def _pack(root, files):
    for rel in files:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


def test_sounds_lists_only_audio_files_sorted(tmp_path):
    _pack(tmp_path, ["impact/Punch.wav", "impact/bass.mp3", "impact/notes.txt", "impact/sub/deep.wav"])
    assert [p.name for p in sfx.sounds("impact", tmp_path)] == ["bass.mp3", "Punch.wav"]
    assert sfx.sounds("reveal", tmp_path) == []


def test_pick_prefers_your_pack_then_falls_back_to_built_in(tmp_path):
    _pack(tmp_path, ["whoosh/swipe.wav"])
    assert sfx.pick("whoosh", 1, library_dir=tmp_path).name == "swipe.wav"
    assert sfx.pick("pop", 1, library_dir=tmp_path) == BUNDLED_SFX_DIR / "pop.wav"
    assert sfx.pick("reaction", 1, library_dir=tmp_path) is None      # no built-in for this one
    assert sfx.pick("unknown", 1, library_dir=tmp_path) is None


def test_pick_is_stable_for_a_seed(tmp_path):
    _pack(tmp_path, [f"reaction/{n}.wav" for n in "abcdef"])
    assert sfx.pick("reaction", "clip:7", library_dir=tmp_path) == sfx.pick("reaction", "clip:7", library_dir=tmp_path)


def test_library_summary_has_every_category(tmp_path):
    _pack(tmp_path, ["ui/bleep.wav"])
    summary = sfx.library_summary(tmp_path)
    assert set(summary) == set(sfx.CATEGORIES)
    assert summary["ui"] == ["bleep.wav"] and summary["pop"] == []


def test_built_in_sounds_cover_the_categories_the_mix_uses():
    for category, name in sfx.BUNDLED.items():
        assert (BUNDLED_SFX_DIR / name).is_file(), category


def test_sfx_endpoint_lists_categories(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from reelcut.server.app import create_app

    _pack(tmp_path, ["pop/ting.wav"])
    monkeypatch.setattr("reelcut.paths.SFX_LIBRARY_DIR", tmp_path)
    monkeypatch.setattr(sfx, "SFX_LIBRARY_DIR", tmp_path)
    with TestClient(create_app(clips_root=tmp_path / "clips")) as client:
        data = client.get("/api/sfx").json()
    pop = next(c for c in data["categories"] if c["id"] == "pop")
    assert pop["files"] == ["ting.wav"] and pop["built_in"] == "pop.wav"
    assert len(data["categories"]) == len(sfx.CATEGORIES)
