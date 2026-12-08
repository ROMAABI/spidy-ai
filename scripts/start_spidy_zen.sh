#!/usr/bin/env bash
# Start Firefox/Zen with WebDriver BiDi for Spidy's Zen tools.
# Uses the user's real Zen profile, never a temporary one.
set -uo pipefail

PORT="${SPIDY_ZEN_PORT:-6001}"
PROFILE_DIR="${SPIDY_ZEN_PROFILE:-$HOME/.config/zen/5ip0wwl8.Default Profile}"

if curl -fsS --max-time 2 "http://127.0.0.1:${PORT}/" >/dev/null 2>&1 || \
   ss -ltn 2>/dev/null | grep -q ":${PORT} "; then
    exit 0
fi

# Enable the remote agent permanently (append-only; existing prefs untouched).
USER_JS="${PROFILE_DIR}/user.js"
mkdir -p "$PROFILE_DIR"
if [ -f "$USER_JS" ]; then
    grep -q 'remote.active-protocols' "$USER_JS" || \
        printf '\nuser_pref("remote.active-protocols", 3);\nuser_pref("remote.enabled", true);\n' >> "$USER_JS"
else
    printf 'user_pref("remote.active-protocols", 3);\nuser_pref("remote.enabled", true);\n' > "$USER_JS"
fi

# BiDi script evaluation requires Firefox's system-access opt-in.
MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1 setsid /usr/bin/zen-browser \
    --remote-debugging-port="${PORT}" \
    --remote-allow-origins '*' \
    >/tmp/opencode/zen-bidi.log 2>&1 &

for _ in $(seq 1 30); do
    sleep 1
    if ss -ltn 2>/dev/null | grep -q ":${PORT} "; then
        exit 0
    fi
done

echo "Could not start Zen BiDi on port ${PORT}" >&2
exit 1
