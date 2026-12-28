from rpmon.detector import Episode, Event
from rpmon.notify import format_event


def episode():
    ep = Episode(started_at=0.0, last_hit_at=0.0, peak_dbfs=-30.0)
    ep.add(0.0, -30.0, {"Bark": 0.83}, loud=False)
    ep.add(89.0, -12.0, {"Whimper (dog)": 0.61}, loud=False)
    return ep


def test_format_start():
    msg = format_event(Event("start", 0.0, episode()))
    assert msg == "START Bark(0.83) Whimper (dog)(0.61) peak -12 dBFS"


def test_format_end():
    msg = format_event(Event("end", 100.0, episode()))
    assert msg == "END after 89s, 2 hits, peak -12 dBFS, top: Bark(0.83) Whimper (dog)(0.61)"
