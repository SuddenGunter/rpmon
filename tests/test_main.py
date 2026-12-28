import logging

import numpy as np
import pytest

import rpmon.__main__ as cli
from rpmon.audio import Window
from rpmon.notify import AppriseNotifier


class BarkingClassifier:
    def __init__(self, *args, **kwargs):
        pass

    def index_of(self, name):
        return 0

    def scores(self, samples):
        return np.array([0.9])


@pytest.mark.parametrize("source, sent", [("rtsp://cam/x", 1), ("recording.wav", 0)])
def test_only_live_sources_notify_the_phone(monkeypatch, caplog, source, sent):
    caplog.set_level(logging.INFO)
    silence = np.zeros(1, dtype=np.float32)
    windows = [Window(samples=silence, dbfs=-20.0, offset=i * 0.5) for i in range(6)]
    alerts = []
    monkeypatch.setenv("RPMON_APPRISE_URL", "http://localhost/notify")
    monkeypatch.setenv("RPMON_APPRISE_PASSWORD", "s3cret")
    monkeypatch.setattr(cli, "YamnetClassifier", BarkingClassifier)
    monkeypatch.setattr(cli, "stream_windows", lambda *args: iter(windows))
    monkeypatch.setattr(AppriseNotifier, "notify", lambda self, alert: alerts.append(alert))

    assert cli.main(["--source", source]) == 0
    assert len(alerts) == sent
    assert caplog.text.count("ALERT") == 1  # the log gets it either way
