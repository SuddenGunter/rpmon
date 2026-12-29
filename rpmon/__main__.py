"""Entry point: python -m rpmon [--debug] [--source SPEC] [--test-notification]."""

from __future__ import annotations

import argparse
import dataclasses
import http.client
import logging
import signal
import sys
import threading
import time

import numpy as np

from . import SAMPLE_RATE, metrics
from . import config as config_mod
from .audio import RecentAudio, encode_opus, stream_windows
from .classifier import YamnetClassifier
from .detector import Detector
from .notify import AppriseNotifier, ConsoleNotifier, Notifier
from .source import parse_source

log = logging.getLogger("rpmon")


def tone() -> bytes:
    """A second of 440 Hz (s16le mono), to stand in for an alert's audio."""
    t = np.arange(SAMPLE_RATE) / SAMPLE_RATE
    return (3000 * np.sin(2 * np.pi * 440 * t)).astype("<i2").tobytes()


def send_test_notification(cfg: config_mod.Config) -> int:
    if not cfg.apprise_url:
        log.error("RPMON_APPRISE_URL is not set")
        return 2
    notifier = AppriseNotifier(cfg.apprise_url, cfg.apprise_password, cfg.puppy_name)
    try:
        # No falling back to text here: this is to find out whether audio works.
        clip = encode_opus(tone()) if cfg.clip_seconds else b""
        notifier.send("rpmon test", "Notifications work.", clip)
    except (OSError, http.client.HTTPException) as e:
        log.error("test notification failed: %s", e)
        return 1
    log.info("test notification sent%s", " with audio" if clip else "")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="rpmon", description=__doc__)
    ap.add_argument("--source", help="override RPMON_SOURCE")
    ap.add_argument("--debug", action="store_true", help="log top labels per window")
    ap.add_argument(
        "--test-notification", action="store_true", help="send a test message to Apprise and exit"
    )
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)-5s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )

    try:
        cfg = config_mod.load()
        if args.test_notification:
            return send_test_notification(cfg)
        if args.source:
            cfg = dataclasses.replace(cfg, source=args.source)
        source = parse_source(cfg.source, realtime=cfg.realtime)
        clf = YamnetClassifier(cfg.model_path, threads=cfg.threads)
        watched = {name: clf.index_of(name) for name in cfg.labels}
    except (ValueError, KeyError, FileNotFoundError) as e:
        log.error("%s", e)
        return 2

    detector = Detector(
        cfg.labels,
        min_hits=cfg.min_hits,
        window_seconds=cfg.window_seconds,
        cooldown_seconds=cfg.cooldown_seconds,
    )
    notifiers: list[Notifier] = [ConsoleNotifier()]
    clip_seconds = 0.0  # audio is only kept if it's going to be sent
    # Not for recordings: nobody should go check the puppy because of those.
    if cfg.apprise_url and source.live:
        notifiers.append(AppriseNotifier(cfg.apprise_url, cfg.apprise_password, cfg.puppy_name))
        clip_seconds = cfg.clip_seconds
        audio = f", with the last {clip_seconds:g} s of audio" if clip_seconds else ""
        log.info("sending notifications to %s%s", cfg.apprise_url, audio)
    recent = RecentAudio(clip_seconds)

    for name in cfg.labels:
        metrics.DETECTIONS.labels(name)  # start at 0
    if cfg.metrics_port and source.live:
        metrics.serve(cfg.metrics_port)

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    log.info("listening for: %s", ", ".join(f"{k}>={v}" for k, v in cfg.labels.items()))
    try:
        for w in stream_windows(source, cfg.hop_seconds, stop, recent=recent):
            # Live: wall-clock seconds, so time spent reconnecting counts.
            # File: position in the file, so results don't depend on speed.
            t = time.monotonic() if source.live else w.offset
            metrics.LEVEL.observe(w.dbfs)
            if w.dbfs < cfg.min_dbfs:
                scores = {}
                log.debug("%6.1f dBFS  (below min, skipped)", w.dbfs)
            else:
                with metrics.CLASSIFY_SECONDS.time():
                    all_scores = clf.scores(w.samples)
                scores = {name: float(all_scores[i]) for name, i in watched.items()}
                for name, score in scores.items():
                    if score >= cfg.labels[name]:
                        metrics.DETECTIONS.labels(name).inc()
                if log.isEnabledFor(logging.DEBUG):
                    top = "  ".join(f"{n}={s:.2f}" for n, s in clf.top(all_scores))
                    log.debug("%6.1f dBFS  %s", w.dbfs, top)
            alert = detector.update(t, w.dbfs, scores)
            if alert:
                metrics.ALERTS.inc()
                pcm = recent.pcm()
                for notifier in notifiers:
                    notifier.notify(alert, pcm)
    except KeyboardInterrupt:
        pass
    except RuntimeError as e:
        log.error("%s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
