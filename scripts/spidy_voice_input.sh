#!/usr/bin/env bash
# Spidy voice input: record, transcribe (auto-detect EN/TA), type into focused app.
# Bound to ALT+V in Hyprland. Reuses the astra-voice faster-whisper venv.

set -uo pipefail

STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/spidy"
TMP="$STATE_DIR/voice"
mkdir -p "$TMP"
AUDIO="$TMP/input.wav"
RESULT="$TMP/result.txt"
rm -f "$AUDIO" "$RESULT"

notify-send "Spidy Voice" "Listening… (5s)" 2>/dev/null

pw-record --channels 1 --rate 16000 "$AUDIO" &
PID=$!
sleep 5
kill "$PID" 2>/dev/null
wait "$PID" 2>/dev/null

if [ ! -s "$AUDIO" ]; then
    notify-send "Spidy Voice" "Recording failed" 2>/dev/null
    exit 1
fi

VENV="/home/spix/.local/share/astra-voice/venv/bin/python3"
SITE="/home/spix/.local/share/astra-voice/venv/lib/python3.14/site-packages"

cat > "$TMP/transcribe.py" << PYEOF
import sys
sys.path.insert(0, "$SITE")
from faster_whisper import WhisperModel
model = WhisperModel("base", device="cpu", compute_type="int8")
# language=None lets Whisper auto-detect Tamil / English / Tanglish.
segments, _info = model.transcribe("$AUDIO", language=None)
text = " ".join(segment.text for segment in segments).strip()
with open("$RESULT", "w", encoding="utf-8") as handle:
    handle.write(text)
PYEOF

"$VENV" "$TMP/transcribe.py" 2>/dev/null

if [ -s "$RESULT" ]; then
    TEXT=$(cat "$RESULT")
    printf '%s' "$TEXT" > "$STATE_DIR/voice_input.txt"
    notify-send "Spidy Voice" "Heard: $TEXT" 2>/dev/null

    export YDOTOOL_SOCKET="/run/user/1000/.ydotool_socket"
    ydotool type -- "$TEXT"
    notify-send "Spidy Voice" "Sent to Spidy" 2>/dev/null
else
    notify-send "Spidy Voice" "Could not understand" 2>/dev/null
fi

rm -f "$AUDIO" "$RESULT" "$TMP/transcribe.py"
