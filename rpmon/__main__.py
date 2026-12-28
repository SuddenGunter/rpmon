"""Entry point: python -m rpmon [--debug] [--source SPEC]."""

from __future__ import annotations

import argparse
import dataclasses
import logging
import signal
import sys
import threading
import time

from . import config as config_mod
from .audio import stream_windows
from .classifier import YamnetClassifier
from .detector import Detector
from .notify import ConsoleNotifier
from .source import parse_source

log = logging.getLogger("rpmon")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="rpmon", description=__doc__)
    ap.add_argument("--source", help="override RPMON_SOURCE")
    ap.add_argument("--debug", action="store_true", help="log top labels per window")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)-5s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )

    try:
        cfg = config_mod.load()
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
        loud_dbfs=cfg.loud_dbfs,
        loud_seconds=cfg.loud_seconds,
        min_hits=cfg.min_hits,
        quiet_seconds=cfg.quiet_seconds,
    )
    notifier = ConsoleNotifier()

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    log.info("listening for: %s", ", ".join(f"{k}>={v}" for k, v in cfg.labels.items()))
    t = 0.0
    try:
        for w in stream_windows(source, cfg.hop_seconds, stop):
            # Live: wall-clock seconds, so reconnect gaps count as quiet time.
            # File: position in the file, so results don't depend on speed.
            t = time.monotonic() if source.live else w.offset
            if w.dbfs < cfg.min_dbfs:
                scores = {}
                log.debug("%6.1f dBFS  (below min, skipped)", w.dbfs)
            else:
                all_scores = clf.scores(w.samples)
                scores = {name: float(all_scores[i]) for name, i in watched.items()}
                if log.isEnabledFor(logging.DEBUG):
                    top = "  ".join(f"{n}={s:.2f}" for n, s in clf.top(all_scores))
                    log.debug("%6.1f dBFS  %s", w.dbfs, top)
            for event in detector.update(t, w.dbfs, scores):
                notifier.notify(event)
    except KeyboardInterrupt:
        pass
    except RuntimeError as e:
        log.error("%s", e)
        return 1
    finally:
        for event in detector.flush(time.monotonic() if source.live else t):
            notifier.notify(event)
    return 0


if __name__ == "__main__":
    sys.exit(main())
