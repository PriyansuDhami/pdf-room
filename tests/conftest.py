import pytest


@pytest.fixture(autouse=True)
def engine_mode(request, monkeypatch):
    # Keep ordinary regressions deterministic; live-model checks run separately.
    monkeypatch.setenv("PDF_CHAT_ENGINE", "local" if request.node.get_closest_marker("local_model") else "basic")
