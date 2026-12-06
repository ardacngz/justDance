import pytest


def pytest_configure(config):
    config.addinivalue_line("markers", "model: runs the Beat This! model (downloads it on first use)")


@pytest.fixture(autouse=True)
def no_real_fal(monkeypatch):
    """Tests must never reach fal: creating the real client fails loudly."""
    from analysis import fal

    def refuse(self, *args, **kwargs):
        raise AssertionError("a test tried to create the real fal client")

    monkeypatch.setattr(fal.FalHttpClient, "__init__", refuse)
