"""Turn per-window observations into noise "episodes".

A window is a hit if a watched label scores at or above its threshold, or
if the audio has stayed loud (>= loud_dbfs) for at least loud_seconds. An
episode starts after min_hits consecutive hits and ends after quiet_seconds
without a hit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Mapping

LOUD = "loud noise"


@dataclass
class Episode:
    started_at: float
    last_hit_at: float
    peak_dbfs: float
    hits: int = 0
    # Max score seen per label; LOUD counts windows that hit on loudness only.
    labels: dict[str, float] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.last_hit_at - self.started_at

    def add(self, t: float, dbfs: float, label_hits: Mapping[str, float], loud: bool):
        self.last_hit_at = t
        self.peak_dbfs = max(self.peak_dbfs, dbfs)
        self.hits += 1
        for name, score in label_hits.items():
            self.labels[name] = max(self.labels.get(name, 0.0), score)
        if loud and not label_hits:
            self.labels[LOUD] = 1.0

    def top_labels(self, k: int = 3) -> list[tuple[str, float]]:
        return sorted(self.labels.items(), key=lambda kv: -kv[1])[:k]


@dataclass(frozen=True)
class Event:
    kind: Literal["start", "end"]
    t: float
    episode: Episode


class Detector:
    def __init__(
        self,
        thresholds: Mapping[str, float],
        loud_dbfs: float = -25.0,
        loud_seconds: float = 3.0,
        min_hits: int = 2,
        quiet_seconds: float = 20.0,
    ):
        self.thresholds = dict(thresholds)
        self.loud_dbfs = loud_dbfs
        self.loud_seconds = loud_seconds
        self.min_hits = min_hits
        self.quiet_seconds = quiet_seconds
        self._loud_since: float | None = None
        self._pending: Episode | None = None  # hits not yet reaching min_hits
        self._active: Episode | None = None

    @property
    def active(self) -> Episode | None:
        return self._active

    def update(self, t: float, dbfs: float, scores: Mapping[str, float]) -> list[Event]:
        """Feed one window observed at time t (seconds, monotonic)."""
        label_hits = {
            name: s
            for name, s in scores.items()
            if name in self.thresholds and s >= self.thresholds[name]
        }

        if dbfs >= self.loud_dbfs:
            if self._loud_since is None:
                self._loud_since = t
        else:
            self._loud_since = None
        loud = self._loud_since is not None and t - self._loud_since >= self.loud_seconds

        events: list[Event] = []
        if label_hits or loud:
            if self._active is not None:
                self._active.add(t, dbfs, label_hits, loud)
            else:
                if self._pending is None:
                    self._pending = Episode(started_at=t, last_hit_at=t, peak_dbfs=dbfs)
                self._pending.add(t, dbfs, label_hits, loud)
                if self._pending.hits >= self.min_hits:
                    self._active, self._pending = self._pending, None
                    events.append(Event("start", t, self._active))
        else:
            self._pending = None
            if self._active is not None and t - self._active.last_hit_at >= self.quiet_seconds:
                events.append(Event("end", t, self._active))
                self._active = None
        return events

    def flush(self, t: float) -> list[Event]:
        """End the current episode, e.g. on shutdown or end of file."""
        self._pending = None
        if self._active is None:
            return []
        ep, self._active = self._active, None
        return [Event("end", t, ep)]
