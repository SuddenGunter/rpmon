"""Pull audio through ffmpeg and cut it into YAMNet-sized windows."""

from __future__ import annotations

import logging
import os
import select
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import IO, Iterator

import numpy as np

from . import SAMPLE_RATE, WINDOW_SAMPLES, metrics
from .source import Source, redact

log = logging.getLogger(__name__)

DBFS_FLOOR = -120.0
CHUNK_BYTES = 3200  # 0.1 s of s16le mono at 16 kHz


@dataclass(frozen=True)
class Window:
    samples: np.ndarray  # float32, shape (WINDOW_SAMPLES,), range [-1, 1]
    offset: float  # seconds since the start of the stream (this connection)
    dbfs: float


def pcm16_to_float(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def dbfs(samples: np.ndarray) -> float:
    """RMS level in dBFS (a full-scale sine is about -3 dBFS)."""
    if samples.size == 0:
        return DBFS_FLOOR
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    if rms <= 0.0:
        return DBFS_FLOOR
    return max(DBFS_FLOOR, 20.0 * np.log10(rms))


class Windower:
    """Turns a stream of samples into overlapping fixed-size windows."""

    def __init__(self, window: int = WINDOW_SAMPLES, hop: int = SAMPLE_RATE // 2):
        if not 0 < hop <= window:
            raise ValueError("hop must be in (0, window]")
        self.window = window
        self.hop = hop
        self._buf = np.zeros(0, dtype=np.float32)
        self._consumed = 0  # samples dropped from the front of _buf so far

    def feed(self, samples: np.ndarray) -> list[Window]:
        self._buf = np.concatenate([self._buf, samples.astype(np.float32, copy=False)])
        out: list[Window] = []
        start = 0
        while len(self._buf) - start >= self.window:
            w = self._buf[start : start + self.window].copy()
            out.append(Window(w, (self._consumed + start) / SAMPLE_RATE, dbfs(w)))
            start += self.hop
        if start:
            self._buf = self._buf[start:]
            self._consumed += start
        return out


class RecentAudio:
    """The last `seconds` of the stream, as ffmpeg delivers it (s16le mono)."""

    def __init__(self, seconds: float):
        self._size = 2 * int(seconds * SAMPLE_RATE)  # 2 bytes per sample
        self._pcm = bytearray()

    def add(self, pcm: bytes) -> None:
        self._pcm += pcm
        del self._pcm[: max(0, len(self._pcm) - self._size)]

    def clear(self) -> None:
        self._pcm.clear()

    def pcm(self) -> bytes:
        return bytes(self._pcm)


def encode_opus(pcm: bytes) -> bytes:
    """Compress s16le mono to Ogg/Opus, which Telegram plays as a voice message.

    The audio only goes through pipes, never to disk. Raises OSError.
    """
    cmd = [
        *("ffmpeg", "-hide_banner", "-loglevel", "error"),
        *("-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "pipe:0"),
        *("-c:a", "libopus", "-b:a", "32k", "-f", "ogg", "pipe:1"),
    ]
    try:
        return subprocess.run(cmd, input=pcm, capture_output=True, check=True, timeout=10).stdout
    except subprocess.CalledProcessError as e:
        raise OSError(f"ffmpeg: {e.stderr.decode('utf-8', 'replace').strip()}") from None
    except subprocess.TimeoutExpired:
        raise OSError("ffmpeg timed out") from None


def ffmpeg_command(source: Source) -> list[str]:
    return [
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        *source.input_args,
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "-",
    ]


def read_chunks(
    fd: int, stop: threading.Event, stall_seconds: float, poll_seconds: float = 0.5
) -> Iterator[bytes]:
    """Yield data from fd until EOF or stop.

    Raises TimeoutError after stall_seconds without data. A plain blocking
    read would hang forever on a dead connection and ignore SIGTERM.
    """
    last_data = time.monotonic()
    while not stop.is_set():
        ready, _, _ = select.select([fd], [], [], poll_seconds)
        if ready:
            data = os.read(fd, CHUNK_BYTES)
            if not data:
                return
            yield data
            last_data = time.monotonic()
        elif time.monotonic() - last_data >= stall_seconds:
            raise TimeoutError(f"no audio for {stall_seconds:.0f}s")


def log_ffmpeg_errors(stderr: IO[bytes], source: Source) -> None:
    """Log ffmpeg's messages without the credentials it prints in URLs."""
    spec = source.input_args[-1] if source.input_args else ""
    with stderr:
        for raw in stderr:
            line = raw.decode("utf-8", "replace").rstrip()
            if spec:
                line = line.replace(spec, source.display)
            if line:
                log.warning("ffmpeg: %s", redact(line))


def stream_windows(
    source: Source,
    hop_seconds: float = 0.5,
    stop: threading.Event | None = None,
    max_backoff: float = 30.0,
    stall_seconds: float = 10.0,
    recent: RecentAudio | None = None,
) -> Iterator[Window]:
    """Yield windows forever (live sources) or until the file ends.

    A live source whose ffmpeg exits (camera reboot) or stops delivering
    audio for stall_seconds (WiFi drop) is restarted with exponential backoff.
    A file that can't be read to the end raises RuntimeError.

    recent, if given, holds the latest audio of the current connection.
    """
    stop = stop or threading.Event()
    recent = recent or RecentAudio(0)
    hop = int(round(hop_seconds * SAMPLE_RATE))
    first_backoff = min(1.0, max_backoff)
    backoff = first_backoff
    cmd = ffmpeg_command(source)

    while not stop.is_set():
        log.info("opening audio source %s", source.display)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdout is not None and proc.stderr is not None
        errors = threading.Thread(
            target=log_ffmpeg_errors, args=(proc.stderr, source), daemon=True
        )
        errors.start()
        stalled = False
        windower = Windower(hop=hop)
        recent.clear()  # don't splice audio from before an outage
        got_data = False
        pending = b""
        try:
            for chunk in read_chunks(proc.stdout.fileno(), stop, stall_seconds):
                if not got_data:
                    log.info("receiving audio")
                    metrics.SOURCE_UP.set(1)
                    got_data = True
                    backoff = first_backoff
                chunk = pending + chunk
                cut = len(chunk) - (len(chunk) % 2)
                chunk, pending = chunk[:cut], chunk[cut:]
                recent.add(chunk)
                yield from windower.feed(pcm16_to_float(chunk))
            if not stop.is_set():
                # EOF: ffmpeg is exiting on its own, so keep its exit code.
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        except TimeoutError as e:
            stalled = True
            log.warning("audio source stalled: %s", e)
        finally:
            metrics.SOURCE_UP.set(0)
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            proc.stdout.close()
            errors.join(timeout=2)

        if stop.is_set():
            return
        if not source.live:
            if stalled:
                raise RuntimeError("stopped before the end of the file: no audio")
            if proc.returncode != 0:
                raise RuntimeError(f"ffmpeg failed (exit {proc.returncode})")
            return

        metrics.SOURCE_RECONNECTS.inc()
        log.warning(
            "audio source ended (ffmpeg exit %s), reconnecting in %.0fs",
            proc.returncode,
            backoff,
        )
        stop.wait(backoff)
        backoff = min(backoff * 2, max_backoff)
