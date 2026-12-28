"""Translate RPMON_SOURCE into ffmpeg input arguments.

Supported forms:
  pulse:<name>    PulseAudio/PipeWire source, e.g. pulse:default (laptop mic)
  alsa:<device>   ALSA capture device, e.g. alsa:hw:1,0 (mic wired to a Pi)
  rtsp://...      RTSP stream (Reolink camera, or the local fake camera)
  http(s)://...   any network stream ffmpeg understands
  <path>          audio/video file (tests, tuning)
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    input_args: tuple[str, ...]
    # Live sources are restarted when ffmpeg exits; files end the run.
    live: bool
    display: str


def parse_source(spec: str, realtime: bool = False) -> Source:
    spec = spec.strip()
    if not spec:
        raise ValueError("audio source is empty")

    if spec.startswith("pulse:"):
        name = spec.removeprefix("pulse:") or "default"
        return Source(("-f", "pulse", "-i", name), live=True, display=spec)

    if spec.startswith("alsa:"):
        dev = spec.removeprefix("alsa:") or "default"
        return Source(("-f", "alsa", "-i", dev), live=True, display=spec)

    if spec.startswith(("rtsp://", "rtsps://")):
        return Source(
            ("-rtsp_transport", "tcp", "-i", spec), live=True, display=redact(spec)
        )

    if spec.startswith(("http://", "https://")):
        return Source(("-i", spec), live=True, display=redact(spec))

    args = ("-re", "-i", spec) if realtime else ("-i", spec)
    return Source(args, live=False, display=spec)


_CREDS = re.compile(r"^([a-z][a-z0-9+.-]*://)[^/@]*@", re.IGNORECASE)


def redact(url: str) -> str:
    """Hide user:password in a URL so it can be logged."""
    return _CREDS.sub(r"\1***@", url)
