""" Saving and loading Frida scripts.
Two libraries live here. The user's own scripts are plain .js files under scripts/
(writable, next to the exe when frozen). The built-in starter scripts ship read-only
under assets/scripts/ and carry a small header block that describes them. No Qt in
here so it's easy to test on its own """

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .resources import BUILTIN_SCRIPTS_DIR, SCRIPTS_DIR

_EXT = ".js"
_SAFE_NAME = re.compile(r"^[\w .\-]+$")

# Category order in the library tree; anything else sorts after these.
CATEGORY_ORDER = (
    "Network",
    "Root & Jailbreak",
    "Anti-Instrumentation",
    "Crypto",
    "Storage",
    "Debugging",
)

# The header is the first /** ... */ block, one "@key value" per line.
_HEADER = re.compile(r"^\s*/\*\*(.*?)\*/", re.DOTALL)
_TAG = re.compile(r"^\s*\*?\s*@(\w+)\s+(.+?)\s*$")


@dataclass(frozen=True)
class BuiltinScript:
    path: Path
    name: str
    category: str
    platform: str
    description: str
    source: str
    author: str


def parse_header(text: str) -> dict[str, str]:
    match = _HEADER.match(text)
    if not match:
        return {}
    tags: dict[str, str] = {}
    for line in match.group(1).splitlines():
        tag = _TAG.match(line)
        if tag:
            tags[tag.group(1).lower()] = tag.group(2)
    return tags


def _category_key(category: str) -> tuple[int, str]:
    try:
        return CATEGORY_ORDER.index(category), ""
    except ValueError:
        return len(CATEGORY_ORDER), category.lower()


def list_builtin_scripts(directory: Path | None = None) -> list[BuiltinScript]:
    """Every built-in script, sorted by category then name."""
    root = directory or BUILTIN_SCRIPTS_DIR
    if not root.is_dir():
        return []
    scripts = []
    for path in root.glob(f"*{_EXT}"):
        if not path.is_file():
            continue
        try:
            tags = parse_header(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        scripts.append(BuiltinScript(
            path=path,
            name=tags.get("name") or path.stem.replace("-", " ").title(),
            category=tags.get("category", "Other"),
            platform=tags.get("platform", ""),
            description=tags.get("description", ""),
            source=tags.get("source", ""),
            author=tags.get("author", ""),
        ))
    return sorted(scripts, key=lambda s: (_category_key(s.category), s.name.lower()))


def load_builtin(script: BuiltinScript) -> str:
    try:
        return script.path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ScriptStoreError(f"Could not read '{script.name}': {exc}") from exc


class ScriptStoreError(Exception):
    pass


class ScriptStore:
    def __init__(self, directory: Path | None = None) -> None:
        self._dir = directory or SCRIPTS_DIR
        self._dir.mkdir(parents=True, exist_ok=True)

    @property
    def directory(self) -> Path:
        return self._dir

    def _path_for(self, name: str) -> Path:
        name = name.strip()
        if not name:
            raise ScriptStoreError("Script name cannot be empty.")
        if not _SAFE_NAME.match(name):
            raise ScriptStoreError(
                "Script name may only contain letters, digits, spaces, '.', '-', '_'."
            )
        return self._dir / f"{name}{_EXT}"

    def list_scripts(self) -> list[str]:
        names = [p.stem for p in self._dir.glob(f"*{_EXT}") if p.is_file()]
        return sorted(names, key=str.lower)

    def load(self, name: str) -> str:
        path = self._path_for(name)
        if not path.is_file():
            raise ScriptStoreError(f"Script '{name}' does not exist.")
        return path.read_text(encoding="utf-8")

    def save(self, name: str, content: str) -> None:
        path = self._path_for(name)
        try:
            path.write_text(content, encoding="utf-8")
        except OSError as exc:
            raise ScriptStoreError(f"Could not save '{name}': {exc}") from exc

    def delete(self, name: str) -> None:
        path = self._path_for(name)
        if not path.is_file():
            raise ScriptStoreError(f"Script '{name}' does not exist.")
        try:
            path.unlink()
        except OSError as exc:
            raise ScriptStoreError(f"Could not delete '{name}': {exc}") from exc

    def exists(self, name: str) -> bool:
        try:
            return self._path_for(name).is_file()
        except ScriptStoreError:
            return False
