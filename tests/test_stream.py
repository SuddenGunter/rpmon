"""stream_windows against fake ffmpeg processes (no real audio devices)."""

import os
import subprocess
import sys
import threading
import time
from array import array

import pytest
from prometheus_client import REGISTRY

from rpmon import audio
from rpmon.audio import RecentAudio, read_chunks, stream_windows
from rpmon.source import Source, parse_source

ONE_WINDOW = "import sys; sys.stdout.buffer.write(bytes(31200)); sys.stdout.flush()"
LIVE = Source((), live=True, display="fake")
FILE = Source((), live=False, display="fake")


@pytest.fixture
def fake_ffmpeg(monkeypatch):
    def use(code):
        monkeypatch.setattr(audio, "ffmpeg_command", lambda _: [sys.executable, "-c", code])

    return use


def test_read_chunks_raises_on_stall():
    r, w = os.pipe()
    try:
        os.write(w, b"abcd")
        chunks = read_chunks(r, threading.Event(), stall_seconds=0.1, poll_seconds=0.02)
        assert next(chunks) == b"abcd"
        with pytest.raises(TimeoutError):
            next(chunks)
    finally:
        os.close(r)
        os.close(w)


def test_stop_interrupts_a_silent_source(fake_ffmpeg):
    fake_ffmpeg("import time; time.sleep(60)")
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    started = time.monotonic()
    assert list(stream_windows(LIVE, stop=stop)) == []
    assert time.monotonic() - started < 5


def test_live_source_reconnects_after_exit(fake_ffmpeg):
    fake_ffmpeg(ONE_WINDOW)
    stream = stream_windows(LIVE, max_backoff=0.05)
    # Each fake process yields exactly one window, so a second one proves
    # that ffmpeg was restarted.
    lost = REGISTRY.get_sample_value("rpmon_source_reconnects_total")
    assert [next(stream).offset, next(stream).offset] == [0.0, 0.0]
    assert REGISTRY.get_sample_value("rpmon_source_reconnects_total") == lost + 1
    assert REGISTRY.get_sample_value("rpmon_source_up") == 1
    stream.close()
    assert REGISTRY.get_sample_value("rpmon_source_up") == 0


def test_live_source_reconnects_after_stall(fake_ffmpeg):
    fake_ffmpeg(ONE_WINDOW + "; import time; time.sleep(60)")
    stream = stream_windows(LIVE, max_backoff=0.05, stall_seconds=0.1)
    assert [next(stream).offset, next(stream).offset] == [0.0, 0.0]
    stream.close()


def test_file_source_ends(fake_ffmpeg):
    fake_ffmpeg(ONE_WINDOW)
    assert len(list(stream_windows(FILE))) == 1


def test_file_source_failure_raises(fake_ffmpeg):
    fake_ffmpeg("raise SystemExit(3)")
    with pytest.raises(RuntimeError, match="exit 3"):
        list(stream_windows(FILE))


def test_ffmpeg_is_stopped_when_stream_is_closed(fake_ffmpeg, monkeypatch):
    procs = []
    real_popen = subprocess.Popen

    def popen(*a, **kw):
        procs.append(real_popen(*a, **kw))
        return procs[-1]

    monkeypatch.setattr(audio.subprocess, "Popen", popen)
    fake_ffmpeg(ONE_WINDOW + "; import time; time.sleep(60)")
    stream = stream_windows(LIVE)
    next(stream)
    stream.close()
    assert procs[0].poll() is not None


@pytest.mark.parametrize("ending", ["raise SystemExit(3)", "import time; time.sleep(60)"])
def test_partly_read_file_raises(fake_ffmpeg, ending):
    fake_ffmpeg(ONE_WINDOW + "; " + ending)
    stream = stream_windows(FILE, stall_seconds=0.2)
    next(stream)
    with pytest.raises(RuntimeError):
        next(stream)


def test_ffmpeg_errors_are_logged_without_credentials(fake_ffmpeg, caplog):
    url = "rtsp://admin:pa ss@cam/x"  # the space defeats URL matching alone
    source = parse_source(url)
    fake_ffmpeg(f"import sys; sys.stderr.write('cannot open {url}: refused'); " + ONE_WINDOW)
    stream = stream_windows(source, max_backoff=0.05)
    with caplog.at_level("INFO"):
        next(stream), next(stream)  # the second one means the first process is done
    stream.close()
    assert "ffmpeg: cannot open" in caplog.text
    assert "refused" in caplog.text
    assert "admin" not in caplog.text and "pa ss" not in caplog.text


def test_recent_audio_is_the_end_of_the_stream(fake_ffmpeg):
    # Samples that count up, so that repeats or gaps would show.
    fake_ffmpeg(
        "import array, sys; sys.stdout.buffer.write(array.array('h', range(20000)).tobytes())"
    )
    recent = RecentAudio(1.0)
    assert len(list(stream_windows(FILE, recent=recent))) == 1
    assert recent.pcm() == array("h", range(4000, 20000)).tobytes()


def test_recent_audio_does_not_span_a_reconnect(fake_ffmpeg):
    fake_ffmpeg(ONE_WINDOW)
    recent = RecentAudio(5.0)
    stream = stream_windows(LIVE, max_backoff=0.05, recent=recent)
    next(stream)
    assert len(recent.pcm()) == 31200
    next(stream)  # from a restarted ffmpeg
    assert len(recent.pcm()) == 31200
    stream.close()
