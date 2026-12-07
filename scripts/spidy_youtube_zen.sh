#!/usr/bin/env bash
# Resolve the first YouTube result, open its watch page in Zen, then click Play.
set -uo pipefail

QUERY="$*"
[ -n "$QUERY" ] || exit 1
export YDOTOOL_SOCKET="${YDOTOOL_SOCKET:-/run/user/1000/.ydotool_socket}"

URL=$(yt-dlp --no-warnings --no-playlist --skip-download \
    --print webpage_url "ytsearch1:$QUERY" 2>/dev/null | head -n 1)

if [ -z "$URL" ]; then
    notify-send "Spidy YouTube" "No video found for: $QUERY" 2>/dev/null
    exit 1
fi

zen-browser --new-tab "$URL" >/dev/null 2>&1 &

# Give the page time to render before sending a user gesture.
sleep 18

# Preferred: click Play inside the page via Zen's DevTools protocol.
# Requires the DevTools server on 127.0.0.1:6000.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if python3 "$SCRIPT_DIR/spidy_zen_play.py" >/dev/null 2>&1; then
    exit 0
fi

# Focus the Zen window showing YouTube by address (reliable under Wayland).
ADDRESS=$(hyprctl -j clients 2>/dev/null | python3 -c '
import sys, json
try:
    data = json.load(sys.stdin)
    window = next(
        (c for c in data if c.get("class") == "zen" and "YouTube" in (c.get("title") or "")),
        None,
    )
    if window:
        print(window["address"])
except Exception:
    pass
')

if [ -n "${ADDRESS:-}" ]; then
    hyprctl eval "hl.dsp.focus({window='address:${ADDRESS}'})" >/dev/null 2>&1
    sleep 0.6
fi

# ydotool uses physical pixels; hyprctl reports scaled logical coordinates.
read -r X Y <<<"$(hyprctl -j activewindow 2>/dev/null | python3 -c '
import sys, json
try:
    window = json.load(sys.stdin)
    monitor = json.loads(__import__("subprocess").check_output(["hyprctl", "-j", "monitors"]))[0]
    scale = float(monitor.get("scale") or 1)
    # ydotool absolute space is half of the physical screen.
    factor = scale / 2.0
    if window.get("class") == "zen" and "YouTube" in (window.get("title") or ""):
        at, size = window["at"], window["size"]
        x = (at[0] + size[0] // 2) * factor
        y = (at[1] + int(size[1] * 0.40)) * factor
        print(int(x), int(y))
except Exception:
    pass
')"

if [ -n "${X:-}" ] && [ -n "${Y:-}" ]; then
    ydotool mousemove --absolute -- "$X" "$Y" 2>/dev/null
    ydotool click 0x00 2>/dev/null
fi
