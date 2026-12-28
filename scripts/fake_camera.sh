#!/bin/sh
# Publish audio to the local mediamtx RTSP server so rpmon can be tested
# against rtsp://localhost:8554/cam as if it were the Reolink camera.
#
#   scripts/fake_camera.sh                 # laptop mic (pulse default source)
#   scripts/fake_camera.sh path/to/a.wav   # loop a file forever
#
# Needs: docker compose --profile fake-camera up -d mediamtx
set -eu

URL="${FAKE_CAMERA_URL:-rtsp://localhost:8554/cam}"

if [ $# -ge 1 ]; then
    set -- -stream_loop -1 -re -i "$1"
else
    set -- -f pulse -i "${PULSE_SOURCE:-default}"
fi

echo "publishing to $URL (Ctrl+C to stop)"
exec ffmpeg -hide_banner -loglevel warning -nostdin "$@" \
    -vn -ac 1 -ar 16000 -c:a aac -b:a 64k \
    -f rtsp -rtsp_transport tcp "$URL"
