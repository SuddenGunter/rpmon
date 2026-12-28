#!/bin/sh
# Record the camera's audio to recordings/ for later analysis, as one file per
# hour named by start time. Runs next to rpmon. Ctrl+C to stop.
#
#   scripts/record.sh
#
# Reads the rtsp:// address from RPMON_SOURCE in .env.
set -eu
cd "$(dirname "$0")/.."

URL="$(sed -n 's/^RPMON_SOURCE=//p' .env | tail -n 1)"
case "$URL" in
    rtsp://*) ;;
    *) echo "RPMON_SOURCE in .env is not an rtsp:// address" >&2; exit 1 ;;
esac

OUT="${RECORD_DIR:-recordings}"
mkdir -p "$OUT"
trap 'exit 0' INT TERM

echo "recording to $OUT/ (Ctrl+C to stop)"
while :; do
    # Stores the camera's audio as it is. Matroska files stay readable if the
    # recording is cut off. -timeout (microseconds) ends a frozen connection.
    ffmpeg -hide_banner -loglevel error -nostdin \
        -rtsp_transport tcp -allowed_media_types audio -timeout 10000000 -i "$URL" \
        -c copy -f segment -segment_time "${SEGMENT_SECONDS:-3600}" \
        -reset_timestamps 1 -strftime 1 "$OUT/%Y-%m-%d_%H-%M-%S.mka" 2>&1 |
        sed -u -e 's|://.*@|://***@|' \
            -e 's|\(://[^[:space:]?&#]*\)[?&#][^[:space:]]*|\1?***|g' >&2 || true
    echo "$(date '+%F %T') recording stopped, retrying in 5s" >&2
    sleep 5
done
