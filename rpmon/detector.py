"""Decide when the noise is worth an alert.

A window is a hit if a watched label reaches its threshold. min_hits hits
within window_seconds raise one alert, followed by cooldown_seconds of silence.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Hit:
    t: float
    dbfs: float
    labels: dict[str, float]


@dataclass(frozen=True)
class Alert:
    peak_dbfs: float
    labels: dict[str, float]  # best score per label, highest first


class Detector:
    def __init__(
        self,
        thresholds: Mapping[str, float],
        min_hits: int = 4,
        window_seconds: float = 10.0,
        cooldown_seconds: float = 300.0,
    ):
        self.thresholds = dict(thresholds)
        self.min_hits = min_hits
        self.window_seconds = window_seconds
        self.cooldown_seconds = cooldown_seconds
        self._hits: deque[Hit] = deque()
        self._last_alert: float | None = None

    def update(self, t: float, dbfs: float, scores: Mapping[str, float]) -> Alert | None:
        """Feed one window observed at time t (seconds, monotonic)."""
        labels = {
            name: s
            for name, s in scores.items()
            if name in self.thresholds and s >= self.thresholds[name]
        }
        if not labels:
            return None

        self._hits.append(Hit(t, dbfs, labels))
        while t - self._hits[0].t > self.window_seconds:
            self._hits.popleft()

        if len(self._hits) < self.min_hits:
            return None
        if self._last_alert is not None and t - self._last_alert < self.cooldown_seconds:
            return None

        self._last_alert = t
        best: dict[str, float] = {}
        for hit in self._hits:
            for name, score in hit.labels.items():
                best[name] = max(best.get(name, 0.0), score)
        return Alert(
            peak_dbfs=max(h.dbfs for h in self._hits),
            labels=dict(sorted(best.items(), key=lambda kv: -kv[1])),
        )
