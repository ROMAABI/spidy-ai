"""Shared DOM media snippets used by Zen WebDriver BiDi and Chromium Playwright."""

from __future__ import annotations

PLAY_FN = """() => {
  const media = document.querySelector('video, audio');
  if (!media) return 'no-media';
  media.muted = false;
  media.volume = 1;
  const attempt = media.play();
  if (attempt && typeof attempt.catch === 'function') attempt.catch(() => {});
  return media.paused ? 'paused' : 'playing';
}"""

PLAY_JS = f"({PLAY_FN})()"

__all__ = ["PLAY_FN", "PLAY_JS"]
