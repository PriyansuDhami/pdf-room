import base64
import json

from fastapi.testclient import TestClient
import httpx
import pytest

from app import app
import local_engine
from rag import Chunk
from test_app import pdf_bytes


@pytest.fixture
def gateway(monkeypatch):
    monkeypatch.setenv("PDF_CHAT_ENGINE", "gateway")
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("VERCEL_OIDC_TOKEN", "test-runtime-identity")
    monkeypatch.delenv("AI_GATEWAY_API_KEY", raising=False)
    monkeypatch.setattr(local_engine, "CHAT_MODEL", "google/gemini-2.5-flash-lite")
    monkeypatch.setattr(local_engine, "EMBED_MODEL", "openai/text-embedding-3-small")


def test_hosted_chat_embeddings_and_notes_use_runtime_identity(gateway, monkeypatch):
    original_client = httpx.Client
    requests = []

    def handle(request):
        assert request.url.host == "ai-gateway.vercel.sh"
        assert request.headers["authorization"] == "Bearer test-runtime-identity"
        assert request.headers["ai-gateway-auth-method"] == "oidc"
        body = json.loads(request.content)
        requests.append((request.url.path, body))
        if request.url.path == "/v1/embeddings":
            assert body["dimensions"] == 512
            assert all(not text.startswith("search_document:") for text in body["input"])
            return httpx.Response(200, json={"data": [{"index": i, "embedding": [1.] + [0.] * 511} for i in reversed(range(len(body["input"]))) ]})
        assert request.url.path == "/v1/chat/completions"
        schema = body["response_format"]["json_schema"]
        assert schema["strict"] is True
        assert schema["schema"]["additionalProperties"] is False
        assert "keep_alive" not in body and "options" not in body
        result = {"answer": "Plants convert sunlight into chemical energy.", "supported": True, "source_ids": [1]}
        if "sections" in schema["schema"]["properties"]:
            result = {"title": "Photosynthesis", "overview": "How plants use light.", "sections": [{"heading": "Energy", "points": [{"text": "Plants convert sunlight into chemical energy.", "source_ids": [1]}]}]}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(result)}}]})

    monkeypatch.setattr(local_engine.httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(handle)))
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["limited_demo"] is False
        indexed = client.post("/api/index", json={"files": [{"name": "biology.pdf", "data": base64.b64encode(pdf_bytes("Photosynthesis converts sunlight into chemical energy. Chlorophyll absorbs sunlight.")).decode()}]})
        assert indexed.status_code == 200
        data = indexed.json()
        assert data["embedding_model"] == "openai/text-embedding-3-small"
        assert len(data["chunks"][0]["embedding"]) == 512
        chat = client.post("/api/chat", json={"question": "Explain photosynthesis in simple words", "mode": "Ask a question", "chunks": data["chunks"], "embedding_model": data["embedding_model"]}).json()
        assert chat["engine"] == "gateway" and "[S1]" in chat["answer"]
        notes = client.post("/api/study", json={"kind": "notes", "chunks": data["chunks"]}).json()
        assert notes["engine"] == "gateway"
        assert "test-runtime-identity" not in json.dumps([health, data, chat, notes])
    assert [path for path, _ in requests].count("/v1/chat/completions") == 2


@pytest.mark.parametrize("bad_response", [
    {"choices": []},
    {"choices": [{"message": {"content": "invalid json"}}]},
    {"choices": [{"message": {"content": json.dumps({"answer": "Claim", "supported": True, "source_ids": [99]})}}]},
])
def test_hosted_responses_keep_source_validation(gateway, monkeypatch, bad_response):
    original_client = httpx.Client
    monkeypatch.setattr(local_engine.httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=bad_response))))
    assert local_engine.generate("Explain photosynthesis", "Ask a question", [(Chunk("x.pdf", 1, "Plants use sunlight."), 1)], []) is None


def test_missing_hosted_identity_is_not_treated_as_an_available_model(gateway, monkeypatch):
    monkeypatch.delenv("VERCEL_OIDC_TOKEN")
    assert local_engine.models() == set()
    with pytest.raises(ValueError, match="runtime identity"):
        local_engine.validate_config(hosted=False)


def test_runtime_request_identity_reaches_workers_without_cross_request_leaks(gateway, monkeypatch):
    monkeypatch.delenv("VERCEL_OIDC_TOKEN")
    original_client = httpx.Client
    observed = []

    def handle(request):
        observed.append(request.headers["authorization"])
        result = {"answer": "Photosynthesis uses sunlight.", "supported": True, "source_ids": [1]}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(result)}}]})

    monkeypatch.setattr(local_engine.httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(handle)))
    payload = {"question": "Explain photosynthesis", "mode": "Ask a question", "chunks": [{"source": "x.pdf", "page": 1, "text": "Photosynthesis uses sunlight to produce chemical energy."}]}
    with TestClient(app) as client:
        for token in ["test-request-one", "test-request-two"]:
            result = client.post("/api/chat", json=payload, headers={"x-vercel-oidc-token": token}).json()
            assert result["engine"] == "gateway"
            assert token not in json.dumps(result)
        assert client.post("/api/chat", json=payload).json()["engine"] == "basic"
    assert observed == ["Bearer test-request-one", "Bearer test-request-two"]
    assert local_engine.request_identity.get() == ""


def test_hosted_service_failure_uses_the_document_fallback(gateway, monkeypatch):
    original_client = httpx.Client
    monkeypatch.setattr(local_engine.httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(lambda request: httpx.Response(429, json={"error": "Rate limited"}))))
    with TestClient(app) as client:
        response = client.post("/api/chat", json={"question": "Explain photosynthesis", "mode": "Ask a question", "chunks": [{"source": "x.pdf", "page": 1, "text": "Photosynthesis uses sunlight to produce chemical energy."}]}).json()
    assert response["engine"] == "basic"
    assert "Photosynthesis" in response["answer"] and response["notice"]
