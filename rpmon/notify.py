"""Notification sinks: the log, and the phone through an Apprise API server."""

from __future__ import annotations

import base64
import http.client
import json
import logging
import secrets
import threading
import time
import urllib.request
from typing import Protocol

from . import metrics
from .audio import encode_opus
from .detector import Alert

log = logging.getLogger("rpmon.notify")

# What to call each YAMNet label. "Dog" is missing on purpose: it only says that
# a dog made some sound.
VERBS = {
    "Bark": "barked",
    "Bow-wow": "barked",
    "Yip": "yipped",
    "Howl": "howled",
    "Growling": "growled",
    "Whimper (dog)": "whined",
    "Whimper": "whined",
    "Crying, sobbing": "cried",
}
APPRISE_USER = "notify"


class Notifier(Protocol):
    def notify(self, alert: Alert, pcm: bytes = b"") -> None:
        """pcm is the audio leading up to the alert (s16le mono), if it was kept."""


def format_alert(alert: Alert) -> str:
    heard = [f"{name}({score:.2f})" for name, score in list(alert.labels.items())[:3]]
    return f"{', '.join(heard)}, peak {alert.peak_dbfs:.0f} dBFS"


def describe(alert: Alert, puppy_name: str) -> str:
    """The phone message, e.g. "The puppy just barked, howled and whined"."""
    verbs = list(dict.fromkeys(VERBS[name] for name in alert.labels if name in VERBS))
    if not verbs:
        return f"{puppy_name} just made some noise"
    *rest, last = verbs
    did = f"{', '.join(rest)} and {last}" if rest else last
    return f"{puppy_name} just {did}"


def _encode(pcm: bytes) -> bytes:
    """The clip to attach, or nothing if there's no audio or it can't be encoded."""
    if not pcm:
        return b""
    try:
        return encode_opus(pcm)
    except OSError as e:
        log.warning("can't encode the audio, sending text only: %s", e)
        return b""


def _multipart(fields: dict[str, str], clip: bytes) -> tuple[bytes, str]:
    """A form with the clip as the file "attach". Returns (data, Content-Type)."""
    boundary = secrets.token_hex(16)
    part = f"--{boundary}\r\nContent-Disposition: form-data; name="
    data = "".join(f'{part}"{name}"\r\n\r\n{value}\r\n' for name, value in fields.items()).encode()
    # Apprise's Telegram plugin makes a voice message of it because of this type.
    data += f'{part}"attach"; filename="alert.ogg"\r\nContent-Type: audio/ogg\r\n\r\n'.encode()
    data += clip + f"\r\n--{boundary}--\r\n".encode()
    return data, f"multipart/form-data; boundary={boundary}"


class ConsoleNotifier:
    def notify(self, alert: Alert, pcm: bytes = b"") -> None:
        log.warning("ALERT check the puppy: %s", format_alert(alert))


class AppriseNotifier:
    """Posts to an Apprise API server (https://github.com/caronc/apprise-api).

    The server doesn't retry, so failed sends are repeated here, in a thread to
    keep listening meanwhile.
    """

    def __init__(
        self,
        url: str,
        password: str,
        puppy_name: str,
        retry_delays: tuple[float, ...] = (2, 5, 15, 30, 60),
    ) -> None:
        self._url = url
        self._puppy_name = puppy_name
        token = base64.b64encode(f"{APPRISE_USER}:{password}".encode()).decode()
        self._authorization = f"Basic {token}"
        self._retry_delays = retry_delays

    def notify(self, alert: Alert, pcm: bytes = b"") -> None:
        message = (f"🐶 {self._puppy_name} is awake", describe(alert, self._puppy_name), pcm)
        threading.Thread(target=self._deliver, args=message, daemon=True).start()

    def _deliver(self, title: str, body: str, pcm: bytes) -> None:
        clip = _encode(pcm)
        for delay in (*self._retry_delays, None):
            try:
                self.send(title, body, clip)
                metrics.NOTIFICATIONS.labels("sent").inc()
                log.info("notification sent%s", " with audio" if clip else "")
                return
            except (OSError, http.client.HTTPException) as e:
                if delay is None:
                    metrics.NOTIFICATIONS.labels("failed").inc()
                    log.error("notification failed, giving up: %s", e)
                    return
                without = " without audio" if clip else ""
                log.warning("notification failed, retrying%s in %gs: %s", without, delay, e)
                # The clip may be what failed, and the text has to get through.
                clip = b""
                time.sleep(delay)

    def send(self, title: str, body: str, clip: bytes = b"") -> None:
        """Send one message, with clip (Ogg/Opus) attached if there is one.

        Raises OSError or HTTPException if it wasn't delivered.
        """
        fields = {"title": title, "body": body}
        if clip:
            data, content_type = _multipart(fields, clip)
        else:
            data, content_type = json.dumps(fields).encode(), "application/json"
        headers = {"Content-Type": content_type, "Authorization": self._authorization}
        request = urllib.request.Request(self._url, data, headers)
        with urllib.request.urlopen(request, timeout=15) as response:
            # Apprise also has 2xx answers for "nothing was sent".
            if response.status != 200:
                raise OSError(f"Apprise answered HTTP {response.status}")
