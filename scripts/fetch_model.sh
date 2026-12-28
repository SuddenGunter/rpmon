#!/bin/sh
# Download the YAMNet classification model (TFLite, with the label list
# embedded as metadata) and verify its checksum.
#
# Usage: scripts/fetch_model.sh [dest_dir]   (default: ./models)
set -eu

DEST="${1:-models}"
URL="https://tfhub.dev/google/lite-model/yamnet/classification/tflite/1?lite-format=tflite"
SHA256="10c95ea3eb9a7bb4cb8bddf6feb023250381008177ac162ce169694d05c317de"
OUT="$DEST/yamnet.tflite"

mkdir -p "$DEST"
if [ -f "$OUT" ] && echo "$SHA256  $OUT" | sha256sum -c - >/dev/null 2>&1; then
    echo "model already present: $OUT"
    exit 0
fi

echo "downloading YAMNet model -> $OUT"
curl -fsSL --retry 3 -o "$OUT.tmp" "$URL"
echo "$SHA256  $OUT.tmp" | sha256sum -c -
mv "$OUT.tmp" "$OUT"
