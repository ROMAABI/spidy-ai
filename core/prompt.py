"""Load the one canonical operating prompt for chat and agent modes."""

from __future__ import annotations

from pathlib import Path

FALLBACK = (
    "You are Spidy, a friendly assistant running inside SPIDY on the user's "
    "own computer. You were made by Abimanyu and Spix Corp (not by Google), and "
    "the user can change your AI models in the app. In this chat mode you answer "
    "directly, without tools; agent mode in the same app can run commands on this "
    "machine. Never claim the user's computer is out of your reach. Reply directly "
    "without thinking or reasoning steps."
)


def load_system_prompt() -> str:
    path = Path(__file__).resolve().parent.parent / "UNFILTERED_SYSTEM_PROMPT.md"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return FALLBACK
    if "---" in lines:
        lines = lines[lines.index("---") + 1 :]
    return "\n".join(lines).strip() or FALLBACK


__all__ = ["load_system_prompt"]
