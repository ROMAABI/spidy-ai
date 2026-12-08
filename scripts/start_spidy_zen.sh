#!/usr/bin/env bash
# Ensure Zen is running with WebDriver BiDi on port 6001, then exit.
# Uses the user's real Zen profile. No temporary/isolated profile.
set -uo pipefail

PORT="${SPIDY_ZEN_PORT:-6001}"
PROFILE_DIR="${SPIDY_ZEN_PROFILE:-$HOME/.config/zen/5ip0wwl8.Default Profile}"
LOG="/tmp/opencode/zen-bidi.log"

port_up() { ss -ltn 2>/dev/null | grep -q ":${PORT} "; }
zen_running() { pgrep -x zen-bin >/dev/null 2>&1; }

port_up && exit 0

# Enable the remote agent permanently (append-only; existing prefs untouched).
USER_JS="${PROFILE_DIR}/user.js"
mkdir -p "$PROFILE_DIR"
if [ -f "$USER_JS" ]; then
    grep -q 'remote.active-protocols' "$USER_JS" || \
        printf '\nuser_pref("remote.active-protocols", 3);\nuser_pref("remote.enabled", true);\n' >> "$USER_JS"
else
    printf 'user_pref("remote.active-protocols", 3);\nuser_pref("remote.enabled", true);\n' > "$USER_JS"
fi

# The debug flag only works at process start. If Zen is already running
# without the port, restart it so the flag takes effect.
if zen_running; then
    pkill -TERM -x zen-bin
    for _ in $(seq 1 20); do
        zen_running || break
        sleep 0.5
    done
    if zen_running; then
        pkill -KILL -x zen-bin
        sleep 1
    fi
fi

MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1 setsid /usr/bin/zen-browser \
    --remote-debugging-port="${PORT}" \
    --remote-allow-origins '*' \
    >"$LOG" 2>&1 &

for _ in $(seq 1 40); do
    sleep 0.5
    port_up && exit 0
done

echo "Could not start Zen BiDi on port ${PORT}" >&2
exit 1
