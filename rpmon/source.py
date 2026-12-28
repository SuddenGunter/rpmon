"""Translate RPMON_SOURCE into ffmpeg input arguments.

Supported forms:
  pulse:<name>    PulseAudio/PipeWire source, e.g. pulse:default (laptop mic)
  alsa:<device>   ALSA capture device, e.g. alsa:plughw:1,0 (mic wired to a Pi)
  rtsp://...      RTSP stream (Reolink camera, or the local fake camera)
  <scheme>://...  any other network stream ffmpeg understands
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

    scheme, sep, _ = spec.partition("://")
    if sep and scheme.lower() != "file":
        rtsp: tuple[str, ...] = ()
        if scheme.lower() in ("rtsp", "rtsps"):
            # Ask the camera for the audio track only, not the video.
            rtsp = ("-rtsp_transport", "tcp", "-allowed_media_types", "audio")
        display = redact("".join(spec.split()))  # spaces would end the URL
        return Source((*rtsp, "-i", spec), live=True, display=display)

    args = ("-re", "-i", spec) if realtime else ("-i", spec)
    return Source(args, live=False, display=spec)


_USERINFO = re.compile(r"(://).*@")
_QUERY = re.compile(r"(://[^\s?&#]*)[?&#]\S*")


def redact(text: str) -> str:
    """Hide credentials in any URLs in text so it can be logged.

    Errs on the side of hiding too much: everything up to the last "@" (a
    password may itself contain "@" or "/") and the whole query string.
    """
    return _QUERY.sub(r"\1?***", _USERINFO.sub(r"\1***@", text))
