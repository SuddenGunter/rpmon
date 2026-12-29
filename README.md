# rpmon

Reolink puppy monitor. Listens to an audio stream, recognises barks,
whines and howls, and tells you to go check the puppy.

```
2026-12-28 03:12:40 WARNING ALERT check the puppy: Dog(0.89), Bark(0.74), peak -21 dBFS
```

How it works: ffmpeg converts any source to the 16 kHz mono that
[YAMNet](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet)
expects. The audio is cut into 0.975 s windows every 0.5 s, and YAMNet scores
each one. A window is a hit if a watched label reaches its threshold. Four hits
within 10 s raise an alert, so a single bark doesn't. After an alert rpmon stays
silent for 5 minutes, then alerts again if the puppy is still at it.

## Run

```sh
cp .env.example .env          # set RPMON_SOURCE; remove COMPOSE_FILE if it isn't the laptop mic
docker compose up --build rpmon
```

To see the level and top labels of every window, for tuning thresholds:

```sh
docker compose run --rm rpmon --debug
```

All settings are documented in [.env.example](.env.example).

## Notifications

Alerts always go to the log. To get them on your phone too, point rpmon at an
[Apprise API](https://github.com/caronc/apprise-api) server in `.env`:

```sh
RPMON_APPRISE_URL=https://apprise.example.com/notify
RPMON_APPRISE_PASSWORD=...   # APPRISE_PASSWORD of the server; the user is "notify"
RPMON_PUPPY_NAME=Rex         # optional
```

Then check that a message arrives:

```sh
docker compose run --rm rpmon --test-notification
```

The message says what was heard, e.g. "🐶 Rex is awake: Rex just barked and
whined". The log has the exact labels and scores.

It comes with the last 5 s of audio before the alert, which Telegram plays as a
voice message. `RPMON_CLIP_SECONDS` changes the length, and `0` sends text only.

**Privacy:** the audio is whatever the mic heard, people talking included. It
leaves your network and stays in the chat history. rpmon keeps it in memory
only; Apprise holds the file while it sends it.

Failed sends are retried for about 2 minutes while rpmon keeps listening. Only
the first try carries the audio, so that a rejected file can't block the text.
Analysing a recording never sends notifications.

## Metrics

While listening to a live source, rpmon serves Prometheus metrics at
`http://HOST:9999/metrics`. There is no login, so anyone on the network can read
them. `RPMON_METRICS_PORT` changes the port; `0` turns it off.

| Metric | What |
| --- | --- |
| `rpmon_detections_total{label}` | windows (one every 0.5 s) with that sound, e.g. `Bark` |
| `rpmon_alerts_total` | alerts raised, at most one per cooldown |
| `rpmon_notifications_total{result}` | phone notifications `sent` or `failed` |
| `rpmon_source_up` | 1 while audio is arriving |
| `rpmon_source_reconnects_total` | times the audio source was lost |
| `rpmon_level_dbfs` | histogram of loudness |
| `rpmon_classify_seconds` | time YAMNet takes per window |

Plus the standard `process_*` and `python_*` ones, which don't include ffmpeg.

Queries to start a dashboard with:

```promql
sum by (label) (increase(rpmon_detections_total[5m]))        # what she's doing
sum(increase(rpmon_detections_total[10m])) > bool 0          # 1 noisy, 0 quiet
increase(rpmon_alerts_total[1d])                             # wake-ups per day, roughly
min_over_time(rpmon_source_up[5m]) == 0                      # rpmon lost the audio for a while
```

"Quiet" isn't always asleep: she may be awake and silent, or not in the room.

## Audio sources

| `RPMON_SOURCE` | What |
| --- | --- |
| `pulse:default` | laptop mic; list others with `pactl list short sources` |
| `rtsp://localhost:8554/cam` | fake camera, see below |
| `rtsp://USER:PASS@CAMERA_IP:554/h264Preview_01_sub` | Reolink camera with RTSP enabled |
| `alsa:plughw:1,0` | mic wired to a Raspberry Pi |
| `/path/to/file.wav` | a recording, see below |

For a Reolink camera, use the `sub` stream: on the Lumus Pro its audio is the same
16 kHz mono as on `main`. rpmon requests only the audio track. ONVIF isn't needed.
Characters like `@` and `$` in the password must be percent-encoded (`%40`, `%24`).

If a live source disconnects, or sends nothing for 10 s, rpmon reconnects.

To record the camera while rpmon runs, one file per hour in `recordings/`
(ignored by git, about 15 MB per hour):

```sh
systemd-inhibit --what=idle:sleep scripts/record.sh   # keeps the laptop awake
```

To analyse a recording once:

```sh
docker compose run --rm -v "$PWD/recordings:/recordings:ro" rpmon --debug --source /recordings/FILE.mka
```

### No audio

- `audio source stalled`: that input isn't delivering audio. Pick another one
  from `pactl list short sources`, as `pulse:<name>`.
- `Connection refused` or `Access denied` for a `pulse:` source: check that
  `.env` has the `COMPOSE_FILE` line. This is tested with rootless podman and
  PipeWire. A host running PulseAudio itself, or Docker instead of podman, may
  also need its cookie mounted and `PULSE_COOKIE` set.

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

## Release

Pushing any git tag runs the tests on x86 and arm64, then publishes an image for
both to GitHub's registry, named after the tag:

```sh
git tag v0.1.0 && git push origin v0.1.0   # ghcr.io/suddengunter/rpmon:v0.1.0 and :latest
```

## Raspberry Pi 4

Needs a 64-bit OS.

```sh
docker run -d --name rpmon --restart unless-stopped --network host --env-file .env \
  ghcr.io/suddengunter/rpmon:latest
```

For a wired mic, add `--device /dev/snd --group-add audio`.

To build it yourself, run `docker compose build` on the Pi.
