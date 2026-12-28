import pytest

from rpmon.detector import LOUD, Detector

QUIET = -60.0
TH = {"Bark": 0.5, "Whimper (dog)": 0.3}


def make(**kw):
    params = dict(loud_dbfs=-25.0, loud_seconds=3.0, min_hits=2, quiet_seconds=10.0)
    params.update(kw)
    return Detector(TH, **params)


def run(det, frames):
    """frames: iterable of (t, dbfs, scores); returns all events."""
    events = []
    for t, level, scores in frames:
        events.extend(det.update(t, level, scores))
    return events


def test_single_hit_does_not_start_episode():
    det = make()
    events = run(det, [(0.0, -30, {"Bark": 0.9}), (0.5, QUIET, {"Bark": 0.0})])
    assert events == []
    assert det.active is None


def test_consecutive_hits_start_episode():
    det = make()
    events = run(det, [(0.0, -30, {"Bark": 0.6}), (0.5, -20, {"Bark": 0.9})])
    assert [e.kind for e in events] == ["start"]
    ep = events[0].episode
    assert ep.started_at == 0.0
    assert ep.hits == 2
    assert ep.peak_dbfs == -20
    assert ep.labels == {"Bark": 0.9}


def test_interrupted_hits_reset_pending():
    det = make()
    events = run(
        det,
        [
            (0.0, -30, {"Bark": 0.9}),
            (0.5, QUIET, {}),
            (1.0, -30, {"Bark": 0.9}),
        ],
    )
    assert events == []


def test_below_threshold_and_unwatched_labels_ignored():
    det = make(min_hits=1)
    events = run(
        det,
        [
            (0.0, -30, {"Bark": 0.49}),
            (0.5, -30, {"Speech": 0.99}),
            (1.0, -30, {"Whimper (dog)": 0.3}),  # threshold is inclusive
        ],
    )
    assert [e.kind for e in events] == ["start"]
    assert events[0].episode.labels == {"Whimper (dog)": 0.3}


def test_loudness_fallback_without_labels():
    det = make(min_hits=2, loud_seconds=1.0)
    frames = [(t * 0.5, -20, {}) for t in range(5)]  # loud for 2 s, no labels
    events = run(det, frames)
    assert [e.kind for e in events] == ["start"]
    # Loud from t=0; loud hits at t=1.0 and t=1.5 -> starts at 1.0.
    assert events[0].t == 1.5
    assert events[0].episode.started_at == 1.0
    assert LOUD in events[0].episode.labels


def test_short_loud_burst_is_not_a_hit():
    det = make(min_hits=1, loud_seconds=3.0)
    frames = [(0.0, -20, {}), (0.5, -20, {}), (1.0, QUIET, {}), (1.5, -20, {})]
    assert run(det, frames) == []


def test_episode_ends_after_quiet_period():
    det = make(quiet_seconds=10.0)
    frames = [
        (0.0, -30, {"Bark": 0.9}),
        (0.5, -30, {"Bark": 0.9}),
        (1.0, -10, {"Whimper (dog)": 0.8}),
        (5.0, QUIET, {}),
        (10.5, QUIET, {}),  # 9.5 s since last hit: still going
        (11.0, QUIET, {}),  # 10 s: over
        (11.5, QUIET, {}),
    ]
    events = run(det, frames)
    assert [e.kind for e in events] == ["start", "end"]
    end = events[1]
    assert end.t == 11.0
    ep = end.episode
    assert ep.duration == pytest.approx(1.0)
    assert ep.hits == 3
    assert ep.peak_dbfs == -10
    assert ep.top_labels() == [("Bark", 0.9), ("Whimper (dog)", 0.8)]
    assert det.active is None


def test_hits_during_episode_extend_it():
    det = make(quiet_seconds=5.0)
    frames = [(0.0, -30, {"Bark": 0.9}), (0.5, -30, {"Bark": 0.9})]
    frames += [(4.0, QUIET, {}), (4.5, -30, {"Bark": 0.7}), (9.0, QUIET, {})]
    events = run(det, frames)
    assert [e.kind for e in events] == ["start"]
    assert det.active is not None and det.active.last_hit_at == 4.5


def test_new_episode_after_previous_ended():
    det = make(quiet_seconds=2.0)
    frames = [(0.0, -30, {"Bark": 0.9}), (0.5, -30, {"Bark": 0.9}), (3.0, QUIET, {})]
    frames += [(10.0, -30, {"Bark": 0.9}), (10.5, -30, {"Bark": 0.9})]
    assert [e.kind for e in run(det, frames)] == ["start", "end", "start"]


def test_flush_ends_active_episode_only():
    det = make()
    assert det.flush(1.0) == []
    run(det, [(0.0, -30, {"Bark": 0.9}), (0.5, -30, {"Bark": 0.9})])
    events = det.flush(2.0)
    assert [e.kind for e in events] == ["end"]
    assert det.active is None
