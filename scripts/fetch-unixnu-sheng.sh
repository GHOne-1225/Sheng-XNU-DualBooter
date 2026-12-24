#!/usr/bin/env bash
# Fetch the latest UniXNU-sheng repository (including submodules) into a fresh directory.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  echo "usage: $0 <destination-dir> [ref]" >&2
  exit 2
fi

DEST="$1"
REF="${2:-main}"
URL="${UNIXNU_SHENG_URL:-https://github.com/UniXNU/UniXNU-sheng.git}"

case "$DEST" in
  ""|"/"|"."|"..")
    echo "refusing unsafe destination: '$DEST'" >&2
    exit 2
    ;;
esac
if [ -e "$DEST" ] && { [ ! -d "$DEST" ] || { [ -n "$(ls -A "$DEST" 2>/dev/null)" ] && [ ! -e "$DEST/.git" ]; }; }; then
  echo "refusing to replace non-checkout directory: $DEST" >&2
  exit 2
fi

mkdir -p "$(dirname "$DEST")"
DEST_ABS="$(cd "$(dirname "$DEST")" && pwd)/$(basename "$DEST")"
SCRIPT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
case "$SCRIPT_ROOT/" in
  "$DEST_ABS"/*)
    echo "refusing to replace this repository or its parent: $DEST" >&2
    exit 2
    ;;
esac
CACHE_SAVE=""
if [ -d "$DEST/.cache" ]; then
  CACHE_SAVE="${DEST_ABS}.cache-save.$$"
  rm -rf -- "$CACHE_SAVE"
  mv "$DEST/.cache" "$CACHE_SAVE"
fi
rm -rf -- "$DEST"
mkdir -p "$DEST"

git -C "$DEST" init -q
git -C "$DEST" remote add origin "$URL"
git -C "$DEST" fetch --depth 1 origin "$REF"
git -C "$DEST" checkout -q --detach FETCH_HEAD
git -C "$DEST" submodule update --init --recursive --depth 1

if [ -n "$CACHE_SAVE" ]; then
  rm -rf -- "$DEST/.cache"
  mv "$CACHE_SAVE" "$DEST/.cache"
fi

echo "UniXNU-sheng $URL @ $REF -> $(git -C "$DEST" rev-parse HEAD)" >&2
