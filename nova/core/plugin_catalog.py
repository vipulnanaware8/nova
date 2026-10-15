"""One-click plug-in catalog: popular MCP servers (the same plug-in system Claude uses).

Node servers run with npx; Python servers run from a separate venv (%APPDATA%\\Nova\\plugins-venv) so
their dependencies can't clash with Nova's own MCP library. Keys a plug-in needs are stored in Windows
Credential Manager (never in settings.json) and passed to the server when it starts.
"""

from __future__ import annotations

import os
from pathlib import Path

from nova.config import APP_DIR

PLUGIN_VENV = APP_DIR / "plugins-venv"
PLUGIN_PY = PLUGIN_VENV / "Scripts" / "python.exe"
HOME = Path.home()


def _folders() -> str:
    """Folders the Files plug-in may use: the usual personal ones (OneDrive-redirected if needed)."""
    out = []
    for name in ("Documents", "Desktop", "Downloads", "Pictures"):
        for base in (HOME / "OneDrive", HOME):
            p = base / name
            if p.is_dir():
                out.append(f'"{p}"')
                break
    return " ".join(out)


def _documents() -> Path:
    """Documents folder (Windows often redirects it into OneDrive)."""
    for p in (HOME / "OneDrive" / "Documents", HOME / "Documents"):
        if p.is_dir():
            return p
    return HOME


def _py(module: str, args: str = "") -> str:
    return f'"{PLUGIN_PY}" -m {module} {args}'.strip()


# key: name shown in Nova; secret_env: values asked once and kept in Credential Manager
CATALOG: list[dict] = [
    # ------------------------------------------------------- no account needed (switched on)
    {"name": "files", "title": "Files", "description": "Read, write, search and organise files in Documents, Desktop, Downloads, Pictures",
     "command": lambda: f"npx -y @modelcontextprotocol/server-filesystem {_folders()}", "default_on": True},
    {"name": "web-fetch", "title": "Web fetch", "description": "Open any web page and read it as text",
     "command": lambda: _py("mcp_server_fetch"), "default_on": True},
    {"name": "time", "title": "Time zones", "description": "Current time anywhere and time-zone conversion",
     "command": lambda: _py("mcp_server_time", "--local-timezone Asia/Kolkata"), "default_on": True},
    {"name": "browser", "title": "Browser automation", "description": "Control a browser (Edge): click, type, fill forms, take screenshots",
     "command": lambda: "npx -y @playwright/mcp@latest --browser msedge", "default_on": True},
    {"name": "sqlite", "title": "SQLite database", "description": "Create and query a personal SQLite database (Documents\\nova.sqlite)",
     "command": lambda: f'"{PLUGIN_VENV / "Scripts" / "mcp-server-sqlite.exe"}" --db-path "{_documents() / "nova.sqlite"}"', "default_on": True},
    {"name": "thinking", "title": "Sequential thinking", "description": "Step-by-step reasoning for hard problems",
     "command": lambda: "npx -y @modelcontextprotocol/server-sequential-thinking", "default_on": True},
    {"name": "memory-graph", "title": "Memory graph", "description": "Claude's knowledge-graph memory server",
     "command": lambda: "npx -y @modelcontextprotocol/server-memory", "default_on": True},
    {"name": "docs", "title": "Developer docs (Context7)", "description": "Up-to-date documentation for programming libraries",
     "command": lambda: "npx -y @upstash/context7-mcp", "default_on": False},
    {"name": "git", "title": "Git", "description": "Read and manage a Git repository (set the folder after adding)",
     "command": lambda: _py("mcp_server_git", f'--repository "{_documents()}"'), "default_on": False},
    # ------------------------------------------------------------- need an account / key
    {"name": "github", "title": "GitHub", "description": "Repos, issues, pull requests, code search",
     "command": lambda: "npx -y @modelcontextprotocol/server-github", "secret_env": ["GITHUB_PERSONAL_ACCESS_TOKEN"],
     "key_help": "github.com → Settings → Developer settings → Personal access tokens"},
    {"name": "notion", "title": "Notion", "description": "Search and edit your Notion pages and databases",
     "command": lambda: "npx -y @notionhq/notion-mcp-server", "secret_env": ["NOTION_TOKEN"],
     "key_help": "notion.so/my-integrations → New integration → copy the secret, then share pages with it"},
    {"name": "slack", "title": "Slack", "description": "Read and send Slack messages",
     "command": lambda: "npx -y @modelcontextprotocol/server-slack", "secret_env": ["SLACK_BOT_TOKEN", "SLACK_TEAM_ID"],
     "key_help": "api.slack.com/apps → your app → Bot token (xoxb-…) and your workspace's Team ID (T…)"},
    {"name": "brave-search", "title": "Brave web search", "description": "Search the web (2,000 free searches a month)",
     "command": lambda: "npx -y @brave/brave-search-mcp-server", "secret_env": ["BRAVE_API_KEY"],
     "key_help": "brave.com/search/api → free plan → API key"},
    {"name": "google-maps", "title": "Google Maps", "description": "Places, directions, travel times",
     "command": lambda: "npx -y @modelcontextprotocol/server-google-maps", "secret_env": ["GOOGLE_MAPS_API_KEY"],
     "key_help": "console.cloud.google.com → APIs → Maps → API key"},
    {"name": "postgres", "title": "PostgreSQL", "description": "Query a PostgreSQL database (read-only)",
     "command": lambda: "npx -y @modelcontextprotocol/server-postgres", "secret_env": ["DATABASE_URL"],
     "key_help": "Connection string, e.g. postgresql://user:password@localhost:5432/dbname",
     "arg_from_secret": "DATABASE_URL"},
]


def find(name: str) -> dict | None:
    return next((c for c in CATALOG if c["name"] == name), None)


def secret_name(plugin: str, env: str) -> str:
    return f"plugin_{plugin}_{env}"


def config_for(entry: dict, enabled: bool = True) -> dict:
    """A settings.mcp_servers entry for a catalog plug-in."""
    cfg = {"name": entry["name"], "enabled": enabled, "command": entry["command"](), "env": {}, "catalog": True}
    if entry.get("secret_env"):
        cfg["secret_env"] = list(entry["secret_env"])
    if entry.get("arg_from_secret"):
        cfg["arg_from_secret"] = entry["arg_from_secret"]
    return cfg


def missing_keys(entry: dict) -> list[str]:
    from nova import secrets

    return [k for k in entry.get("secret_env", []) if not secrets.get(secret_name(entry["name"], k))]


def default_configs(existing: list[dict]) -> list[dict]:
    """Existing plug-ins plus the switched-on catalog ones that aren't there yet."""
    have = {c.get("name") for c in existing}
    out = list(existing)
    for entry in CATALOG:
        if entry.get("default_on") and entry["name"] not in have:
            out.append(config_for(entry, enabled=True))
    return out


def python_plugins_ready() -> bool:
    return PLUGIN_PY.exists()


def node_ready() -> bool:
    import shutil

    return shutil.which("npx") is not None or os.path.exists(r"C:\Program Files\nodejs\npx.cmd")
