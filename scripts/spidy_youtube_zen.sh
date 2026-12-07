#!/usr/bin/env bash
# Resolve the first YouTube result for a query and open its watch page in Zen.
set -uo pipefail

QUERY="$*"
[ -n "$QUERY" ] || exit 1

URL=$(yt-dlp --no-warnings --no-playlist --skip-download \
    --print webpage_url "ytsearch1:$QUERY" 2>/dev/null | head -n 1)

if [ -z "$URL" ]; then
    notify-send "Spidy YouTube" "No video found for: $QUERY" 2>/dev/null
    exit 1
fi

exec zen-browser --new-tab "$URL"
