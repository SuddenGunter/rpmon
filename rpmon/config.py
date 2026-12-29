"""Configuration from RPMON_* environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

DEFAULT_THRESHOLD = 0.5

# YAMNet (AudioSet) display names worth reacting to for a puppy in a crate.
DEFAULT_LABELS: dict[str, float] = {
    "Bark": 0.5,
    "Dog": 0.5,
    "Whimper (dog)": 0.3,
    "Whimper": 0.3,
    "Howl": 0.4,
    "Yip": 0.4,
    "Bow-wow": 0.5,
    "Growling": 0.5,
    "Crying, sobbing": 0.4,
}


@dataclass(frozen=True)
class Config:
    source: str = "pulse:default"
    model_path: Path = Path("models/yamnet.tflite")
    # Skip inference for windows quieter than this (saves CPU on the Pi).
    min_dbfs: float = -50.0
    labels: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_LABELS))
    # Alert after min_hits hit windows within window_seconds. Windows overlap,
    # so a single short bark can be up to 3 hits; 4 needs more than one.
    min_hits: int = 4
    window_seconds: float = 10.0
    # No further alerts for this long after one.
    cooldown_seconds: float = 300.0
    hop_seconds: float = 0.5
    # For file sources: play at real-time speed (ffmpeg -re).
    realtime: bool = False
    threads: int | None = None
    # Prometheus metrics for live sources; 0 turns them off.
    metrics_port: int = 9999
    # Used in phone notifications.
    puppy_name: str = "The puppy"
    # Apprise API endpoint for phone notifications; empty means log only.
    apprise_url: str = ""
    apprise_password: str = field(default="", repr=False)
    # Seconds of audio sent along with a phone notification; 0 sends text only.
    clip_seconds: float = 5.0


def parse_labels(spec: str) -> dict[str, float]:
    """Parse "Bark:0.5;Whimper (dog):0.3;Howl" into {label: threshold}.

    Entries are separated by ';' because some YAMNet labels contain commas.
    A missing threshold means DEFAULT_THRESHOLD.
    """
    labels: dict[str, float] = {}
    for raw in spec.split(";"):
        entry = raw.strip()
        if not entry:
            continue
        name, sep, thr = entry.rpartition(":")
        if not sep:
            name, thr = entry, ""
        name = name.strip()
        if not name:
            raise ValueError(f"empty label name in {entry!r}")
        try:
            value = float(thr) if thr.strip() else DEFAULT_THRESHOLD
        except ValueError:
            raise ValueError(f"bad threshold in {entry!r}") from None
        if not 0.0 <= value <= 1.0:
            raise ValueError(f"threshold out of [0,1] in {entry!r}")
        labels[name] = value
    if not labels:
        raise ValueError("no labels configured")
    return labels


def _bool(v: str) -> bool:
    return v.strip().lower() in {"1", "true", "yes", "on"}


def load(env: Mapping[str, str] | None = None) -> Config:
    env = os.environ if env is None else env
    defaults = Config()

    def get(name: str, conv, default):
        raw = env.get(f"RPMON_{name}")
        if raw is None or raw.strip() == "":
            return default
        try:
            return conv(raw)
        except ValueError as e:
            raise ValueError(f"RPMON_{name}: {e}") from None

    cfg = Config(
        source=get("SOURCE", str, defaults.source),
        model_path=get("MODEL", Path, defaults.model_path),
        min_dbfs=get("MIN_DBFS", float, defaults.min_dbfs),
        labels=get("LABELS", parse_labels, defaults.labels),
        min_hits=get("MIN_HITS", int, defaults.min_hits),
        window_seconds=get("WINDOW_SECONDS", float, defaults.window_seconds),
        cooldown_seconds=get("COOLDOWN_SECONDS", float, defaults.cooldown_seconds),
        hop_seconds=get("HOP_SECONDS", float, defaults.hop_seconds),
        realtime=get("REALTIME", _bool, defaults.realtime),
        threads=get("THREADS", int, defaults.threads),
        metrics_port=get("METRICS_PORT", int, defaults.metrics_port),
        puppy_name=get("PUPPY_NAME", str.strip, defaults.puppy_name),
        apprise_url=get("APPRISE_URL", str.strip, defaults.apprise_url),
        apprise_password=get("APPRISE_PASSWORD", str.strip, defaults.apprise_password),
        clip_seconds=get("CLIP_SECONDS", float, defaults.clip_seconds),
    )
    if cfg.min_hits < 1:
        raise ValueError("RPMON_MIN_HITS must be >= 1")
    if not cfg.window_seconds > 0:
        raise ValueError("RPMON_WINDOW_SECONDS must be > 0")
    if not cfg.cooldown_seconds >= 0:
        raise ValueError("RPMON_COOLDOWN_SECONDS must be >= 0")
    if not 0 < cfg.hop_seconds <= 0.975:
        raise ValueError("RPMON_HOP_SECONDS must be in (0, 0.975]")
    if not 0 <= cfg.metrics_port <= 65535:
        raise ValueError("RPMON_METRICS_PORT must be in [0, 65535]")
    if not 0 <= cfg.clip_seconds <= 60:
        raise ValueError("RPMON_CLIP_SECONDS must be in [0, 60]")
    if bool(cfg.apprise_url) != bool(cfg.apprise_password):
        raise ValueError("set both RPMON_APPRISE_URL and RPMON_APPRISE_PASSWORD, or neither")
    if cfg.apprise_url and (
        not cfg.apprise_url.startswith(("https://", "http://")) or "@" in cfg.apprise_url
    ):
        raise ValueError("RPMON_APPRISE_URL must be http(s)://HOST/notify, without a login")
    return cfg
