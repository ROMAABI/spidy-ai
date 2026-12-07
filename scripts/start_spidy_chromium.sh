#!/usr/bin/env bash
# Start a dedicated Chromium with a CDP endpoint for Spidy's browser tools.
set -uo pipefail

PROFILE="${SPIDY_CHROMIUM_PROFILE:-$HOME/.config/chromium}"
PORT="${SPIDY_CHROMIUM_PORT:-9222}"

mkdir -p "$PROFILE"

if curl -fsS --max-time 2 "http://127.0.0.1:${PORT}/json/version" >/dev/null 2>&1; then
    exit 0
fi

setsid chromium \
    --remote-debugging-port="${PORT}" \
    --user-data-dir="${PROFILE}" \
    --ozone-platform=wayland \
    --disable-features=Vulkan \
    --no-first-run \
    --no-default-browser-check \
    >/dev/null 2>&1 &

for _ in 1 2 3 4 5 6 7 8 9 10; do
    sleep 1
    if curl -fsS --max-time 2 "http://127.0.0.1:${PORT}/json/version" >/dev/null 2>&1; then
        exit 0
    fi
done

echo "Could not start Chromium CDP on port ${PORT}" >&2
exit 1
