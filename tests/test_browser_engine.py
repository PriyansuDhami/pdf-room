from fastapi.testclient import TestClient
import app
import local_engine


def test_browser_engine_disables_every_server_inference_call(monkeypatch):
    monkeypatch.setenv("PDF_CHAT_ENGINE", "browser")
    monkeypatch.setenv("VERCEL", "1")
    assert not local_engine.enabled()
    assert not local_engine.gateway_enabled()
    send = local_engine.httpx.Client.send
    def local_only(client, request, *args, **kwargs):
        assert request.url.host == "testserver", "No external inference allowed"
        return send(client, request, *args, **kwargs)
    monkeypatch.setattr(local_engine.httpx.Client, "send", local_only)
    with TestClient(app.app) as client:
        config = client.get("/api/health").json()
        assert config == {"status": "ok", "browser_chat": True, "limited_demo": False}
        chunks = [{"source": "biology.pdf", "page": 1, "text": "Chlorophyll absorbs sunlight in leaves."},
                  {"source": "biology.pdf", "page": 2, "text": "Roots absorb water from soil."}]
        response = client.post("/api/chat", json={"question": "What absorbs sunlight?\nWhat absorbs water?", "mode": "Ask a question", "chunks": chunks}).json()
        assert len(response["generation_tasks"]) == 2
        for task in response["generation_tasks"]:
            assert task["generate"]
            assert all(1 <= ref <= len(response["sources"]) for ref in task["source_ids"])
        assert client.post("/api/study", json={"kind": "notes", "chunks": chunks}).status_code == 200


def test_browser_generation_context_respects_page_range(monkeypatch):
    monkeypatch.setenv("PDF_CHAT_ENGINE", "browser")
    with TestClient(app.app) as client:
        result = client.post("/api/chat", json={"question": "Explain this in simple words", "mode": "Ask a question", "page_from": 2, "page_to": 2, "chunks": [
            {"source": "science.pdf", "page": 1, "text": "Hidden page photosynthesis."},
            {"source": "science.pdf", "page": 2, "text": "Roots take water from the soil."},
        ]}).json()
        assert result["sources"]
        assert all(source["page"] == 2 for source in result["sources"])
