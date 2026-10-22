"""Terminal Agent (Hermes-style): run PowerShell/cmd commands and Python scripts on the PC.

This is what lets Nova do things no dedicated tool covers (install a package, rename 300 photos by date,
check disk usage, convert files...). Both tools are "ask": the user sees the exact command/script first.
Output is captured and returned to the model so it can check results and fix its own errors.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from nova.config import APP_DIR
from nova.core.tools import ASK, ToolResult, tool

AGENT = "terminal"
MAX_OUT = 6000
SCRIPTS_DIR = APP_DIR / "scripts"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _python_exe() -> str:
    """python.exe next to the running interpreter (Nova itself runs under pythonw.exe)."""
    exe = Path(sys.executable)
    console = exe.with_name("python.exe")
    return str(console if console.exists() else exe)


def _clip(text: str) -> str:
    text = text.replace("\r\n", "\n").strip()
    if len(text) <= MAX_OUT:
        return text
    half = MAX_OUT // 2
    return f"{text[:half]}\n… [{len(text) - MAX_OUT} characters cut] …\n{text[-half:]}"


def _run(args: list[str], cwd: str, timeout: int) -> ToolResult:
    cwd = os.path.expandvars(os.path.expanduser(cwd or "~"))
    if not Path(cwd).is_dir():
        return ToolResult(f"Folder not found: {cwd}", ok=False)
    timeout = max(5, min(int(timeout or 60), 600))
    start = time.monotonic()
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
                           stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode("utf-8", "replace") + (e.stderr or b"").decode("utf-8", "replace")
        return ToolResult(f"Timed out after {timeout} s. Output so far:\n{_clip(out) or '(none)'}", ok=False)
    except OSError as e:
        return ToolResult(f"Couldn't start: {e}", ok=False)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")
    body = _clip(out + (f"\n[stderr]\n{err}" if err.strip() else "")) or "(no output)"
    took = f"{time.monotonic() - start:.1f} s"
    return ToolResult(f"Exit code {p.returncode} ({took}):\n{body}", ok=p.returncode == 0)


@tool(
    "run_command",
    AGENT,
    "Run a Windows PowerShell command (or cmd) on the user's PC and get its output. Use it for anything no other "
    "tool does: system info, disk space, installing software (winget), file batch jobs, git, network checks, "
    "converting files... Check the output; if it failed, fix the command and try again. Never use it to show "
    "or exfiltrate passwords/keys, and don't run destructive commands (format, deleting folders) unless the "
    "user clearly asked.",
    {
        "command": {"type": "string", "description": "The command, e.g. Get-PSDrive C | Select Used,Free"},
        "shell": {"type": "string", "enum": ["powershell", "cmd"], "description": "default powershell"},
        "cwd": {"type": "string", "description": "Working folder (default: user's home)"},
        "timeout_s": {"type": "integer", "description": "Max seconds, default 60, up to 600"},
    },
    ["command"],
    level=ASK,
    confirm=lambda a: f"Run this {a.get('shell') or 'PowerShell'} command?\n\n{a.get('command', '')[:600]}",
)
def run_command(command: str, shell: str = "powershell", cwd: str = "~", timeout_s: int = 60) -> ToolResult:
    if shell == "cmd":
        args = ["cmd.exe", "/d", "/s", "/c", command]
    else:
        args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + command]
    return _run(args, cwd, timeout_s)


@tool(
    "run_python",
    AGENT,
    "Write and run a Python script on the user's PC (Python 3.13 with requests, numpy, PIL/Pillow, psutil and "
    "Nova's other packages). Use it for calculations, data/CSV/Excel work, image batch edits, parsing files, "
    "or any task easier in code. print() what you need back. The script is saved in Nova's scripts folder.",
    {
        "code": {"type": "string", "description": "Complete Python source"},
        "cwd": {"type": "string", "description": "Working folder (default: user's home)"},
        "timeout_s": {"type": "integer", "description": "Max seconds, default 120, up to 600"},
    },
    ["code"],
    level=ASK,
    confirm=lambda a: "Run this Python script?\n\n" + a.get("code", "")[:900],
)
def run_python(code: str, cwd: str = "~", timeout_s: int = 120) -> ToolResult:
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    path = SCRIPTS_DIR / f"nova_{time.strftime('%Y%m%d_%H%M%S')}.py"
    path.write_text(code, encoding="utf-8")
    res = _run([_python_exe(), "-X", "utf8", str(path)], cwd, timeout_s)
    res.text += f"\n(script: {path})"
    return res
