# rpmon

Reolink puppy monitor. Listens to an audio stream, recognises barks, whines
and other noise, and logs when an episode starts and ends.

```
2026-12-28 01:49:17 WARNING START Dog(0.89) Bark(0.74) peak -21 dBFS
2026-12-28 01:50:46 WARNING END after 89s, 131 hits, peak -12 dBFS, top: Dog(0.93) Bark(0.88) Yip(0.61)
```

How it works: ffmpeg reads the source as 16 kHz mono, the audio is cut into
0.975 s windows every 0.5 s, and
[YAMNet](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet)
scores each window. A window is a hit if a watched label reaches its threshold,
or if the audio has been loud for a few seconds even though YAMNet didn't
recognise it. Consecutive hits start an episode; a quiet period ends it.

## Run

```sh
cp .env.example .env          # set RPMON_SOURCE
docker compose up --build rpmon
```

To see the level and top labels of every window, for tuning thresholds:

```sh
docker compose run --rm rpmon --debug
```

All settings are documented in [.env.example](.env.example).

## Audio sources

| `RPMON_SOURCE` | What |
| --- | --- |
| `pulse:default` | laptop mic; list others with `pactl list short sources` |
| `rtsp://localhost:8554/cam` | fake camera, see below |
| `rtsp://USER:PASS@CAMERA_IP:554/h264Preview_01_sub` | Reolink camera with RTSP enabled |
| `alsa:hw:1,0` | mic wired to a Raspberry Pi |
| `/path/to/file.wav` | a recording; must be mounted into the container |

If a live source disconnects, or sends nothing for 10 s, rpmon reconnects.

### No audio, or constant "loud noise"

- `audio source stalled`: that input isn't delivering audio. Pick another one
  from `pactl list short sources`, as `pulse:<name>`.
- `loud noise` all the time in a quiet room: the mic gain is too high. Lower
  it, or raise `RPMON_LOUD_DBFS`.

### Fake camera

Publishes the laptop mic, or a looped file, over RTSP like a real camera would:

```sh
docker compose --profile fake-camera up -d mediamtx
scripts/fake_camera.sh                  # laptop mic (PULSE_SOURCE=<name> to choose)
scripts/fake_camera.sh recordings/a.wav # or a looped file
```

## Tests

```sh
docker build --target test -t rpmon:test . && docker run --rm rpmon:test
```

Or without a container (needs ffmpeg and Python 3.11+ with venv):

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
scripts/fetch_model.sh
.venv/bin/pytest
```

## Raspberry Pi 4

Needs a 64-bit OS. Build on the Pi with `docker compose build`, or
cross-build on a machine with `qemu-user-static`:

```sh
podman build --platform linux/amd64,linux/arm64 --manifest rpmon:latest .
```

For a wired mic, see the comments in [compose.yaml](compose.yaml).
