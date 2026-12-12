import json

import httpx
import pytest

import local_engine
import study
from rag import Chunk


@pytest.mark.parametrize("url,hosted,token", [
    ("http://127.0.0.1:11434", False, ""),
    ("http://ollama:11434", False, ""),
    ("https://inference.example.com", True, "test-token"),
])
def test_valid_inference_configuration(url, hosted, token):
    local_engine.validate_config(url, hosted, token)


@pytest.mark.parametrize("url,token", [
    ("http://127.0.0.1:11434", "test-token"),
    ("http://inference.example.com", "test-token"),
    ("https://inference.example.com", ""),
    ("https://inference.example.com", "   "),
    ("https://user:password@inference.example.com", "test-token"),
    ("https://inference.example.com?key=secret", "test-token"),
    ("https://inference.example.com#token", "test-token"),
])
def test_hosted_configuration_rejects_missing_or_unsafe_settings(url, token):
    with pytest.raises(ValueError):
        local_engine.validate_config(url, True, token)


def test_authentication_reaches_all_inference_calls(monkeypatch):
    monkeypatch.setenv("PDF_CHAT_ENGINE", "local")
    monkeypatch.setenv("OLLAMA_API_KEY", "test-token-not-a-real-secret")
    monkeypatch.setattr(local_engine, "_status", (0, set()))
    original_client = httpx.Client
    calls = []

    def handle(request):
        assert request.headers["Authorization"] == "Bearer test-token-not-a-real-secret"
        calls.append(request.url.path)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": local_engine.CHAT_MODEL}, {"name": local_engine.EMBED_MODEL}]})
        payload = json.loads(request.content)
        assert payload["keep_alive"] == "20m"
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[1., 0.]]})
        if not payload["messages"]:
            return httpx.Response(200, json={"done": True})
        result = {"answer": "Chlorophyll absorbs sunlight.", "supported": True, "source_ids": [1]}
        if "questions" in payload["format"]["properties"]:
            result = {"title": "Practice", "questions": [{"question": "What absorbs sunlight?", "answer": "Chlorophyll", "explanation": "Chlorophyll absorbs sunlight.", "source_ids": [1]}]}
        return httpx.Response(200, json={"message": {"content": json.dumps(result)}})

    monkeypatch.setattr(local_engine.httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(handle)))
    chunk = Chunk("biology.pdf", 1, "Chlorophyll absorbs sunlight.")
    assert local_engine.embeddings([chunk.text])
    local_engine.warm_chat()
    assert local_engine.generate("What absorbs sunlight?", "Ask a question", [(chunk, 1)], [])
    assert study.generate("quiz", [chunk])
    assert calls == ["/api/tags", "/api/embed", "/api/chat", "/api/chat", "/api/chat"]


def test_chat_prompt_stays_bounded_with_long_history(monkeypatch):
    monkeypatch.setattr(local_engine, "models", lambda: {local_engine.CHAT_MODEL})
    original_client = httpx.Client

    def handle(request):
        payload = json.loads(request.content)
        context = json.loads(payload["messages"][1]["content"])
        assert len(context["sources"]) == 4
        assert len(context["recent_chat"]) == 4
        assert all(len(turn["content"]) <= 800 for turn in context["recent_chat"])
        # Chat, notes and warm-up share context size to avoid reloading weights
        # when switching between tools.
        assert payload["options"]["num_ctx"] == 8192
        return httpx.Response(200, json={"message": {"content": json.dumps({"answer": "Plants use sunlight.", "supported": True, "source_ids": [1]})}})

    monkeypatch.setattr(local_engine.httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(handle)))
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": "x" * 16000} for i in range(6)]
    matches = [(Chunk("biology.pdf", i, "Plants use sunlight."), 1) for i in range(1, 7)]
    assert local_engine.generate("What do plants use?", "Ask a question", matches, history)
