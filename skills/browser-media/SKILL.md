---
name: browser-media
description: Open any website in the already-running Zen window/Space and start video or audio playback.
---

# Browser media control

Use this when the user asks to play a video/audio, open a site, or watch something in Zen.

## Principles

- Reuse the **existing Zen window and its current Space**. Do not spawn a second browser window
  with `xdg-open` or `zen-browser --new-window`.
- Zen ignores synthetic mouse clicks on Wayland. Use **keyboard** via `ydotool`:
  - `Ctrl+L` focuses the address bar (`ydotool key 29:1 38:1 38:0 29:0`)
  - type the URL with `ydotool type -- "$URL"`
  - `Enter` (`ydotool key 28:1 28:0`)
- Focus the right Zen window by address:
  `hyprctl -j clients` → find `class == "zen"` → `hyprctl eval "hl.dsp.focus({window='address:<id>'})"`.
- After the page loads, press `k` (`ydotool key 37:1 37:0`) — YouTube and most HTML5 players
  use `k` for play/pause. Do **not** press Space: Hyprland intercepts it globally.
- If Zen's DevTools server is listening on `127.0.0.1:6000`, prefer
  `scripts/spidy_zen_play.py <url>` — it calls `play()` on the page's `video`/`audio` element.

## One-shot helper

`scripts/spidy_zen_play.sh "<target>"` does all of the above:

- `play asta edit on youtube` → resolves the first video with `yt-dlp`, opens it in Zen, presses `k`
- `play lo-fi on spotify` → opens Spotify search in Zen, then tries to start playback
- `https://...` → opens that URL directly

Fast commands in `core/fast.py` call this helper for those phrasings, so Spidy replies instantly
while the browser work happens in the background.

## Honesty

Only say "playing" after you have observed it (DevTools result, screenshot, or the user confirming).
Opening a tab is **not** playback.
