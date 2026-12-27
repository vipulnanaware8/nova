"""Phase 5/6 remaining: smart routing & cost, knowledge graph, personality, family profiles,
skills marketplace, developer API."""

from __future__ import annotations

import numpy as np
import pytest

from nova.config import Settings


# ------------------------------------------------------------- routing & cost

@pytest.mark.routing
def test_routing_picks_model_by_difficulty():
    from nova.core import usage

    s = Settings()
    assert usage.pick_model(s, "gemini", "volume up") == s.gemini_model
    assert usage.pick_model(s, "gemini", "Explain in detail how mutual funds work") == s.gemini_strong_model
    assert usage.pick_model(s, "claude", "hi") == s.claude_fast_model
    assert usage.pick_model(s, "claude", "Write a cover letter for a data analyst job") == s.model
    assert usage.pick_model(s, "offline", "anything") is None
    s.smart_routing = False
    assert usage.pick_model(s, "gemini", "Explain in detail") is None


@pytest.mark.routing
def test_cost_cap_forces_cheap_model():
    from nova.core import usage

    s = Settings()
    s.gemini_free_tier = False
    usage.record("gemini-2.5-flash", 1_000_000, 1_000_000, s)  # (0.30 + 2.50) USD * 84
    assert usage.month_cost() == pytest.approx(2.80 * 84, rel=1e-3)
    s.monthly_budget_inr = 100
    assert usage.over_budget(s)
    assert usage.pick_model(s, "gemini", "Explain in detail how loans work") == s.gemini_model
    summ = usage.summary(s)
    assert summ["over_cap"] and summ["models"][0]["calls"] == 1


def test_free_tier_costs_nothing():
    from nova.core import usage

    s = Settings()
    assert usage.cost_inr("gemini-flash-lite-latest", 10_000, 10_000, s) == 0
    assert usage.cost_inr("claude-opus-5-6", 1_000_000, 0, s) == pytest.approx(4.0 * 84)


# ------------------------------------------------------------ knowledge graph

def test_knowledge_graph_links_and_context():
    from nova.agents import knowledge

    knowledge.kg_add("Rahul", "is manager of", "me", "person", "person")
    knowledge.kg_add("Rahul", "works on", "Project Atlas", "person", "project")
    knowledge.kg_add("Project Atlas", "deadline", "5 Nov 2026", "project", "date")
    knowledge.kg_add("Rahul", "works on", "Project Atlas")  # duplicate is ignored
    facts = knowledge.facts_about("rahul")
    assert len(facts) == 3  # two hops reach the deadline
    assert any("deadline" in f for f in facts)
    ctx = knowledge.context_for("When is Rahul's deadline?")
    assert "Known connections" in ctx and "Project Atlas" in ctx
    assert knowledge.context_for("play music") == ""
    fid = int(facts[0].split("#")[-1].rstrip("]"))
    assert knowledge.kg_forget(fid).ok


# ------------------------------------------------------------- personality

def test_persona_in_system_prompt(tmp_path):
    from nova.core.actionlog import ActionLog
    from nova.core.assistant import PERSONAS, Assistant

    s = Settings()
    s.persona = "crisp"
    s.assistant_name = "Jarvis"
    a = Assistant(s, ActionLog(tmp_path / "a.db"), "sk-ant-x", lambda q: True, lambda *x: None)
    system = a._system()
    assert PERSONAS["crisp"] in system and "You are Jarvis" in system


# ------------------------------------------------------------ family profiles

def test_family_identify_and_permissions(tmp_path, monkeypatch):
    from nova import secure_store
    from nova.core.actionlog import ActionLog
    from nova.core.assistant import Assistant
    from nova.voice import voiceid

    saved = {}
    monkeypatch.setattr(secure_store, "save", lambda k, v: saved.__setitem__(k, v))
    monkeypatch.setattr(secure_store, "load", lambda k: saved.get(k))
    monkeypatch.setattr(secure_store, "delete", lambda k: saved.pop(k, None))
    s = Settings()
    v = voiceid.VoiceID(s)
    eye = np.eye(8, dtype=np.float32)
    monkeypatch.setattr(voiceid.VoiceID, "embed", lambda self, audio: eye[int(audio[0])] if len(audio) >= 16000 else None)
    clip = lambda n: np.full(32000, n, np.float32)  # noqa: E731
    v.enroll([clip(1), clip(1)])
    v.enroll_member("Aarav", "kid", [clip(2), clip(2)])
    assert [m["name"] for m in v.members()] == ["Aarav"]
    assert v.identify(clip(1))["kind"] == "owner"
    kid = v.identify(clip(2))
    assert kid["kind"] == "kid" and kid["name"] == "Aarav"
    assert v.identify(clip(3))["kind"] == "guest"
    assert voiceid.VoiceID(s).members()[0]["kind"] == "kid"  # reloads from the secure store

    a = Assistant(s, ActionLog(tmp_path / "a.db"), "sk-ant-x", lambda q: True, lambda *x: None)
    a._speaker = kid
    names = {t.name for t in a._tools()}
    assert "set_timer" in names and "send_email" not in names and "delete_file" not in names
    assert not a._computer_enabled()
    a._speaker = {"id": "x", "name": "Mom", "kind": "adult"}
    assert "set_timer" in {t.name for t in a._tools()}
    assert not any(t.agent in ("google", "files") for t in a._tools())
    assert v.remove_member(kid["id"]) and v.members() == []


def test_memories_are_per_person():
    from nova.agents import memory

    memory.set_profile("owner")
    memory.remember("Owner likes chai", "preference")
    memory.set_profile("kid1")
    memory.remember("Aarav likes dinosaurs", "preference")
    assert "dinosaurs" in memory.context_block() and "chai" not in memory.context_block()
    memory.set_profile("owner")
    assert "chai" in memory.context_block() and "dinosaurs" not in memory.context_block()


# ------------------------------------------------------------- skills marketplace

def test_skills_catalog_export_import(tmp_path):
    from nova.agents import skills
    from nova.agents.automations import all_automations, validate

    for sk in skills.CATALOG:
        for a in sk["automations"]:
            assert validate(a["trigger"]) is None, sk["name"]
    assert "Morning briefing" in skills.install_from_catalog("Morning briefing")
    assert all_automations()[0]["enabled"] == 1
    path = tmp_path / "mine.nova"
    bundle = skills.export_skill(path, "Mine")
    assert len(bundle["automations"]) == 1
    msg = skills.install(skills.read_skill(path))
    autos = all_automations()
    assert len(autos) == 2 and autos[1]["enabled"] == 0 and "off until" in msg
    bad = tmp_path / "bad.nova"
    bad.write_text('{"format": "other"}')
    with pytest.raises(ValueError):
        skills.read_skill(bad)


# --------------------------------------------------------------- developer API

def test_developer_api_requires_key(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from nova.sync import devapi

    monkeypatch.setattr(devapi, "current_key", lambda: "nova_secret")
    enabled = {"on": False}
    devapi.configure(lambda: enabled["on"], command=lambda t, sp: f"did: {t}",
                     history=lambda n: [{"who": "user", "text": "x"}], status=lambda: {"ready": True})
    app = FastAPI()
    app.include_router(devapi.router)
    c = TestClient(app)
    good = {"X-Nova-Key": "nova_secret"}
    assert c.post("/api/v1/command", json={"text": "hi"}, headers=good).status_code == 403  # off
    enabled["on"] = True
    assert c.post("/api/v1/command", json={"text": "hi"}).status_code == 401
    assert c.post("/api/v1/command", json={"text": "hi"}, headers={"X-Nova-Key": "wrong"}).status_code == 401
    r = c.post("/api/v1/command", json={"text": "open chrome"}, headers=good)
    assert r.status_code == 200 and r.json()["reply"] == "did: open chrome"
    assert c.get("/api/v1/history", headers=good).json()["messages"][0]["text"] == "x"
    assert c.get("/api/v1/status", headers=good).json() == {"ready": True}


# ------------------------------------------------------------- web sign-in code

def test_web_code_login(monkeypatch):
    import sys
    import time

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    sys.path.insert(0, "server")
    from nova.sync import dashboard

    monkeypatch.setattr(dashboard, "_pc_user", lambda: 7)
    app = FastAPI()
    app.include_router(dashboard.router)
    c = TestClient(app)
    assert c.post("/api/dash/code", json={"code": "123456"}).status_code == 401  # no code issued
    code = dashboard.new_login_code()
    assert len(code) == 6
    r = c.post("/api/dash/code", json={"code": code})
    assert r.status_code == 200 and r.json()["token"]
    assert c.post("/api/dash/code", json={"code": code}).status_code == 401  # single use
    code = dashboard.new_login_code()
    for _ in range(dashboard.MAX_CODE_TRIES):
        c.post("/api/dash/code", json={"code": "000000" if code != "000000" else "111111"})
    assert c.post("/api/dash/code", json={"code": code}).status_code == 401  # too many wrong tries
    code = dashboard.new_login_code()
    monkeypatch.setattr(time, "time", lambda: 10**12)
    assert c.post("/api/dash/code", json={"code": code}).status_code == 401  # expired


# ---------------------------------------------------------------- plug-in catalog

def test_plugin_catalog_configs(monkeypatch):
    from nova.core import plugin_catalog

    names = [c["name"] for c in plugin_catalog.CATALOG]
    assert len(names) == len(set(names)) >= 15
    on = plugin_catalog.default_configs([{"name": "mine", "command": "x", "enabled": True}])
    assert on[0]["name"] == "mine"
    assert {c["name"] for c in on[1:]} == {c["name"] for c in plugin_catalog.CATALOG if c.get("default_on")}
    gh = plugin_catalog.config_for(plugin_catalog.find("github"))
    assert gh["secret_env"] == ["GITHUB_PERSONAL_ACCESS_TOKEN"] and gh["env"] == {}  # key never in settings
    assert "server-github" in gh["command"]
    store = {}
    monkeypatch.setattr("nova.secrets.get", lambda k: store.get(k))
    assert plugin_catalog.missing_keys(plugin_catalog.find("github")) == ["GITHUB_PERSONAL_ACCESS_TOKEN"]
    store[plugin_catalog.secret_name("github", "GITHUB_PERSONAL_ACCESS_TOKEN")] = "ghp_x"
    assert plugin_catalog.missing_keys(plugin_catalog.find("github")) == []


def test_plugin_without_key_reports_it(monkeypatch):
    import time

    from nova.core import mcp_host, plugin_catalog

    monkeypatch.setattr("nova.secrets.get", lambda k: None)
    mcp_host.start([plugin_catalog.config_for(plugin_catalog.find("brave-search"))])
    for _ in range(50):
        if mcp_host.status().get("brave-search", "").startswith("needs key"):
            break
        time.sleep(0.1)
    assert mcp_host.status()["brave-search"] == "needs key: BRAVE_API_KEY"
    mcp_host.stop_all()


# ------------------------------------------------------------- ChatGPT-style login page

def test_login_page_config_and_desktop_flow():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from nova.sync import login_page

    snippet = '''const firebaseConfig = {
      apiKey: "AIzaSyX", authDomain: "nova-1.firebaseapp.com", projectId: "nova-1", appId: "1:2:web:3" };'''
    cfg = login_page.parse_config(snippet)
    assert cfg["apiKey"] == "AIzaSyX" and cfg["projectId"] == "nova-1"
    with pytest.raises(ValueError):
        login_page.parse_config("hello")
    login_page.configure(cfg)
    import os

    assert os.environ["NOVA_FIREBASE_PROJECT_ID"] == "nova-1"
    app = FastAPI()
    app.include_router(login_page.router)
    c = TestClient(app)
    html = c.get("/login").text
    assert 'window.NOVA_FIREBASE = {"apiKey": "AIzaSyX"' in html and "Continue with Microsoft" in html
    nonce = login_page.begin_desktop_login()
    assert login_page.desktop_result(nonce) is None
    assert c.post("/api/login/desktop", json={"nonce": "nope", "token": "t"}).status_code == 404
    assert c.post("/api/login/desktop", json={"nonce": nonce, "token": "tok", "name": "V", "email": "v@x.com"}).status_code == 200
    assert login_page.desktop_result(nonce) == {"token": "tok", "name": "V", "email": "v@x.com", "uid": "",
                                                "refresh_token": ""}
    assert login_page.desktop_result(nonce) is None  # used once
    login_page.configure({})


# ------------------------------------------------------------- robustness

def test_dropped_connection_mid_reply_is_handled(tmp_path, monkeypatch):
    """httpx2 errors (Wi-Fi drop while Gemini answers) must become a reply, not a crashed thread."""
    import httpx2

    from nova.core.actionlog import ActionLog
    from nova.core.assistant import Assistant

    s = Settings()
    s.provider = "gemini"
    s.offline_enabled = False
    a = Assistant(s, ActionLog(tmp_path / "a.db"), "key", lambda q: True, lambda *x: None)

    def boom(**kw):
        raise httpx2.ReadError("connection aborted")

    monkeypatch.setattr(a.provider.client.models, "generate_content", boom)
    reply = a.handle("explain how rainbows form", "typed")
    assert "internet" in reply.lower()

    def other(**kw):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(a.provider.client.models, "generate_content", other)
    assert "something went wrong" in a.handle("tell me a joke please", "typed").lower()


def test_retired_gemini_model_falls_through(tmp_path, monkeypatch):
    """A 404 'model no longer available' must move on to the next model, not fail the request."""
    from google.genai import errors

    from nova.core.actionlog import ActionLog
    from nova.core.assistant import Assistant

    s = Settings()
    s.provider = "gemini"
    a = Assistant(s, ActionLog(tmp_path / "a.db"), "key", lambda q: True, lambda *x: None)
    a.provider.model_override = "gemini-2.5-flash"
    tried = []

    class Ok:
        candidates = []
        prompt_feedback = None
        usage_metadata = None

    def gen(model, contents, config):
        tried.append(model)
        if model == "gemini-2.5-flash":
            raise errors.ClientError(404, {"error": {"code": 404, "message": "no longer available", "status": "NOT_FOUND"}})
        return Ok()

    monkeypatch.setattr(a.provider.client.models, "generate_content", gen)
    monkeypatch.setattr("time.sleep", lambda s: None)
    a.provider._generate(None)
    assert tried == ["gemini-2.5-flash", "gemini-flash-lite-latest"]  # no retries of the dead model


def test_settings_migration_drops_retired_models(tmp_path, monkeypatch):
    import json

    from nova import config

    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"settings_version": 3, "gemini_strong_model": "gemini-2.5-flash",
                             "gemini_model": "gemini-2.5-flash-lite"}))
    monkeypatch.setattr(config, "SETTINGS_FILE", f)
    s = config.Settings.load()
    # v4 maps the retired 2.5 models, v5 then moves the strong model off the overloaded flash-latest
    assert s.gemini_strong_model == "gemini-3.5-flash" and s.gemini_model == "gemini-flash-lite-latest"
    assert s.settings_version == 6


@pytest.mark.parametrize("saved, expected", [("claude-opus-5-5", "claude-opus-5-6"),
                                             ("claude-sonnet-5-5", "claude-sonnet-5-5")])
def test_settings_migration_moves_default_claude_model(tmp_path, monkeypatch, saved, expected):
    import json

    from nova import config

    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"settings_version": 5, "model": saved}))
    monkeypatch.setattr(config, "SETTINGS_FILE", f)
    assert config.Settings.load().model == expected


@pytest.mark.parametrize("version, saved, expected", [(5, "system", "dark"), (5, "light", "light"), (6, "system", "system")])
def test_settings_migration_starts_the_dark_space_look_once(tmp_path, monkeypatch, version, saved, expected):
    import json

    from nova import config

    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"settings_version": version, "theme": saved}))
    monkeypatch.setattr(config, "SETTINGS_FILE", f)
    assert config.Settings.load().theme == expected
