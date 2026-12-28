"""Runs the real model when it is available (scripts/fetch_model.sh)."""

import os
from pathlib import Path

import numpy as np
import pytest

from rpmon import SAMPLE_RATE, WINDOW_SAMPLES
from rpmon.config import DEFAULT_LABELS

MODEL = Path(os.environ.get("RPMON_MODEL", "models/yamnet.tflite"))
pytestmark = pytest.mark.skipif(not MODEL.exists(), reason="model not downloaded")


@pytest.fixture(scope="module")
def clf():
    pytest.importorskip("ai_edge_litert")
    from rpmon.classifier import YamnetClassifier

    return YamnetClassifier(MODEL)


def test_labels_embedded_in_model(clf):
    assert len(clf.labels) == 521
    assert clf.labels[0] == "Speech"


def test_default_labels_exist(clf):
    for name in DEFAULT_LABELS:
        clf.index_of(name)


def test_unknown_label(clf):
    with pytest.raises(KeyError):
        clf.index_of("Kazoo solo")


def test_silence_is_not_a_dog(clf):
    scores = clf.scores(np.zeros(WINDOW_SAMPLES, dtype=np.float32))
    assert scores.shape == (521,)
    assert clf.top(scores, 1)[0][0] == "Silence"
    assert scores[clf.index_of("Bark")] < 0.1


def test_pure_tone_is_not_a_dog(clf):
    t = np.arange(WINDOW_SAMPLES) / SAMPLE_RATE
    tone = (0.5 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    scores = clf.scores(tone)
    assert scores[clf.index_of("Bark")] < 0.2


def test_wrong_window_size(clf):
    with pytest.raises(ValueError):
        clf.scores(np.zeros(100, dtype=np.float32))
