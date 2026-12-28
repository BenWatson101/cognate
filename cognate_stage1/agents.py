"""Recognize old Cognate agent snapshots without claiming unrelated OpenCode files."""
from __future__ import annotations

from pathlib import Path
import re

ROLE_NAMES = ("architect-partner", "implementer")

# The original installer didn't track hashes for the user-editable role files.
# Match both a known filename and the opening of its Cognate prompt. In
# particular, never identify an old implementer by its filename alone.
_PREVIOUS = {
    "architecture-partner": b"You are the Cognate Architecture Partner.",
    "implementer": b"You are the Cognate Implementer.",
    "implementer-worker": b"You are the Cognate Implementer Worker.",
    "vibe-coder": b"You are the Cognate Vibe Coder.",
    "classmate": b"Act like a classmate at a whiteboard. Start with the user's model.",
    "builder": b"Continue the same conversation. Read the relevant code and use cognate_recall",
}


def previous_snapshots(directory: Path) -> dict[str, bytes]:
    result = {}
    for name, opening in _PREVIOUS.items():
        path = directory / f"{name}.md"
        if path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        normalized = data.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n")
        if not normalized.startswith(b"---\n"):
            continue
        _, _, body = normalized[4:].partition(b"\n---\n")
        if body.lstrip().startswith(opening):
            result[name] = data
    return result


def carry_model(role: str, template: bytes, previous: dict[str, bytes]) -> bytes:
    """Keep simple model preferences, never inherit old permissions or prompts."""
    sources = ("classmate", "architecture-partner") if role == "architect-partner" else ("builder", "implementer")
    for source in sources:
        data = previous.get(source, b"").replace(b"\r\n", b"\n")
        header = data.partition(b"\n---\n")[0]
        lines = re.findall(rb"(?m)^(?:model|provider|variant):[ \t]+[A-Za-z0-9_./:@+#-]+[ \t]*$", header)
        if lines:
            return template.replace(b"---\n", b"---\n" + b"\n".join(lines) + b"\n", 1)
    return template
