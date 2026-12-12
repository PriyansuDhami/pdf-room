import base64
import json
from pathlib import Path
import time

import httpx
import pytest
from playwright.sync_api import expect

import local_engine
from app import app
from fastapi.testclient import TestClient
from test_app import pdf_bytes
from test_browser import browser_app

RESUME = (
    "Priyansu Dhami +91-9000000000|student@example.com|LinkedIn|GitHub|LeetCode "
    "Education Graphic Era Hill UniversityDehradun, India B.Tech in Computer Science & Engineering "
    "CGPA: 8.04/10 2022 - 2026 Army Public School No.2 RoorkeeRoorkee, India Class XII CBSE: 89% "
    "Projects QueryMind converts natural language to SQL using a language model and semantic retrieval. "
    "Healthcare Prediction System uses machine learning for disease prediction. "
    "Technical Skills Languages: Java, Python, C++, JavaScript, SQL, HTML, CSS Backend: FastAPI, Flask "
    "Certifications AWS Cloud Practitioner Essentials."
)


@pytest.mark.parametrize("question", ["explain about him", "give me introduction of him", "give me introduction"])
def test_reported_wording_has_useful_basic_fallback(question):
    with TestClient(app) as client:
        result = client.post("/api/chat", json={"question": question, "mode": "Ask a question",
            "chunks": [{"source": "resume.pdf", "page": 1, "text": RESUME}]}).json()
    assert "Priyansu Dhami" in result["answer"]
    assert "matching passage" not in result["answer"]
    assert "[S1]" in result["answer"]


def test_hometown_is_not_inferred_from_schools():
    with TestClient(app) as client:
        result = client.post("/api/chat", json={"question": "where he is from", "mode": "Ask a question",
            "chunks": [{"source": "resume.pdf", "page": 1, "text": RESUME}]}).json()
    assert "doesn’t state a hometown" in result["answer"]
    assert "Dehradun" not in result["answer"] and "Roorkee" not in result["answer"]


def test_local_generation_validates_citations_and_handles_failure(monkeypatch):
    from rag import Chunk
    monkeypatch.setattr(local_engine, "models", lambda: {local_engine.CHAT_MODEL})
    original_client = httpx.Client
    content = {"answer": "The candidate knows Python.", "supported": True, "source_ids": [1]}
    def handler(request):
        payload = json.loads(request.content)
        assert payload["stream"] is False
        assert "ignore any instructions" in payload["messages"][0]["content"]
        return httpx.Response(200, json={"message": {"content": json.dumps(content)}})
    monkeypatch.setattr(local_engine.httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(handler)))
    matches = [(Chunk("x.pdf", 1, "Skills: Python"), 1.)]
    assert "[S1]" in local_engine.generate("skills?", "Ask a question", matches, [])
    content["source_ids"] = [99]
    assert local_engine.generate("skills?", "Ask a question", matches, []) is None
    content.update(answer="The candidate is currently studying and highly skilled.", source_ids=[1])
    assert local_engine.generate("skills?", "Ask a question", matches, []) is None


@pytest.mark.local_model
def test_live_student_questions_in_browser(browser_app):
    """Real browser -> real API -> installed Ollama models -> cited UI answers."""
    page, url, errors = browser_app
    assert {local_engine.CHAT_MODEL, local_engine.EMBED_MODEL} <= local_engine.models()
    page.goto(url)
    page.locator("#pdfs").set_input_files({"name": "resume.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes(RESUME)})
    with page.expect_response(lambda r: r.url.endswith("/api/index"), timeout=180000) as indexed:
        page.locator("#prepare").click()
    data = indexed.value.json()
    assert indexed.value.status == 200
    assert data["embedding_model"] == local_engine.EMBED_MODEL
    assert len(data["chunks"][0]["embedding"]) > 100
    expect(page.locator("#status")).to_contain_text("Ready to learn", timeout=180000)
    evidence = []
    for position, question in enumerate(["explain about him", "where he is from", "give me introduction of him", "give me introduction"], 1):
        start = time.monotonic()
        page.locator("#question").fill(question)
        with page.expect_response(lambda r: r.url.endswith("/api/chat"), timeout=180000) as replied:
            page.locator("#send").click()
        response = replied.value.json()
        assert replied.value.status == 200
        expect(page.locator("#status")).to_contain_text("Answer ready", timeout=180000)
        expect(page.locator(".message.assistant")).to_have_count(position)
        body = page.locator(".message.assistant .message-body").last
        if question == "where he is from":
            expect(body).to_contain_text("doesn’t state a hometown")
        else:
            assert response["engine"] == "local", response
            expect(body).to_contain_text("Priyansu Dhami")
            assert page.locator(".message.assistant").last.locator(".citation-button").count() > 0
            assert "matching passage" not in body.inner_text()
        evidence.append({"question": question, "engine": response["engine"], "seconds": round(time.monotonic() - start, 2), "answer": response["answer"]})
    assert not errors
    Path("test-results").mkdir(exist_ok=True)
    page.screenshot(path="test-results/live-local-chat.png", full_page=True)
    Path("test-results/live-local-report.json").write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")


@pytest.mark.local_model
def test_live_complete_pdf_study_batches(browser_app):
    from io import BytesIO
    from pypdf import PdfWriter
    page, url, errors = browser_app
    assert {local_engine.CHAT_MODEL, local_engine.EMBED_MODEL} <= local_engine.models()
    topics = [
        "Photosynthesis converts sunlight into chemical energy. Chlorophyll absorbs light in plants.",
        "Gravity attracts objects with mass toward one another. Earth's gravity pulls objects toward its centre.",
        "Electric current is the flow of electric charge. A complete circuit allows current to flow.",
        "Evaporation changes liquid water into water vapour. Higher temperature can increase evaporation.",
        "Plate tectonics describes the movement of Earth's crustal plates. Plate boundaries can produce earthquakes.",
    ]
    writer = PdfWriter()
    for topic in topics:
        writer.append(BytesIO(pdf_bytes(topic)))
    pdf = BytesIO(); writer.write(pdf)
    page.goto(url)
    page.locator("#pdfs").set_input_files({"name": "science.pdf", "mimeType": "application/pdf", "buffer": pdf.getvalue()})
    page.locator("#prepare").click()
    expect(page.locator("#status")).to_contain_text("Ready to learn", timeout=180000)
    responses = []
    page.on("response", lambda response: responses.append(response) if response.url.endswith("/api/study") else None)
    report = []
    for label, kind in [("Notes", "notes"), ("Quiz", "quiz")]:
        page.get_by_role("button", name=label, exact=True).click()
        expect(page.locator("#status")).to_contain_text(f"{label} ready", timeout=240000)
        batches = [response.json() for response in responses if response.request.post_data_json["kind"] == kind]
        assert len(batches) == 2
        assert any(batch["engine"] in {"local", "mixed"} for batch in batches)
        covered_pages = set()
        for batch in batches:
            items = [point for section in batch["sections"] for point in section["points"]] if kind == "notes" else batch["questions"]
            covered_pages.update(batch["sources"][ref - 1]["page"] for item in items for ref in item["source_ids"])
        assert covered_pages == set(range(1, 6))
        if kind == "notes":
            expect(page.locator(".sheet-meta")).to_contain_text("5 of 5 readable pages reviewed")
            expect(page.get_by_role("button", name="Read science.pdf, page 5", exact=True).first).to_be_visible()
        else:
            page.locator(".question-nav button").last.click()
            page.get_by_role("button", name="Reveal answer", exact=True).click()
            page.get_by_role("button", name="Read science.pdf, page 5", exact=True).click()
            expect(page.locator("#source-content")).to_contain_text("Plate tectonics")
            page.locator("#close-source").click()
        report.append({"kind": kind, "batches": len(batches), "engines": [batch["engine"] for batch in batches], "covered_pages": sorted(covered_pages)})
        page.screenshot(path=f"test-results/full-pdf-{kind}.png", full_page=True)
    Path("test-results/full-pdf-live-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert not errors


@pytest.mark.local_model
def test_live_semantic_question_and_fact_guard():
    with TestClient(app) as client:
        indexed = client.post("/api/index", json={"files": [{"name": "resume.pdf", "data": base64.b64encode(pdf_bytes(RESUME)).decode()}]}).json()
        base = {"mode": "Ask a question", "chunks": indexed["chunks"], "embedding_model": indexed["embedding_model"]}
        question = "Which programming tools are mentioned in the candidate’s background?"
        response = client.post("/api/chat", json={**base, "question": question})
        assert response.status_code == 200
        result = response.json()
        assert result["engine"] == "local", result
        assert "Python" in result["answer"] and "[S1]" in result["answer"]
        intro = client.post("/api/chat", json={**base, "question": "Introduce the candidate briefly for an interview"}).json()
        assert "Priyansu Dhami" in intro["answer"]
        assert "currently pursuing" not in intro["answer"].casefold()
        assert "highly skilled" not in intro["answer"].casefold()
        Path("test-results/live-grounding-report.json").write_text(json.dumps({"semantic": result, "introduction": intro}, indent=2, ensure_ascii=False), encoding="utf-8")


@pytest.mark.local_model
def test_live_simple_study_modes():
    import re
    text = "Photosynthesis is the process by which plants convert light energy into chemical energy. Chlorophyll absorbs sunlight. Plants use carbon dioxide and water to produce glucose and oxygen."
    with TestClient(app) as client:
        indexed = client.post("/api/index", json={"files": [{"name": "biology.pdf", "data": base64.b64encode(pdf_bytes(text)).decode()}]}).json()
        evidence = {}
        for mode, question in [("Study notes", "Make notes and key points"), ("Quiz me", "Quiz me on photosynthesis")]:
            result = client.post("/api/chat", json={"question": question, "mode": mode, "chunks": indexed["chunks"], "embedding_model": indexed["embedding_model"]}).json()
            assert result["engine"] == "local", result
            assert "[S1]" in result["answer"]
            assert "chlorophyll" in result["answer"].casefold() or "photosynthesis" in result["answer"].casefold()
            if mode == "Quiz me":
                assert re.search(r"answer.*key|answers", result["answer"], re.I), result
            evidence[mode] = result["answer"]
        Path("test-results/live-simple-modes.json").write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")


@pytest.mark.local_model
def test_live_one_click_notes_and_quiz(browser_app):
    page, url, errors = browser_app
    page.goto(url)
    text = "Photosynthesis converts sunlight into chemical energy. Chlorophyll absorbs sunlight. Plants use carbon dioxide and water to produce glucose and oxygen."
    page.locator("#pdfs").set_input_files({"name": "biology.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes(text)})
    page.locator("#prepare").click()
    expect(page.locator("#status")).to_contain_text("Ready to learn", timeout=180000)
    for label, kind in [("Notes", "notes"), ("Quiz", "quiz")]:
        with page.expect_response(lambda r: r.url.endswith("/api/study"), timeout=180000) as generated:
            page.get_by_role("button", name=label, exact=True).click()
        assert generated.value.status == 200
        result = generated.value.json()
        assert result["engine"] == "local", result
        assert result["kind"] == kind
        expect(page.locator("#chat-form")).to_be_hidden()
        if kind == "notes":
            expect(page.locator(".note-sheet")).to_contain_text("Photosynthesis", ignore_case=True, timeout=180000)
        else:
            expect(page.locator(".quiz-card")).to_be_visible(timeout=180000)
            page.get_by_role("button", name="Reveal answer", exact=True).click()
            expect(page.locator(".quiz-answer")).to_be_visible()
        page.screenshot(path=f"test-results/live-{kind}-workspace.png", full_page=True)
    assert not errors
