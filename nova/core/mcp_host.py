"""MCP plug-in host (SRS 3.5): connects to MCP servers and offers their tools to Nova.

Servers are configured in Settings > Plugins as either a command line (local stdio
server, e.g. `npx -y @modelcontextprotocol/server-filesystem C:\\Users\\me\\Documents`)
or an HTTP URL (remote streamable-HTTP server). Each server's tools are registered
as `mcp_<server>_<tool>` and default to the "ask" permission level.
"""

from __future__ import annotations

import asyncio
import base64
import ctypes
import logging
import re
import shutil
import threading
from dataclasses import dataclass, field
from typing import Any

from nova.core.tools import ASK, REGISTRY, Tool, ToolResult

log = logging.getLogger("nova.mcp")

CALL_TIMEOUT_S = 120


@dataclass
class ServerState:
    name: str
    config: dict
    status: str = "starting"
    session: Any = None
    tools: list[Tool] = field(default_factory=list)
    stop: asyncio.Event | None = None
    settled: asyncio.Event | None = None  # connected, or given up


_loop: asyncio.AbstractEventLoop | None = None
_servers: dict[str, ServerState] = {}
_lock = threading.Lock()


def split_command(cmd: str) -> list[str]:
    """Split a command line exactly like Windows does (CommandLineToArgvW)."""
    if not cmd.strip():
        return []
    argc = ctypes.c_int()
    fn = ctypes.windll.shell32.CommandLineToArgvW
    fn.restype = ctypes.POINTER(ctypes.c_wchar_p)
    argv = fn(cmd, ctypes.byref(argc))
    try:
        return [argv[i] for i in range(argc.value)]
    finally:
        ctypes.windll.kernel32.LocalFree(argv)


def safe_name(text: str, limit: int = 20) -> str:
    return re.sub(r"[^a-zA-Z0-9_]+", "_", text).strip("_").lower()[:limit] or "x"


def _ensure_loop() -> asyncio.AbstractEventLoop:
    global _loop
    with _lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, name="mcp", daemon=True).start()
        return _loop


def start(configs: list[dict]) -> None:
    """(Re)start all enabled servers from settings."""
    stop_all()
    loop = _ensure_loop()
    for cfg in configs:
        if not cfg.get("enabled", True) or not cfg.get("name"):
            continue
        st = ServerState(name=safe_name(cfg["name"]), config=cfg)
        _servers[st.name] = st
        asyncio.run_coroutine_threadsafe(_run_server(st), loop)


def stop_all() -> None:
    for st in list(_servers.values()):
        _unregister(st)
        if st.stop is not None and _loop is not None:
            _loop.call_soon_threadsafe(st.stop.set)
    _servers.clear()


def status() -> dict[str, str]:
    return {st.config.get("name", st.name): st.status for st in _servers.values()}


def register_tools() -> None:
    """Re-register discovered tools (the registry may have been rebuilt)."""
    for st in _servers.values():
        for t in st.tools:
            REGISTRY[t.name] = t


def _unregister(st: ServerState) -> None:
    for t in st.tools:
        REGISTRY.pop(t.name, None)
    st.tools = []


START_ATTEMPTS = 3
START_TURN_S = 40.0  # a plug-in that takes longer (first download) no longer holds up the next one
_turn: asyncio.Lock | None = None
RETRY_DELAY_S = 3.0


async def _run_server(st: ServerState) -> None:
    """Plug-ins start one after another: seven node/python programs starting together froze a PC with little free
    memory."""
    global _turn
    st.stop, st.settled = asyncio.Event(), asyncio.Event()
    if _turn is None:
        _turn = asyncio.Lock()  # all servers run on the one "mcp" loop
    async with _turn:
        if st.stop.is_set():
            return
        running = asyncio.create_task(_keep_running(st))
        try:
            await asyncio.wait_for(st.settled.wait(), START_TURN_S)
        except asyncio.TimeoutError:
            pass
    await running


async def _keep_running(st: ServerState) -> None:
    """Start a server; if it fails before connecting (e.g. npx hiccup on a flaky connection), try again a couple of
    times."""
    try:
        for attempt in range(1, START_ATTEMPTS + 1):
            connected = await _run_once(st, final=attempt == START_ATTEMPTS)
            if connected or st.stop.is_set() or st.status.startswith("needs key"):
                return
            await asyncio.sleep(RETRY_DELAY_S)
    finally:
        st.settled.set()


async def _run_once(st: ServerState, final: bool = True) -> bool:
    """One connection attempt. Returns True if the server connected (and has since stopped)."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.client.streamable_http import streamable_http_client

    cfg = st.config
    connected = False
    try:
        if cfg.get("url"):
            transport = streamable_http_client(cfg["url"])
        else:
            argv = split_command(cfg.get("command", ""))
            if not argv:
                raise ValueError("no command or URL configured")
            env = dict(cfg.get("env") or {})
            missing = []
            for key in cfg.get("secret_env") or []:  # catalog plug-in keys live in Credential Manager
                from nova import secrets
                from nova.core.plugin_catalog import secret_name

                value = secrets.get(secret_name(cfg.get("name", ""), key))
                if value:
                    env[key] = value
                else:
                    missing.append(key)
            if missing:
                st.status = "needs key: " + ", ".join(missing)
                return False
            if cfg.get("arg_from_secret"):
                argv.append(env.pop(cfg["arg_from_secret"]))
            exe = shutil.which(argv[0]) or argv[0]  # finds npx.cmd, uvx.exe, ...
            transport = stdio_client(StdioServerParameters(command=exe, args=argv[1:], env=env or None))
        async with transport as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                st.session = session
                st.tools = [_make_tool(st, t) for t in listed.tools]
                register_tools()
                st.status = f"connected ({len(st.tools)} tools)"
                connected = True
                st.settled.set()
                log.info("MCP %s connected with %d tools", st.name, len(st.tools))
                await st.stop.wait()
    except Exception as e:
        if final or connected:
            log.exception("MCP server %s failed", st.name)
        else:
            log.warning("MCP server %s failed to start (%s); retrying", st.name, type(e).__name__)
        st.status = f"error: {e}"
    finally:
        _unregister(st)
        st.session = None
        if not st.status.startswith(("error", "needs key")):
            st.status = "stopped"
    return connected


def _make_tool(st: ServerState, t) -> Tool:
    name = f"mcp_{st.name}_{safe_name(t.name, 40)}"[:64]
    schema = dict(t.input_schema or {"type": "object", "properties": {}})
    props = schema.get("properties", {}) or {}
    required = list(schema.get("required", []) or [])
    desc = f"[{st.config.get('name', st.name)} plug-in] {t.description or t.name}"[:1000]

    def call(**kwargs) -> ToolResult:
        if st.session is None:
            return ToolResult(f"The {st.name} plug-in isn't connected.", ok=False)
        fut = asyncio.run_coroutine_threadsafe(st.session.call_tool(t.name, kwargs), _ensure_loop())
        return _convert(fut.result(CALL_TIMEOUT_S))

    tool = Tool(name=name, agent=f"mcp:{st.config.get('name', st.name)}", description=desc,
                properties=props, required=required, level=ASK, fn=call)
    # MCP schemas may allow extra properties; keep the server's own schema
    tool.schema = lambda s=schema: {**s, "type": "object"}  # type: ignore[method-assign]
    return tool


def _convert(result) -> ToolResult:
    texts, image = [], None
    for c in getattr(result, "content", None) or []:
        kind = getattr(c, "type", "")
        if kind == "text":
            texts.append(c.text)
        elif kind == "image" and image is None and getattr(c, "mime_type", "") == "image/png":
            image = base64.b64decode(c.data)
        elif kind == "resource":
            res = getattr(c, "resource", None)
            texts.append(getattr(res, "text", None) or f"[resource {getattr(res, 'uri', '')}]")
    structured = getattr(result, "structured_content", None)
    if not texts and structured:
        texts.append(str(structured))
    text = "\n".join(texts)[:20000] or "(no output)"
    return ToolResult(text, ok=not getattr(result, "is_error", False), image_png=image)
