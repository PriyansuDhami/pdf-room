import json

from fastapi.testclient import TestClient
import httpx
import pytest

from app import app
from rag import Chunk
import local_engine
import study


CHUNKS = [
    {"source": "chapter.pdf", "page": 1, "text": "Photosynthesis converts sunlight into chemical energy. Chlorophyll absorbs sunlight."},
    {"source": "chapter.pdf", "page": 2, "text": "Mitochondria release energy through cellular respiration. Respiration produces ATP."},
]


def test_one_request_builds_notes_and_quiz_without_a_question():
    with TestClient(app) as client:
        notes = client.post("/api/study", json={"kind": "notes", "chunks": CHUNKS})
        assert notes.status_code == 200
        data = notes.json()
        points = [p for section in data["sections"] for p in section["points"]]
        assert any("Photosynthesis" in p["text"] for p in points)
        assert any("Mitochondria" in p["text"] for p in points)
        assert {p["source_ids"][0] for p in points} == {1, 2}
        quiz = client.post("/api/study", json={"kind": "quiz", "chunks": CHUNKS}).json()
        assert len(quiz["questions"]) >= 4
        assert all(q["question"] and q["answer"] and q["explanation"] and q["source_ids"] for q in quiz["questions"])


def test_study_page_scope_and_invalid_inputs():
    with TestClient(app) as client:
        result = client.post("/api/study", json={"kind": "notes", "chunks": CHUNKS, "page_from": 2, "page_to": 2}).json()
        assert len(result["sources"]) == 1 and result["sources"][0]["page"] == 2
        assert "Photosynthesis" not in json.dumps(result["sections"])
        assert client.post("/api/study", json={"kind": "notes", "chunks": CHUNKS, "page_from": 3, "page_to": 4}).status_code == 400
        assert client.post("/api/study", json={"kind": "notes", "chunks": CHUNKS, "page_from": 2, "page_to": 1}).status_code == 400
        assert client.post("/api/study", json={"kind": "flashcards", "chunks": CHUNKS}).status_code == 422
        assert client.post("/api/study", json={"kind": "quiz", "chunks": []}).status_code == 422


def test_context_includes_every_passage_in_the_selected_document():
    chunks = [Chunk("book.pdf", i + 1, f"Chapter {i + 1} includes a different topic and explanation.") for i in range(40)]
    selected, total = study.context_chunks(chunks, (1, 40))
    assert total == 40 and selected == chunks
    assert selected[0].page == 1 and selected[-1].page == 40


def test_bad_model_citations_fall_back_to_source_text(monkeypatch):
    monkeypatch.setattr(local_engine, "models", lambda: {local_engine.CHAT_MODEL})
    raw_client = httpx.Client
    def handler(request):
        invalid = {"title": "Notes", "overview": "Summary", "sections": [{"heading": "Topic", "points": [{"text": "An unsupported claim", "source_ids": [99]}]}]}
        return httpx.Response(200, json={"message": {"content": json.dumps(invalid)}})
    monkeypatch.setattr(study.httpx, "Client", lambda **kwargs: raw_client(transport=httpx.MockTransport(handler)))
    result = study.build("notes", [Chunk(**CHUNKS[0])], (1, 2))
    assert result["engine"] == "basic"
    assert "unsupported claim" not in json.dumps(result)
    assert result["sections"][0]["points"][0]["source_ids"] == [1]


@pytest.mark.parametrize("kind", ["notes", "quiz"])
def test_all_pages_have_study_material_beyond_the_old_sample_limit(kind):
    chunks = [Chunk("book.pdf", i, f"Topic{i} describes a distinct scientific principle. Example{i} explains how it works.") for i in range(1, 41)]
    result = study.build(kind, chunks, (1, 40))
    items = [p for section in result["sections"] for p in section["points"]] if kind == "notes" else result["questions"]
    assert {i for item in items for i in item["source_ids"]} == set(range(1, 41))
    assert all(f"Topic{i}" in json.dumps(result) for i in range(1, 41))
    assert result["scope"] == {"selected_passages": 40, "total_passages": 40, "pages": 40}
    if kind == "quiz":
        assert len(items) > 5


@pytest.mark.parametrize("kind", ["notes", "quiz"])
def test_missing_model_topics_are_supplemented_and_citations_remapped(kind, monkeypatch):
    calls = []

    def partial_generation(kind, chunks):
        calls.append(chunks)
        if kind == "notes":
            return {"title": "Notes", "overview": "Overview", "sections": [{"heading": "First topic", "points": [{"text": chunks[0].text, "source_ids": [1]}]}]}
        return {"title": "Quiz", "questions": [{"question": "Explain the first topic.", "answer": chunks[0].text, "explanation": chunks[0].text, "source_ids": [1]}]}

    monkeypatch.setattr(study, "generate", partial_generation)
    chunks = [Chunk("book.pdf", i, f"Chapter {i} covers topic{i} and example{i}.") for i in range(1, 18)]
    result = study.build(kind, chunks, (1, 17))
    items = [p for section in result["sections"] for p in section["points"]] if kind == "notes" else result["questions"]
    assert [c for batch in calls for c in batch] == chunks
    assert max(map(len, calls)) <= 4
    assert {i for item in items for i in item["source_ids"]} == set(range(1, 18))
    assert result["engine"] == "mixed"
    for item in items:
        for ref in item["source_ids"]:
            assert f"topic{ref}" in (item.get("text") or item["explanation"])


def test_coverage_keeps_formulas_short_points_and_separate_files():
    chunks = [Chunk("physics.pdf", 1, "F = ma\nForce equals mass times acceleration."), Chunk("biology.pdf", 1, "DNA\nDNA carries genetic information.")]
    result = study.build("notes", chunks, (1, 1))
    assert result["scope"]["pages"] == 2
    points = [p for section in result["sections"] for p in section["points"]]
    assert any(p["text"] == "F = ma" and p["source_ids"] == [1] for p in points)
    assert any(p["text"] == "DNA" and p["source_ids"] == [2] for p in points)


@pytest.mark.parametrize("kind", ["notes", "quiz"])
def test_long_unpunctuated_passages_are_not_dropped_or_rejected(kind):
    chunk = Chunk("code.pdf", 1, "x" * 1800)
    result = study.build(kind, [chunk], (1, 1))
    assert result["scope"]["selected_passages"] == 1
    items = [p for section in result["sections"] for p in section["points"]] if kind == "notes" else result["questions"]
    assert items and items[0]["source_ids"] == [1]
