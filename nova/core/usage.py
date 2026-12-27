"""Smart routing & cost dashboard (CE-9).

- record(): token usage of every model call, with an estimated cost in rupees
- pick_model(): easy requests go to the fast/cheap model, hard ones to the strong model;
  over the monthly cap everything uses the cheap model
Gemini's free tier costs nothing, so Gemini calls count as ₹0 unless `gemini_free_tier` is off.
"""

from __future__ import annotations

import datetime as dt
import logging

from nova.core import storage

log = logging.getLogger("nova.usage")

# USD per 1M tokens (input, output) - list prices; used for estimates only
PRICES_USD = {
    "gemini-flash-lite-latest": (0.10, 0.40),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-flash-latest": (0.30, 2.50),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.0),
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-3.5-flash": (0.30, 2.50),
    "claude-opus-5-6": (4.0, 20.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),  # prompts up to 100K tokens
}
DEFAULT_PRICE = (1.0, 5.0)

# Words that usually mean a request needs real thinking
HARD_HINTS = ("analy", "explain", "in detail", "detailed", "compare", "write", "draft", "essay", "email to",
              "code", "program", "script", "debug", "plan", "research", "summar", "step by step", "think",
              "why ", "calculate", "translate", "strategy", "review", "pros and cons", "difference between",
              # agent jobs (terminal, scripts, batch work) need the stronger model to plan and fix errors
              "organi", "install", "terminal", "command", "powershell", "python", "automat", "batch",
              "rename all", "every file", "all files", "all my", "step by step", "research")


def cost_inr(model: str, input_tokens: int, output_tokens: int, settings) -> float:
    if model.startswith("gemini") and settings.gemini_free_tier:
        return 0.0
    if "/" in model and settings.nvidia_free_tier:  # NVIDIA models are "vendor/name"
        return 0.0
    if model.startswith(("qwen", "phi", "llama", "offline")):
        return 0.0
    pin, pout = PRICES_USD.get(model, DEFAULT_PRICE)
    return (input_tokens * pin + output_tokens * pout) / 1_000_000 * settings.usd_to_inr


def record(model: str, input_tokens: int, output_tokens: int, settings) -> None:
    try:
        cost = cost_inr(model, input_tokens, output_tokens, settings)
        storage.execute(
            "INSERT INTO usage (day, model, calls, input_tokens, output_tokens, cost_inr) VALUES (?,?,1,?,?,?) "
            "ON CONFLICT(day, model) DO UPDATE SET calls = calls + 1, input_tokens = input_tokens + excluded.input_tokens, "
            "output_tokens = output_tokens + excluded.output_tokens, cost_inr = cost_inr + excluded.cost_inr",
            (dt.date.today().isoformat(), model, int(input_tokens or 0), int(output_tokens or 0), cost),
        )
    except Exception:
        log.exception("usage not recorded")


def month_cost(month: str | None = None) -> float:
    month = month or dt.date.today().strftime("%Y-%m")
    rows = storage.query("SELECT COALESCE(SUM(cost_inr), 0) AS c FROM usage WHERE day LIKE ?", (f"{month}-%",))
    return float(rows[0]["c"])


def summary(settings) -> dict:
    """This month: cost, cap, calls and tokens per model."""
    month = dt.date.today().strftime("%Y-%m")
    rows = storage.query(
        "SELECT model, SUM(calls) AS calls, SUM(input_tokens) AS inp, SUM(output_tokens) AS outp, "
        "SUM(cost_inr) AS cost FROM usage WHERE day LIKE ? GROUP BY model ORDER BY cost DESC, calls DESC",
        (f"{month}-%",),
    )
    total = sum(float(r["cost"]) for r in rows)
    return {
        "month": month,
        "cost_inr": round(total, 2),
        "cap_inr": settings.monthly_budget_inr,
        "over_cap": bool(settings.monthly_budget_inr) and total >= settings.monthly_budget_inr,
        "models": [{"model": r["model"], "calls": r["calls"], "tokens": int(r["inp"]) + int(r["outp"]),
                    "cost_inr": round(float(r["cost"]), 2)} for r in rows],
    }


def over_budget(settings) -> bool:
    return bool(settings.monthly_budget_inr) and month_cost() >= settings.monthly_budget_inr


def is_hard(text: str) -> bool:
    t = text.lower()
    return len(t) > 220 or t.count("?") > 1 or any(h in t for h in HARD_HINTS)


def pick_model(settings, provider: str, text: str) -> str | None:
    """Model for a new conversation, or None for the provider's normal model."""
    if not settings.smart_routing or provider not in ("gemini", "claude", "nvidia"):
        return None
    hard = is_hard(text) and not over_budget(settings)
    if provider == "nvidia":
        return settings.nvidia_strong_model if hard else None  # None = the key's fast default model
    if provider == "gemini":
        return settings.gemini_strong_model if hard else settings.gemini_model
    return settings.model if hard else settings.claude_fast_model
