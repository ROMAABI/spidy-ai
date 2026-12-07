#!/usr/bin/env bash
# Open any website in the existing Zen window/Space and start its video/audio.
# Usage: spidy_zen_play.sh "play asta edit on youtube"
#        spidy_zen_play.sh "https://www.youtube.com/watch?v=..."
set -uo pipefail

TARGET="$*"
[ -n "$TARGET" ] || exit 1
export YDOTOOL_SOCKET="${YDOTOOL_SOCKET:-/run/user/1000/.ydotool_socket}"

URL=""
lower="${TARGET,,}"

if [[ "$lower" =~ ^https?:// ]]; then
    URL="$TARGET"
elif [[ "$lower" =~ (youtube|youtu\.be) ]]; then
    QUERY=$(sed -E 's/(play|watch|open)[[:space:]]+//I; s/[[:space:]]+(on|in)[[:space:]]+(youtube|yt)[[:space:]]*$//I' <<<"$TARGET")
    URL=$(yt-dlp --no-warnings --no-playlist --skip-download \
        --print webpage_url "ytsearch1:$QUERY" 2>/dev/null | head -n 1)
elif [[ "$lower" =~ spotify ]]; then
    QUERY=$(sed -E 's/(play|open)[[:space:]]+//I; s/[[:space:]]+(on|in)[[:space:]]+spotify[[:space:]]*$//I' <<<"$TARGET")
    URL="https://open.spotify.com/search/$(python3 -c 'import sys,urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$QUERY")"
elif [[ "$lower" =~ soundcloud ]]; then
    QUERY=$(sed -E 's/(play|open)[[:space:]]+//I; s/[[:space:]]+(on|in)[[:space:]]+soundcloud[[:space:]]*$//I' <<<"$TARGET")
    URL="https://soundcloud.com/search?q=$(python3 -c 'import sys,urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$QUERY")"
else
    URL="https://duckduckgo.com/?q=$(python3 -c 'import sys,urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$TARGET")"
fi

if [ -z "$URL" ]; then
    notify-send "Spidy Media" "Could not resolve: $TARGET" 2>/dev/null
    exit 1
fi

zen_address() {
    hyprctl -j clients 2>/dev/null | python3 -c '
import sys, json
try:
    data = json.load(sys.stdin)
    window = next((c for c in data if c.get("class") == "zen"), None)
    if window:
        print(window["address"])
except Exception:
    pass
'
}

ADDR=$(zen_address)
if [ -z "$ADDR" ]; then
    zen-browser >/dev/null 2>&1 &
    sleep 8
    ADDR=$(zen_address)
fi
if [ -n "$ADDR" ]; then
    hyprctl eval "hl.dsp.focus({window='address:${ADDR}'})" >/dev/null 2>&1
    sleep 0.5
fi

# Navigate the existing tab in the same window/Space.
ydotool key 29:1 38:1 38:0 29:0 2>/dev/null   # Ctrl+L
sleep 0.5
ydotool type -- "$URL" 2>/dev/null
ydotool key 28:1 28:0 2>/dev/null              # Enter

# Prefer in-page play via DevTools when available; otherwise use 'k'.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -x "$SCRIPT_DIR/spidy_zen_play.py" ] && python3 "$SCRIPT_DIR/spidy_zen_play.py" "$URL" >/dev/null 2>&1; then
    exit 0
fi
sleep 14
ydotool key 37:1 37:0 2>/dev/null              # k (YouTube / most players)
