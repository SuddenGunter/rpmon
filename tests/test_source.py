import pytest

from rpmon.source import parse_source, redact


def test_pulse_default():
    s = parse_source("pulse:default")
    assert s.input_args == ("-f", "pulse", "-i", "default")
    assert s.live


def test_pulse_empty_name_means_default():
    assert parse_source("pulse:").input_args == ("-f", "pulse", "-i", "default")


def test_alsa_device_keeps_colons_and_commas():
    s = parse_source("alsa:hw:1,0")
    assert s.input_args == ("-f", "alsa", "-i", "hw:1,0")
    assert s.live


def test_rtsp_uses_tcp_audio_only_and_redacts_display():
    url = "rtsp://admin:s3cret@192.168.1.50:554/h264Preview_01_sub"
    s = parse_source(url)
    assert s.input_args == (
        "-rtsp_transport", "tcp", "-allowed_media_types", "audio", "-i", url
    )
    assert s.live
    assert "s3cret" not in s.display
    assert s.display == "rtsp://***@192.168.1.50:554/h264Preview_01_sub"


def test_other_network_schemes_are_live_and_redacted():
    s = parse_source("rtmp://cam/b?user=admin&password=s3cret")
    assert s.input_args == ("-i", "rtmp://cam/b?user=admin&password=s3cret")
    assert s.live
    assert s.display == "rtmp://cam/b?***"


def test_file_url_is_not_live():
    assert not parse_source("file:///a.wav").live


def test_file_is_not_live():
    s = parse_source("recordings/bark.wav")
    assert s.input_args == ("-i", "recordings/bark.wav")
    assert not s.live


def test_file_realtime_adds_re():
    assert parse_source("a.wav", realtime=True).input_args == ("-re", "-i", "a.wav")


@pytest.mark.parametrize(
    "spec",
    [
        "rtsp:/admin:s3cret@192.168.1.50/x",
        "rtsp//admin:s3cret@192.168.1.50/x",
        "rtsp:admin:s3cret@192.168.1.50/x",
        "admin:s3cret@192.168.1.50/x",
        "http:/192.168.1.50/flv?password=s3cret",
    ],
)
def test_mistyped_address_rejected_without_repeating_it(spec):
    with pytest.raises(ValueError, match="mistyped") as e:
        parse_source(spec)
    assert "s3cret" not in str(e.value)


@pytest.mark.parametrize("spec", ["/recordings/2026-12-28_12-46-16.mka", "12:30.wav", "a@b.wav"])
def test_ordinary_file_names_accepted(spec):
    assert parse_source(spec).input_args == ("-i", spec)


def test_empty_source_rejected():
    with pytest.raises(ValueError):
        parse_source("  ")


@pytest.mark.parametrize(
    "url, expected",
    [
        ("rtsp://u:p@h/x", "rtsp://***@h/x"),
        ("rtsp://h:554/x", "rtsp://h:554/x"),
        ("https://user@h/x", "https://***@h/x"),
        ("rtsp://u:p@ss@h/x", "rtsp://***@h/x"),
        ("rtsp://u:p/s?s@h/x", "rtsp://***@h/x"),
        ("http://h/flv?user=u&password=p", "http://h/flv?***"),
        ("http://h/x?mail=a@b&password=p", "http://***@b?***"),
        ("Error opening rtsp://u:p@h/x: refused", "Error opening rtsp://***@h/x: refused"),
        ("no url here? a@b", "no url here? a@b"),
    ],
)
def test_redact(url, expected):
    assert redact(url) == expected
