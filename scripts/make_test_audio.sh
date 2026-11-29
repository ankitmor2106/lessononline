#!/usr/bin/env bash
set -euo pipefail

OUT="${1:-assets/sample/narration.wav}"
mkdir -p "$(dirname "$OUT")"
if ! command -v espeak-ng >/dev/null 2>&1; then
  echo "espeak-ng is required to generate the deterministic test narration" >&2
  exit 1
fi
espeak-ng -v en -s 135 -w "$OUT" "The distance is twelve meters. Time is three seconds. Velocity equals distance divided by time. Therefore velocity is four meters per second."
