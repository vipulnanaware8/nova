"""File Agent: search, open, move/rename, copy, zip, delete (to Recycle Bin)."""

from __future__ import annotations

import os
import shutil
import time
import zipfile
from pathlib import Path

from send2trash import send2trash

from nova.core.actionlog import register_undo
from nova.core.tools import ASK, ToolResult, tool

AGENT = "files"
HOME = Path.home()
SKIP_DIRS = {"appdata", "node_modules", ".git", "__pycache__", ".venv", "venv", "$recycle.bin"}
SEARCH_TIME_LIMIT_S = 6.0


def _user_roots() -> list[Path]:
    roots = [HOME / n for n in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")]
    roots += [p for p in HOME.glob("OneDrive*") if p.is_dir()]
    return [r for r in roots if r.exists()]


def resolve(path: str) -> Path:
    """Resolve '~', 'Downloads\\x' and absolute paths."""
    p = Path(os.path.expandvars(os.path.expanduser(path.strip().strip('"'))))
    if not p.is_absolute():
        p = HOME / p
    return p


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _walk(roots: list[Path], deadline: float):
    stack = list(roots)
    while stack and time.monotonic() < deadline:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.name.startswith(".") or e.name.lower() in SKIP_DIRS:
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(Path(e.path))
                    yield e
        except (PermissionError, FileNotFoundError, OSError):
            continue


@tool(
    "search_files",
    AGENT,
    "Search the user's folders (Desktop, Documents, Downloads, Pictures, Videos, Music, OneDrive) "
    "for files or folders whose name contains all the given words. Newest first.",
    {
        "query": {"type": "string", "description": "Words in the file name; may be empty if filtering by extension/date"},
        "folder": {"type": "string", "description": "Limit search to this folder (optional)"},
        "extension": {"type": "string", "description": "e.g. 'pdf', 'docx' (optional)"},
        "modified_within_days": {"type": "integer", "description": "Only files changed in the last N days (optional)"},
        "limit": {"type": "integer", "description": "Max results, default 15"},
    },
    ["query"],
    logged=False,
)
def search_files(query: str, folder: str | None = None, extension: str | None = None,
                 modified_within_days: int | None = None, limit: int = 15) -> ToolResult:
    words = [w for w in query.lower().split() if w]
    ext = ("." + extension.lower().lstrip(".")) if extension else None
    min_mtime = time.time() - modified_within_days * 86400 if modified_within_days else None
    roots = [resolve(folder)] if folder else _user_roots()
    hits = []
    for e in _walk(roots, time.monotonic() + SEARCH_TIME_LIMIT_S):
        name = e.name.lower()
        if words and not all(w in name for w in words):
            continue
        if ext and not name.endswith(ext):
            continue
        try:
            st = e.stat()
        except OSError:
            continue
        if min_mtime and st.st_mtime < min_mtime:
            continue
        hits.append((st.st_mtime, e.path, e.is_dir(), st.st_size))
    if not hits:
        return ToolResult("No matching files found.")
    hits.sort(reverse=True)
    lines = [
        f"{p}{' (folder)' if is_dir else ''} - {time.strftime('%d %b %Y %H:%M', time.localtime(m))}"
        + ("" if is_dir else f", {_fmt_size(sz)}")
        for m, p, is_dir, sz in hits[:limit]
    ]
    return ToolResult("\n".join(lines))


@tool(
    "list_folder",
    AGENT,
    "List the contents of a folder, newest first.",
    {"path": {"type": "string"}, "limit": {"type": "integer", "description": "default 30"}},
    ["path"],
    logged=False,
)
def list_folder(path: str, limit: int = 30) -> ToolResult:
    p = resolve(path)
    if not p.is_dir():
        return ToolResult(f"{p} is not a folder.", ok=False)
    entries = sorted(p.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)
    lines = [f"{e.name}{'/' if e.is_dir() else ''}" for e in entries[:limit]]
    more = f"\n... and {len(entries) - limit} more" if len(entries) > limit else ""
    return ToolResult("\n".join(lines) + more if lines else "The folder is empty.")


@tool(
    "open_path",
    AGENT,
    "Open a file with its default app, or open a folder in File Explorer.",
    {"path": {"type": "string"}},
    ["path"],
)
def open_path(path: str) -> ToolResult:
    p = resolve(path)
    if not p.exists():
        return ToolResult(f"{p} does not exist.", ok=False)
    os.startfile(p)
    return ToolResult(f"Opened {p.name}.")


@register_undo("move")
def _undo_move(data) -> str:
    src, dst = Path(data["to"]), Path(data["from"])
    if not src.exists():
        return f"Can't undo: {src} no longer exists."
    if dst.exists():
        return f"Can't undo: {dst} already exists."
    shutil.move(str(src), str(dst))
    return f"Moved {src.name} back to {dst.parent}."


@tool(
    "move_or_rename",
    AGENT,
    "Move or rename a file or folder. If destination is an existing folder, the item is moved into it.",
    {
        "source": {"type": "string"},
        "destination": {"type": "string", "description": "New full path, or a target folder"},
    },
    ["source", "destination"],
)
def move_or_rename(source: str, destination: str) -> ToolResult:
    src, dst = resolve(source), resolve(destination)
    if not src.exists():
        return ToolResult(f"{src} does not exist.", ok=False)
    if dst.is_dir():
        dst = dst / src.name
    if dst.exists():
        return ToolResult(f"{dst} already exists; I won't overwrite it.", ok=False)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return ToolResult(f"Moved to {dst}.", undo={"kind": "move", "from": str(src), "to": str(dst)})


@register_undo("created")
def _undo_created(data) -> str:
    p = Path(data["path"])
    if p.exists():
        send2trash(str(p))
        return f"Moved {p.name} to the Recycle Bin."
    return f"{p.name} is already gone."


@tool(
    "copy_path",
    AGENT,
    "Copy a file or folder to a destination folder or path.",
    {"source": {"type": "string"}, "destination": {"type": "string"}},
    ["source", "destination"],
)
def copy_path(source: str, destination: str) -> ToolResult:
    src, dst = resolve(source), resolve(destination)
    if not src.exists():
        return ToolResult(f"{src} does not exist.", ok=False)
    if dst.is_dir():
        dst = dst / src.name
    if dst.exists():
        return ToolResult(f"{dst} already exists; I won't overwrite it.", ok=False)
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return ToolResult(f"Copied to {dst}.", undo={"kind": "created", "path": str(dst)})


@tool(
    "create_folder",
    AGENT,
    "Create a new folder.",
    {"path": {"type": "string"}},
    ["path"],
)
def create_folder(path: str) -> ToolResult:
    p = resolve(path)
    if p.exists():
        return ToolResult(f"{p} already exists.")
    p.mkdir(parents=True)
    return ToolResult(f"Created {p}.", undo={"kind": "created", "path": str(p)})


@tool(
    "zip_paths",
    AGENT,
    "Compress files/folders into a .zip archive.",
    {
        "paths": {"type": "array", "items": {"type": "string"}},
        "zip_path": {"type": "string", "description": "Where to save the .zip"},
    },
    ["paths", "zip_path"],
)
def zip_paths(paths: list[str], zip_path: str) -> ToolResult:
    out = resolve(zip_path)
    if out.suffix.lower() != ".zip":
        out = out.with_suffix(".zip")
    if out.exists():
        return ToolResult(f"{out} already exists.", ok=False)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for raw in paths:
            p = resolve(raw)
            if p.is_dir():
                for f in p.rglob("*"):
                    zf.write(f, f.relative_to(p.parent))
            elif p.exists():
                zf.write(p, p.name)
            else:
                return ToolResult(f"{p} does not exist.", ok=False)
    return ToolResult(f"Created {out} ({_fmt_size(out.stat().st_size)}).",
                      undo={"kind": "created", "path": str(out)})


@tool(
    "delete_path",
    AGENT,
    "Delete a file or folder by moving it to the Recycle Bin.",
    {"path": {"type": "string"}},
    ["path"],
    level=ASK,
    confirm=lambda a: f"Move {resolve(a['path']).name} to the Recycle Bin?",
)
def delete_path(path: str) -> ToolResult:
    p = resolve(path)
    if not p.exists():
        return ToolResult(f"{p} does not exist.", ok=False)
    send2trash(str(p))
    return ToolResult(f"Moved {p.name} to the Recycle Bin. You can restore it from there.")
