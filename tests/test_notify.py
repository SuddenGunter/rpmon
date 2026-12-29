import base64
import json
import logging
import threading
import time
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from prometheus_client import REGISTRY

import rpmon.__main__ as cli
import rpmon.notify
from rpmon.config import DEFAULT_LABELS
from rpmon.detector import Alert
from rpmon.notify import VERBS, AppriseNotifier, ConsoleNotifier, describe, format_alert

ALERT = Alert(-12.0, {"Bark": 0.83, "Whimper (dog)": 0.61})
PCM = bytes(32000)  # a second of silence


def parse_form(content_type, data):
    """multipart/form-data as {field: value}, files as (name, type, content)."""
    head = f"Content-Type: {content_type}\r\n\r\n".encode()
    form = {}
    for part in BytesParser(policy=HTTP).parsebytes(head + data).iter_parts():
        content = part.get_payload(decode=True)
        filename = part.get_filename()
        name = part.get_param("name", header="content-disposition")
        form[name] = (
            (filename, part.get_content_type(), content) if filename else content.decode()
        )
    return form


@pytest.fixture
def server():
    """A stand-in for Apprise. Answers with `statuses` in turn, then 200."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            content_type = self.headers["Content-Type"]
            if content_type == "application/json":
                body = json.loads(data)
            else:
                body = parse_form(content_type, data)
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


def test_apprise_sends_the_audio_with_the_alert(server, caplog):
    caplog.set_level(logging.INFO)
    AppriseNotifier(server.url, "s3cret", "Rex").notify(ALERT, PCM)
    wait_for_log(caplog, "notification sent with audio")
    [(_, _, form)] = server.requests
    filename, content_type, clip = form.pop("attach")
    assert form == {"title": "🐶 Rex is awake", "body": "Rex just barked and whined"}
    assert (filename, content_type) == ("alert.ogg", "audio/ogg")
    assert clip.startswith(b"OggS")


def test_apprise_drops_rejected_audio_and_still_sends_the_text(server, caplog):
    caplog.set_level(logging.INFO)
    server.statuses = [424]
    AppriseNotifier(server.url, "s3cret", "Rex", retry_delays=(0, 0)).notify(ALERT, PCM)
    wait_for_log(caplog, "notification sent")
    first, second = [body for _, _, body in server.requests]
    assert "attach" in first
    assert second == {"title": "🐶 Rex is awake", "body": "Rex just barked and whined"}
    assert "retrying without audio" in caplog.text
    assert "notification sent with audio" not in caplog.text


def test_apprise_sends_the_text_if_the_audio_cannot_be_encoded(server, monkeypatch, caplog):
    def fail(pcm):
        raise OSError("ffmpeg: Unknown encoder 'libopus'")

    caplog.set_level(logging.INFO)
    monkeypatch.setattr(rpmon.notify, "encode_opus", fail)
    AppriseNotifier(server.url, "s3cret", "Rex").notify(ALERT, PCM)
    wait_for_log(caplog, "notification sent")
    [(_, _, body)] = server.requests
    assert body == {"title": "🐶 Rex is awake", "body": "Rex just barked and whined"}
    assert "Unknown encoder" in caplog.text


@pytest.mark.parametrize("status, exit_code", [(200, 0), (401, 1)])
def test_test_notification_flag(server, monkeypatch, status, exit_code):
    monkeypatch.setenv("RPMON_APPRISE_URL", server.url)
    monkeypatch.setenv("RPMON_APPRISE_PASSWORD", "s3cret")
    server.statuses = [status]
    assert cli.main(["--test-notification"]) == exit_code
    [(_, _, form)] = server.requests  # a rejected clip isn't retried as text
    assert form["attach"][2].startswith(b"OggS")


def test_test_notification_without_audio(server, monkeypatch):
    monkeypatch.setenv("RPMON_APPRISE_URL", server.url)
    monkeypatch.setenv("RPMON_APPRISE_PASSWORD", "s3cret")
    monkeypatch.setenv("RPMON_CLIP_SECONDS", "0")
    assert cli.main(["--test-notification"]) == 0
    [(_, _, body)] = server.requests
    assert body == {"title": "rpmon test", "body": "Notifications work."}


def test_test_notification_reports_audio_that_cannot_be_encoded(server, monkeypatch, caplog):
    def fail(pcm):
        raise OSError("ffmpeg: Unknown encoder 'libopus'")

    monkeypatch.setenv("RPMON_APPRISE_URL", server.url)
    monkeypatch.setenv("RPMON_APPRISE_PASSWORD", "s3cret")
    monkeypatch.setattr(cli, "encode_opus", fail)
    assert cli.main(["--test-notification"]) == 1
    assert server.requests == []
    assert "Unknown encoder" in caplog.text


def test_test_notification_needs_a_url(monkeypatch):
    monkeypatch.delenv("RPMON_APPRISE_URL", raising=False)
    monkeypatch.delenv("RPMON_APPRISE_PASSWORD", raising=False)
    assert cli.main(["--test-notification"]) == 2
