from rpmon.detector import Alert
from rpmon.notify import format_alert


def test_format_labels():
    msg = format_alert(Alert(-12.0, {"Bark": 0.83, "Whimper (dog)": 0.61}))
    assert msg == "ALERT check the puppy: Bark(0.83), Whimper (dog)(0.61), peak -12 dBFS"
