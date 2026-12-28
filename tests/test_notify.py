import base64
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from prometheus_client import REGISTRY

from rpmon.__main__ import main
from rpmon.config import DEFAULT_LABELS
from rpmon.detector import Alert
from rpmon.notify import VERBS, AppriseNotifier, ConsoleNotifier, describe, format_alert

ALERT = Alert(-12.0, {"Bark": 0.83, "Whimper (dog)": 0.61})


@pytest.fixture
def server():
    """A stand-in for Apprise. Answers with `statuses` in turn, then 200."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            srv.requests.append((self.path, self.headers["Authorization"], body))
            self.send_response(srv.statuses.pop(0) if srv.statuses else 200)
            self.end_headers()

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.requests, srv.statuses = [], []
    srv.url = f"http://127.0.0.1:{srv.server_port}/notify"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def notifications():
    return [
        REGISTRY.get_sample_value("rpmon_notifications_total", {"result": r})
        for r in ("sent", "failed")
    ]


def wait_for_log(caplog, text):
    deadline = time.monotonic() + 5
    while text not in caplog.text:
        assert time.monotonic() < deadline, f"{text!r} not logged: {caplog.text}"
        time.sleep(0.01)


def test_format_labels():
    assert format_alert(ALERT) == "Bark(0.83), Whimper (dog)(0.61), peak -12 dBFS"


@pytest.mark.parametrize(
    "labels, text",
    [
        (["Bark"], "Rex just barked"),
        (["Dog", "Howl"], "Rex just howled"),
        (["Whimper", "Dog", "Bark", "Whimper (dog)"], "Rex just whined and barked"),
        (["Yip", "Howl", "Crying, sobbing"], "Rex just yipped, howled and cried"),
        (["Dog"], "Rex just made some noise"),
        (["Meow"], "Rex just made some noise"),  # added through RPMON_LABELS
    ],
)
def test_describe(labels, text):
    assert describe(Alert(-20.0, dict.fromkeys(labels, 0.9)), "Rex") == text


def test_every_default_label_has_a_verb():
    assert set(DEFAULT_LABELS) - set(VERBS) == {"Dog"}


def test_console(caplog):
    ConsoleNotifier().notify(ALERT)
    assert "ALERT check the puppy: Bark(0.83)" in caplog.text


def test_apprise_request(server, caplog):
    caplog.set_level(logging.INFO)
    AppriseNotifier(server.url, "s3cret", "Rex").notify(ALERT)
    wait_for_log(caplog, "notification sent")
    auth = "Basic " + base64.b64encode(b"notify:s3cret").decode()
    body = {"title": "🐶 Rex is awake", "body": "Rex just barked and whined"}
    assert server.requests == [("/notify", auth, body)]


def test_apprise_retries_until_delivered(server, caplog):
    caplog.set_level(logging.INFO)
    server.statuses = [424, 204]  # not delivered, nothing to deliver to
    sent, failed = notifications()
    AppriseNotifier(server.url, "s3cret", "Rex", retry_delays=(0, 0, 0)).notify(ALERT)
    wait_for_log(caplog, "notification sent")
    assert len(server.requests) == 3
    assert notifications() == [sent + 1, failed]  # retries are not failures


def test_apprise_gives_up_without_logging_the_password(server, caplog):
    server.statuses = [401] * 5
    sent, failed = notifications()
    AppriseNotifier(server.url, "s3cret", "Rex", retry_delays=(0, 0)).notify(ALERT)
    wait_for_log(caplog, "giving up")
    assert len(server.requests) == 3
    assert notifications() == [sent, failed + 1]
    assert "s3cret" not in caplog.text


def test_notify_does_not_wait_for_delivery():
    # Nothing listens on this port, and the first retry is a minute away.
    started = time.monotonic()
    AppriseNotifier("http://127.0.0.1:9/notify", "s3cret", "Rex", retry_delays=(60,)).notify(ALERT)
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("status, exit_code", [(200, 0), (401, 1)])
def test_test_notification_flag(server, monkeypatch, status, exit_code):
    monkeypatch.setenv("RPMON_APPRISE_URL", server.url)
    monkeypatch.setenv("RPMON_APPRISE_PASSWORD", "s3cret")
    server.statuses = [status]
    assert main(["--test-notification"]) == exit_code
    assert len(server.requests) == 1


def test_test_notification_needs_a_url(monkeypatch):
    monkeypatch.delenv("RPMON_APPRISE_URL", raising=False)
    monkeypatch.delenv("RPMON_APPRISE_PASSWORD", raising=False)
    assert main(["--test-notification"]) == 2
