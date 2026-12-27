import pytest

from nova.core import storage


def pytest_configure(config):
    config.addinivalue_line("markers", "routing: test that exercises smart model routing")


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Never touch the user's real %APPDATA%\\Nova database from tests."""
    from nova import config

    # Settings.load() saves after an upgrade: a test run once upgraded the owner's live settings.json this way
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "_current", None)
    monkeypatch.setattr("nova.core.load.tight", lambda: False)  # results must not depend on this PC's free memory
    storage.set_path(tmp_path / "storage.db")
    yield
    storage.set_path(tmp_path / "unused.db")
    from nova.agents import memory

    memory.set_profile("owner")  # a guest/kid request must not leak its memory profile into the next test


@pytest.fixture(autouse=True)
def no_smart_routing(request, monkeypatch):
    """Older tests expect the configured model; routing has its own tests (marked routing)."""
    if "routing" not in request.keywords:
        from nova.core import usage

        monkeypatch.setattr(usage, "pick_model", lambda settings, provider, text: None)


@pytest.fixture(autouse=True)
def no_prompt_enhancement(request, monkeypatch):
    """Picture tests count web calls; the real enhancer would also use the owner's Gemini key. Own test below."""
    if "enhance" not in request.node.name:
        from nova.agents import images

        monkeypatch.setattr(images, "enhance_prompt", lambda prompt: prompt)
