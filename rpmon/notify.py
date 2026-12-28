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

from .detector import Alert

log = logging.getLogger("rpmon.notify")

TITLE = "Check the puppy"
APPRISE_USER = "notify"


class Notifier(Protocol):
    def notify(self, alert: Alert) -> None: ...


def format_alert(alert: Alert) -> str:
    heard = [f"{name}({score:.2f})" for name, score in list(alert.labels.items())[:3]]
    return f"{', '.join(heard)}, peak {alert.peak_dbfs:.0f} dBFS"


class ConsoleNotifier:
    def notify(self, alert: Alert) -> None:
        log.warning("ALERT check the puppy: %s", format_alert(alert))


class AppriseNotifier:
    """Posts to an Apprise API server (https://github.com/caronc/apprise-api).

    The server doesn't retry, so failed sends are repeated here, in a thread to
    keep listening meanwhile.
    """

    def __init__(
        self, url: str, password: str, retry_delays: tuple[float, ...] = (2, 5, 15, 30, 60)
    ) -> None:
        self._url = url
        token = base64.b64encode(f"{APPRISE_USER}:{password}".encode()).decode()
        self._headers = {"Content-Type": "application/json", "Authorization": f"Basic {token}"}
        self._retry_delays = retry_delays

    def notify(self, alert: Alert) -> None:
        threading.Thread(target=self._deliver, args=(format_alert(alert),), daemon=True).start()

    def _deliver(self, body: str) -> None:
        for delay in (*self._retry_delays, None):
            try:
                self.send(TITLE, body)
                log.info("notification sent")
                return
            except (OSError, http.client.HTTPException) as e:
                if delay is None:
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
