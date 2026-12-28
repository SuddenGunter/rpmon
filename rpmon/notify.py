"""Notification sinks. Only the console for now; Home Assistant comes later."""

from __future__ import annotations

import logging
from typing import Protocol

from .detector import LOUD, Alert

log = logging.getLogger("rpmon.notify")


class Notifier(Protocol):
    def notify(self, alert: Alert) -> None: ...


def format_alert(alert: Alert) -> str:
    heard = [f"{name}({score:.2f})" for name, score in list(alert.labels.items())[:3]]
    if alert.loud:
        heard.append(LOUD)
    return f"ALERT check the puppy: {', '.join(heard)}, peak {alert.peak_dbfs:.0f} dBFS"


class ConsoleNotifier:
    def notify(self, alert: Alert) -> None:
        log.warning("%s", format_alert(alert))
