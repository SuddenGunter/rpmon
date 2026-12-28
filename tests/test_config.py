from pathlib import Path

import pytest

from rpmon.config import DEFAULT_LABELS, DEFAULT_THRESHOLD, load, parse_labels


def test_defaults():
    cfg = load({})
    assert cfg.source == "pulse:default"
    assert cfg.labels == DEFAULT_LABELS
    assert cfg.min_hits == 2
    assert cfg.model_path == Path("models/yamnet.tflite")
    assert cfg.threads is None


def test_env_overrides():
    cfg = load(
        {
            "RPMON_SOURCE": "alsa:hw:1,0",
            "RPMON_MIN_DBFS": "-40",
            "RPMON_LOUD_SECONDS": "1.5",
            "RPMON_MIN_HITS": "3",
            "RPMON_REALTIME": "yes",
            "RPMON_THREADS": "2",
            "RPMON_LABELS": "Bark:0.7",
        }
    )
    assert cfg.source == "alsa:hw:1,0"
    assert cfg.min_dbfs == -40
    assert cfg.loud_seconds == 1.5
    assert cfg.min_hits == 3
    assert cfg.realtime is True
    assert cfg.threads == 2
    assert cfg.labels == {"Bark": 0.7}


def test_blank_values_fall_back_to_defaults():
    assert load({"RPMON_MIN_HITS": "  "}).min_hits == 2


def test_bad_number_names_variable():
    with pytest.raises(ValueError, match="RPMON_MIN_DBFS"):
        load({"RPMON_MIN_DBFS": "loud"})


def test_min_hits_must_be_positive():
    with pytest.raises(ValueError):
        load({"RPMON_MIN_HITS": "0"})


def test_parse_labels_with_commas_and_default_threshold():
    labels = parse_labels("Bark:0.5; Crying, sobbing:0.4 ;Whimper (dog);")
    assert labels == {
        "Bark": 0.5,
        "Crying, sobbing": 0.4,
        "Whimper (dog)": DEFAULT_THRESHOLD,
    }


@pytest.mark.parametrize("spec", ["", ";;", "Bark:high", "Bark:1.5", ":0.5"])
def test_parse_labels_rejects_bad_input(spec):
    with pytest.raises(ValueError):
        parse_labels(spec)
