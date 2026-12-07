"""Tool framework exports."""

from __future__ import annotations

from core.tooling.automation import automation_tools
from core.tooling.browser import browser_tools
from core.tooling.computer import computer_tools
from core.tooling.filesystem import filesystem_tools
from core.tooling.git import git_tools
from core.tooling.patch import patch_tools
from core.tooling.registry import ToolRegistry
from core.tooling.shell import shell_tools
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
    "automation_tools",
    "boolean_prop",
    "browser_tools",
    "build_default_registry",
    "computer_tools",
    "filesystem_tools",
    "git_tools",
    "integer_prop",
    "object_schema",
    "patch_tools",
    "shell_tools",
    "string_prop",
    "web_tools",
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
    registry.register_all(filesystem_tools())
    registry.register_all(shell_tools())
    registry.register_all(patch_tools())
    if include_git:
        registry.register_all(git_tools())
    if include_web:
        registry.register_all(web_tools())
    if include_computer:
        registry.register_all(computer_tools())
    if include_browser:
        registry.register_all(browser_tools())
    if include_zen:
        registry.register_all(zen_tools())
    if include_automation:
        registry.register_all(automation_tools())
    return registry
