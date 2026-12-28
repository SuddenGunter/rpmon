"""Notification sinks. Only the console for now; Home Assistant comes later."""

from __future__ import annotations

import logging
from typing import Protocol

from .detector import Event

log = logging.getLogger("rpmon.notify")


class Notifier(Protocol):
    def notify(self, event: Event) -> None: ...


def _labels(event: Event) -> str:
    return " ".join(f"{name}({score:.2f})" for name, score in event.episode.top_labels())


def format_event(event: Event) -> str:
    ep = event.episode
    if event.kind == "start":
        return f"START {_labels(event)} peak {ep.peak_dbfs:.0f} dBFS"
    return (
        f"END after {ep.duration:.0f}s, {ep.hits} hits, peak {ep.peak_dbfs:.0f} dBFS,"
        f" top: {_labels(event)}"
    )


class ConsoleNotifier:
    def notify(self, event: Event) -> None:
        log.warning("%s", format_event(event))
