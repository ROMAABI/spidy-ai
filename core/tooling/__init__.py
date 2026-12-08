"""Tool framework exports."""

from __future__ import annotations

from core.tooling.audio import audio_tools
from core.tooling.automation import automation_tools
from core.tooling.browser import browser_tools
from core.tooling.clipboard_read import clipboard_read_tools
from core.tooling.clipboard_write import clipboard_write_tools
from core.tooling.computer import computer_tools
from core.tooling.filesystem import filesystem_tools
from core.tooling.get_screen_state import get_screen_state_tools
from core.tooling.git import git_tools
from core.tooling.notify import notify_tools
from core.tooling.ocr import ocr_tools
from core.tooling.patch import patch_tools
from core.tooling.registry import ToolRegistry
from core.tooling.screen_record import screen_record_tools
from core.tooling.shell import shell_tools
from core.tooling.window_manage import window_manage_tools
from core.tooling.zen_screenshot import zen_screenshot_tools
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    object_schema,
    string_prop,
    integer_prop,
    boolean_prop,
)
from core.tooling.web import web_tools
from core.tooling.zen import zen_tools

__all__ = [
    "ToolContext",
    "ToolRegistry",
    "ToolResult",
    "ToolSpec",
    "audio_tools",
    "automation_tools",
    "boolean_prop",
    "browser_tools",
    "build_default_registry",
    "clipboard_read_tools",
    "clipboard_write_tools",
    "computer_tools",
    "filesystem_tools",
    "get_screen_state_tools",
    "git_tools",
    "integer_prop",
    "object_schema",
    "notify_tools",
    "ocr_tools",
    "patch_tools",
    "screen_record_tools",
    "shell_tools",
    "string_prop",
    "web_tools",
    "window_manage_tools",
    "zen_screenshot_tools",
    "zen_tools",
]


def build_default_registry(
    *,
    include_git: bool = True,
    include_web: bool = True,
    include_computer: bool = True,
    include_browser: bool = True,
    include_zen: bool = True,
    include_automation: bool = True,
) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register_all(filesystem_tools(), group="core")
    registry.register_all(shell_tools(), group="core")
    registry.register_all(patch_tools(), group="core")
    registry.register_all(audio_tools(), group="audio")
    registry.register_all(notify_tools(), group="notify")
    if include_git:
        registry.register_all(git_tools(), group="git")
    if include_web:
        registry.register_all(web_tools(), group="web")
    if include_computer:
        registry.register_all(computer_tools(), group="gui")
        registry.register_all(clipboard_read_tools(), group="gui")
        registry.register_all(clipboard_write_tools(), group="gui")
        registry.register_all(window_manage_tools(), group="gui")
        registry.register_all(zen_screenshot_tools(), group="gui")
        registry.register_all(ocr_tools(), group="gui")
        registry.register_all(screen_record_tools(), group="gui")
        registry.register_all(get_screen_state_tools(), group="gui")
    if include_browser:
        registry.register_all(browser_tools(), group="browser")
    if include_zen:
        registry.register_all(zen_tools(), group="zen")
    if include_automation:
        registry.register_all(automation_tools(), group="automation")
    return registry
