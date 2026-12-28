from rpmon.detector import Detector

QUIET = -60.0
TH = {"Bark": 0.5, "Whimper (dog)": 0.3}
BARK = (-30.0, {"Bark": 0.9})


def make(**kw):
    params = dict(loud_dbfs=-25.0, min_hits=4, window_seconds=10.0, cooldown_seconds=300.0)
    params.update(kw)
    return Detector(TH, **params)


def alert_times(det, frames):
    """frames: iterable of (t, dbfs, scores); returns when alerts were raised."""
    return [t for t, level, scores in frames if det.update(t, level, scores)]


def barks(*times):
    return [(t, *BARK) for t in times]


def test_single_bark_does_not_alert():
    # One short bark is visible in at most 3 overlapping windows.
    assert alert_times(make(), barks(0.0, 0.5, 1.0) + [(1.5, QUIET, {})]) == []


def test_separate_barks_within_window_alert():
    frames = barks(0.0, 0.5) + [(3.0, QUIET, {})] + barks(6.0, 6.5)
    assert alert_times(make(), frames) == [6.5]


def test_barks_spread_too_far_apart_do_not_alert():
    assert alert_times(make(), barks(0.0, 0.5, 11.0, 11.5, 22.0, 22.5)) == []


def test_window_boundary_is_inclusive():
    assert alert_times(make(min_hits=2), barks(0.0, 10.0)) == [10.0]
    assert alert_times(make(min_hits=2), barks(0.0, 10.5)) == []


def test_below_threshold_and_unwatched_labels_ignored():
    det = make(min_hits=1)
    assert det.update(0.0, -30, {"Bark": 0.49}) is None
    assert det.update(0.5, -30, {"Speech": 0.99}) is None
    alert = det.update(1.0, -30, {"Whimper (dog)": 0.3})  # inclusive
    assert alert is not None and alert.labels == {"Whimper (dog)": 0.3}


def test_loud_windows_count_without_labels():
    det = make(min_hits=2)
    assert det.update(0.0, -25, {}) is None
    alert = det.update(0.5, -20, {})
    assert alert is not None
    assert alert.loud and alert.labels == {} and alert.peak_dbfs == -20


def test_alert_summarises_recent_hits_only():
    det = make(min_hits=2)
    det.update(0.0, -5, {"Bark": 0.99})  # outside the window by the time of the alert
    det.update(20.0, -30, {"Bark": 0.6, "Whimper (dog)": 0.7})
    alert = det.update(20.5, -28, {"Bark": 0.8})
    assert alert is not None
    assert list(alert.labels.items()) == [("Bark", 0.8), ("Whimper (dog)", 0.7)]
    assert alert.peak_dbfs == -28
    assert not alert.loud


def test_cooldown_then_alerts_again_if_still_noisy():
    frames = barks(*[i * 0.5 for i in range(1300)])  # 650 s of non-stop barking
    assert alert_times(make(), frames) == [1.5, 301.5, 601.5]


def test_stream_gap_does_not_carry_hits_over():
    # 3 hits, a two-hour outage, then one short bark.
    assert alert_times(make(), barks(0.0, 0.5, 1.0, 7200.0, 7200.5)) == []
