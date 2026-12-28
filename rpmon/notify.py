"""Notification sinks: the log, and the phone through an Apprise API server."""

from __future__ import annotations

import base64
import http.client
import json
import logging
import threading
import time
import urllib.request
from typing import Protocol

from . import metrics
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
    def notify(self, alert: Alert) -> None: ...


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


class ConsoleNotifier:
    def notify(self, alert: Alert) -> None:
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
        self._headers = {"Content-Type": "application/json", "Authorization": f"Basic {token}"}
        self._retry_delays = retry_delays

    def notify(self, alert: Alert) -> None:
        message = (f"🐶 {self._puppy_name} is awake", describe(alert, self._puppy_name))
        threading.Thread(target=self._deliver, args=message, daemon=True).start()

    def _deliver(self, title: str, body: str) -> None:
        for delay in (*self._retry_delays, None):
            try:
                self.send(title, body)
                metrics.NOTIFICATIONS.labels("sent").inc()
                log.info("notification sent")
                return
            except (OSError, http.client.HTTPException) as e:
                if delay is None:
                    metrics.NOTIFICATIONS.labels("failed").inc()
                    log.error("notification failed, giving up: %s", e)
                    return
                log.warning("notification failed, retrying in %gs: %s", delay, e)
                time.sleep(delay)

    def send(self, title: str, body: str) -> None:
        """Send one message. Raises OSError or HTTPException if it wasn't delivered."""
        data = json.dumps({"title": title, "body": body}).encode()
        request = urllib.request.Request(self._url, data, self._headers)
        with urllib.request.urlopen(request, timeout=15) as response:
            # Apprise also has 2xx answers for "nothing was sent".
            if response.status != 200:
                raise OSError(f"Apprise answered HTTP {response.status}")
