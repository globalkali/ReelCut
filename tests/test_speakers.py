from reelcut.models import Word
from reelcut.framing.speakers import (
    FaceObs,
    FrameSample,
    active_segments,
    link_tracks,
    map_speakers,
    prominent_tracks,
    speaker_shares,
    speech_turns,
)

LEFT = (0.15, 0.3, 0.12, 0.2)
RIGHT = (0.70, 0.3, 0.12, 0.2)


def _face(t, box, mouth=0.0, score=0.9):
    return FaceObs(t, *box, score=score, mouth=mouth)


def _two_person_samples(talker_at, end=10.0, step=0.4):
    """Two static faces; `talker_at(t)` returns 'L', 'R' or None (who moves their mouth)."""
    out = []
    t = 0.0
    while t < end:
        who = talker_at(t)
        out.append(FrameSample(t, [
            _face(t, LEFT, mouth=6.0 if who == "L" else 0.5),
            _face(t, RIGHT, mouth=6.0 if who == "R" else 0.5),
        ]))
        t = round(t + step, 3)
    return out


def test_link_tracks_keeps_two_static_faces_apart():
    samples = _two_person_samples(lambda t: None)
    tracks = link_tracks(samples, 0, 10)
    assert len(tracks) == 2
    assert sorted(round(tr.cx, 2) for tr in tracks) == [0.21, 0.76]
    assert all(len(tr.obs) == len(samples) for tr in tracks)


def test_link_tracks_drops_one_off_false_detections_and_low_scores():
    samples = _two_person_samples(lambda t: None)
    samples[3].faces.append(_face(samples[3].t, (0.45, 0.6, 0.05, 0.08)))
    samples[4].faces.append(_face(samples[4].t, (0.45, 0.1, 0.12, 0.2), score=0.3))
    assert len(link_tracks(samples, 0, 10)) == 2


def test_link_tracks_respects_shot_bounds():
    samples = _two_person_samples(lambda t: None)
    assert all(o.t < 4 for tr in link_tracks(samples, 0, 4) for o in tr.obs)


def test_prominent_tracks_drops_small_background_face():
    samples = [FrameSample(t / 2, [_face(t / 2, LEFT), _face(t / 2, (0.8, 0.1, 0.03, 0.05))])
               for t in range(10)]
    tracks = prominent_tracks(link_tracks(samples, 0, 5))
    assert len(tracks) == 1 and round(tracks[0].cx, 2) == 0.21


def test_speech_turns_groups_by_speaker_and_pause_relative_to_clip():
    words = [Word("a", 100.0, 100.4, 0), Word("b", 100.5, 100.9, 0),
             Word("c", 101.0, 101.5, 1), Word("d", 103.0, 103.4, 1)]
    assert speech_turns(words, offset=100.0, t0=0, t1=10) == [
        (0.0, 0.9, 0), (1.0, 1.5, 1), (3.0, 3.4, 1),
    ]


def test_map_speakers_matches_speaker_to_moving_mouth():
    # Speaker 0 talks 0-5 s, speaker 1 talks 5-10 s; RIGHT face moves first.
    samples = _two_person_samples(lambda t: "R" if t < 5 else "L")
    tracks = link_tracks(samples, 0, 10)
    turns = [(0.0, 5.0, 0), (5.0, 10.0, 1)]
    mapping = map_speakers(tracks, turns)
    right = next(j for j, tr in enumerate(tracks) if tr.cx > 0.5)
    left = 1 - right
    assert mapping == {0: right, 1: left}


def test_active_segments_hard_switch_on_turn_boundary():
    samples = _two_person_samples(lambda t: "R" if t < 5 else "L")
    tracks = link_tracks(samples, 0, 10)
    turns = [(0.2, 4.8, 0), (5.1, 9.8, 1)]
    segs = active_segments(tracks, turns, map_speakers(tracks, turns), 0, 10)
    assert len(segs) == 2
    assert segs[0][0] == 0 and segs[-1][1] == 10
    assert segs[0][1] == 5.1  # switch exactly when the next speaker starts
    assert tracks[segs[0][2]].cx > 0.5 and tracks[segs[1][2]].cx < 0.5


def test_active_segments_absorbs_quick_interjection():
    samples = _two_person_samples(lambda t: "L" if 4.0 <= t < 4.6 else "R")
    tracks = link_tracks(samples, 0, 10)
    turns = [(0.0, 3.9, 0), (4.0, 4.6, 1), (4.7, 10.0, 0)]
    segs = active_segments(tracks, turns, map_speakers(tracks, turns), 0, 10)
    assert len(segs) == 1 and tracks[segs[0][2]].cx > 0.5


def test_active_segments_without_diarization_uses_mouth_movement():
    samples = _two_person_samples(lambda t: "L" if t < 6 else "R")
    tracks = link_tracks(samples, 0, 12)
    turns = [(0.0, 12.0, None)]
    segs = active_segments(tracks, turns, {}, 0, 12)
    assert len(segs) == 2
    assert tracks[segs[0][2]].cx < 0.5 and tracks[segs[1][2]].cx > 0.5
    assert 5.5 <= segs[0][1] <= 6.5


def test_active_segments_no_speech_frames_most_prominent():
    samples = _two_person_samples(lambda t: None)
    tracks = link_tracks(samples, 0, 10)
    assert active_segments(tracks, [], {}, 0, 10) == [(0, 10, 0)]


def test_speaker_shares():
    assert speaker_shares([(0, 3, 0), (3, 4, 1), (4, 5, None)]) == {0: 0.75, 1: 0.25}
