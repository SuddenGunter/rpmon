import logging
import socket
import urllib.request

import numpy as np
import pytest
from prometheus_client import REGISTRY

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


@pytest.fixture
def six_barks(monkeypatch):
    """Runs of main() hear six windows of barking, without ffmpeg or the model."""
    silence = np.zeros(1, dtype=np.float32)
    windows = [Window(samples=silence, dbfs=-20.0, offset=i * 0.5) for i in range(6)]
    monkeypatch.setenv("RPMON_LABELS", "Bark:0.5;Howl:0.95")
    monkeypatch.setenv("RPMON_METRICS_PORT", "0")
    monkeypatch.setattr(cli, "YamnetClassifier", BarkingClassifier)
    monkeypatch.setattr(cli, "stream_windows", lambda *args: iter(windows))


@pytest.mark.parametrize("source, sent", [("rtsp://cam/x", 1), ("recording.wav", 0)])
def test_only_live_sources_notify_the_phone(six_barks, monkeypatch, caplog, source, sent):
    caplog.set_level(logging.INFO)
    alerts = []
    monkeypatch.setenv("RPMON_APPRISE_URL", "http://localhost/notify")
    monkeypatch.setenv("RPMON_APPRISE_PASSWORD", "s3cret")
    monkeypatch.setattr(AppriseNotifier, "notify", lambda self, alert: alerts.append(alert))

    assert cli.main(["--source", source]) == 0
    assert len(alerts) == sent
    assert caplog.text.count("ALERT") == 1  # the log gets it either way


def free_port():
    with socket.socket() as s:
        s.bind(("", 0))
        return s.getsockname()[1]


def test_metrics_count_what_was_heard(six_barks, monkeypatch):
    names = {
        "bark": ("rpmon_detections_total", {"label": "Bark"}),
        "howl": ("rpmon_detections_total", {"label": "Howl"}),
        "alerts": ("rpmon_alerts_total", {}),
        "windows": ("rpmon_level_dbfs_count", {}),
        "classified": ("rpmon_classify_seconds_count", {}),
    }

    def read():
        return {k: REGISTRY.get_sample_value(*v) or 0 for k, v in names.items()}

    port = free_port()
    monkeypatch.setenv("RPMON_METRICS_PORT", str(port))
    before = read()
    assert cli.main(["--source", "rtsp://cam/x"]) == 0
    added = {k: v - before[k] for k, v in read().items()}
    assert added == {"bark": 6, "howl": 0, "alerts": 1, "windows": 6, "classified": 6}

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=5) as r:
        page = r.read().decode()
    # Howl never happened, but Prometheus must see it at 0.
    assert 'rpmon_detections_total{label="Howl"} 0.0' in page
    assert "process_resident_memory_bytes" in page
    assert "python_info" in page
    assert "_created" not in page


def test_busy_metrics_port_does_not_stop_listening(six_barks, monkeypatch, caplog):
    with socket.socket() as s:
        s.bind(("", 0))
        s.listen()
        monkeypatch.setenv("RPMON_METRICS_PORT", str(s.getsockname()[1]))
        assert cli.main(["--source", "rtsp://cam/x"]) == 0
    assert "no metrics" in caplog.text
    assert "ALERT" in caplog.text


def test_recordings_do_not_serve_metrics(six_barks, monkeypatch):
    monkeypatch.setenv("RPMON_METRICS_PORT", "9999")
    monkeypatch.setattr(cli.metrics, "serve", lambda port: pytest.fail("served metrics"))
    assert cli.main(["--source", "recording.wav"]) == 0
