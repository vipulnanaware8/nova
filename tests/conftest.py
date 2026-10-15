import pytest

from nova.core import storage


def pytest_configure(config):
    config.addinivalue_line("markers", "routing: test that exercises smart model routing")


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path):
    """Never touch the user's real %APPDATA%\\Nova database from tests."""
    storage.set_path(tmp_path / "storage.db")
    yield
    storage.set_path(tmp_path / "unused.db")


@pytest.fixture(autouse=True)
def no_smart_routing(request, monkeypatch):
    """Older tests expect the configured model; routing has its own tests (marked routing)."""
    if "routing" not in request.keywords:
        from nova.core import usage

        monkeypatch.setattr(usage, "pick_model", lambda settings, provider, text: None)
