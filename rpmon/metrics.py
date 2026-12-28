"""Prometheus metrics, served on /metrics for live sources.

The client library adds the standard python_* and process_* metrics itself.
"""

from __future__ import annotations

import logging

from prometheus_client import (
    Counter,
    Gauge,
    Histogram,
    Summary,
    disable_created_metrics,
    start_http_server,
)

log = logging.getLogger("rpmon.metrics")

disable_created_metrics()  # an extra series per counter that nobody needs

DETECTIONS = Counter(
    "rpmon_detections_total",
    "Audio windows in which a watched YAMNet label reached its threshold. "
    "One sound can match several labels.",
    ["label"],
)
ALERTS = Counter("rpmon_alerts_total", "Alerts raised.")
NOTIFICATIONS = Counter(
    "rpmon_notifications_total", "Phone notifications, by final result.", ["result"]
)
SOURCE_UP = Gauge("rpmon_source_up", "1 while audio is arriving, 0 while (re)connecting.")
SOURCE_RECONNECTS = Counter("rpmon_source_reconnects_total", "Times the audio source was lost.")
LEVEL = Histogram(
    "rpmon_level_dbfs",
    "Loudness of each audio window. The count is the number of windows heard.",
    buckets=(-70, -60, -50, -40, -30, -20, -10),
)
CLASSIFY_SECONDS = Summary("rpmon_classify_seconds", "Time YAMNet took per audio window.")

# Start at 0, so that Prometheus sees the first event as an increase.
for _result in ("sent", "failed"):
    NOTIFICATIONS.labels(_result)


def serve(port: int) -> None:
    try:
        start_http_server(port)
    except OSError as e:
        # E.g. a second rpmon on the same host. Listening matters more.
        log.warning("no metrics, can't listen on port %d: %s", port, e)
    else:
        log.info("serving metrics on port %d", port)
