#!/bin/sh
# Convert audio files (MP3, M4A, AAC, FLAC, AIFF...) to WAV for the PicoCalc
# music player: 16-bit PCM, 22,050 Hz, stereo (88 KB/s, what the SD card and
# the speakers handle well). Uses macOS afconvert, or ffmpeg elsewhere.
#   tools/to_wav.sh song.mp3 [more...]   ->  song.wav next to each file
# Then copy the .wav files to /sd/music on the card.
set -e
[ $# -gt 0 ] || { echo "usage: $0 file [file...]" >&2; exit 1; }
for f in "$@"; do
  # The output keeps the folder prefix written in the argument and drops only
  # the base name's extension: song.mp3 -> song.wav, dir.v2/song -> dir.v2/song.wav.
  case "$f" in
    */*) prefix="${f%/*}/" ;;
    *) prefix="" ;;
  esac
  base="${f##*/}"
  stem="${base%.*}"
  [ -n "$stem" ] || stem="$base"
  out="${prefix}${stem}.wav"
  # A .wav input would be written over itself (a .WAV one on a case-insensitive
  # filesystem too): a re-encode goes to song.22k.wav, next to the original.
  if [ "$(printf %s "$out" | tr '[:upper:]' '[:lower:]')" = "$(printf %s "$f" | tr '[:upper:]' '[:lower:]')" ]; then
    out="${prefix}${stem}.22k.wav"
  fi
  if command -v afconvert >/dev/null 2>&1; then
    afconvert -f WAVE -d LEI16@22050 -c 2 "$f" "$out"
  elif command -v ffmpeg >/dev/null 2>&1; then
    ffmpeg -loglevel error -y -i "$f" -ar 22050 -ac 2 -c:a pcm_s16le "$out"
  else
    echo "needs afconvert (macOS) or ffmpeg" >&2
    exit 1
  fi
  echo "$out"
done
