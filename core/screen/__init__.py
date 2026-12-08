"""Task-scoped live screen awareness and temporary screen recordings."""

from core.screen.record import ScreenRecorder, screen_recorder
from core.screen.watcher import Frame, ScreenWatcher, screen_watcher

__all__ = ["Frame", "ScreenRecorder", "ScreenWatcher", "screen_recorder", "screen_watcher"]
