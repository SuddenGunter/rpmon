import subprocess

import numpy as np
import pytest

from rpmon import SAMPLE_RATE, WINDOW_SAMPLES
from rpmon.audio import (
    DBFS_FLOOR,
    RecentAudio,
    Windower,
    dbfs,
    encode_opus,
    ffmpeg_command,
    pcm16_to_float,
)
from rpmon.source import parse_source

HOP = SAMPLE_RATE // 2


def test_pcm16_to_float():
    data = np.array([0, 16384, -32768, 32767], dtype="<i2").tobytes()
    out = pcm16_to_float(data)
    assert out.dtype == np.float32
    np.testing.assert_allclose(out, [0.0, 0.5, -1.0, 32767 / 32768])


def test_dbfs_silence_is_floor():
    assert dbfs(np.zeros(1000, dtype=np.float32)) == DBFS_FLOOR
    assert dbfs(np.zeros(0, dtype=np.float32)) == DBFS_FLOOR


def test_dbfs_full_scale_sine_is_about_minus_3():
    t = np.arange(SAMPLE_RATE) / SAMPLE_RATE
    sine = np.sin(2 * np.pi * 440 * t).astype(np.float32)
    assert dbfs(sine) == pytest.approx(-3.01, abs=0.05)
    assert dbfs(0.1 * sine) == pytest.approx(-23.01, abs=0.05)


def test_no_window_until_enough_samples():
    w = Windower()
    assert w.feed(np.zeros(WINDOW_SAMPLES - 1, dtype=np.float32)) == []
    out = w.feed(np.zeros(1, dtype=np.float32))
    assert len(out) == 1
    assert out[0].samples.shape == (WINDOW_SAMPLES,)
    assert out[0].offset == 0.0


def test_windows_overlap_by_hop_across_chunks():
    signal = np.arange(SAMPLE_RATE * 3, dtype=np.float32)
    w = Windower(hop=HOP)
    windows = []
    for chunk in np.array_split(signal, 37):  # odd chunk sizes
        windows.extend(w.feed(chunk))

    # 3 s of audio: windows start at 0, 0.5, ..., while start + 0.975 s fits.
    expected = (len(signal) - WINDOW_SAMPLES) // HOP + 1
    assert len(windows) == expected
    for i, win in enumerate(windows):
        assert win.offset == pytest.approx(i * 0.5)
        assert win.samples[0] == i * HOP
        assert win.samples[-1] == i * HOP + WINDOW_SAMPLES - 1


def test_window_carries_level():
    w = Windower()
    out = w.feed(np.full(WINDOW_SAMPLES, 0.5, dtype=np.float32))
    assert out[0].dbfs == pytest.approx(20 * np.log10(0.5))


def test_bad_hop_rejected():
    with pytest.raises(ValueError):
        Windower(hop=0)
    with pytest.raises(ValueError):
        Windower(hop=WINDOW_SAMPLES + 1)


def test_ffmpeg_command_outputs_16k_mono_pcm():
    cmd = ffmpeg_command(parse_source("pulse:default"))
    assert cmd[0] == "ffmpeg"
    joined = " ".join(cmd)
    assert "-f pulse -i default" in joined
    assert joined.endswith("-vn -ac 1 -ar 16000 -f s16le -")


def test_recent_audio_keeps_the_last_seconds():
    data = np.arange(-20000, 20000, dtype="<i2").tobytes()
    recent = RecentAudio(1.0)
    recent.add(data[:100])
    assert recent.pcm() == data[:100]  # less than there is room for
    for i in range(100, len(data), 3000):
        recent.add(data[i : i + 3000])
    assert recent.pcm() == data[-2 * SAMPLE_RATE :]
    recent.clear()
    assert recent.pcm() == b""


def test_recent_audio_of_no_length_keeps_nothing():
    recent = RecentAudio(0)
    recent.add(bytes(3200))
    assert recent.pcm() == b""


# Runs the real ffmpeg, so that a build without the Opus encoder fails here.
def test_encode_opus():
    t = np.arange(2 * SAMPLE_RATE) / SAMPLE_RATE
    pcm = (8000 * np.sin(2 * np.pi * 440 * t)).astype("<i2").tobytes()
    clip = encode_opus(pcm)
    assert clip.startswith(b"OggS") and b"OpusHead" in clip
    assert len(clip) < len(pcm) / 4

    decode = ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-ar", str(SAMPLE_RATE)]
    out = subprocess.run(
        [*decode, "-f", "s16le", "pipe:1"], input=clip, capture_output=True, check=True
    ).stdout
    assert len(out) / 2 / SAMPLE_RATE == pytest.approx(2.0, abs=0.05)


def test_encode_opus_reports_what_ffmpeg_said(monkeypatch):
    def fail(cmd, **kwargs):
        raise subprocess.CalledProcessError(1, cmd, stderr=b"Unknown encoder 'libopus'\n")

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(OSError, match="ffmpeg: Unknown encoder 'libopus'"):
        encode_opus(bytes(3200))
