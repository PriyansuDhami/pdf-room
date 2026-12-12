import pytest
from fastapi.testclient import TestClient
from app import app
from nlp import intent

CHUNKS = [{"source": "resume.pdf", "page": 1, "text": "Priyansu Dhami student@example.com Education Graphic Era Hill UniversityDehradun, India B.Tech in Computer Science & Engineering — CGPA: 8.04/10 2022 – 2026 Projects QueryMind converts natural language to SQL. Technical Skills Languages: Python, Java, SQL Certifications Example Certificate"}]


@pytest.mark.parametrize("text,category", [("tell me about myself", "profile"), ("who am i", "profile"),
    ("how can i introduce myself", "introduction"), ("write an introduction for an interview", "introduction")])
def test_personal_intents(text, category):
    assert intent(text) == category


def test_summary_intro_and_revisions_are_grounded():
    with TestClient(app) as client:
        def ask(question, history=(), chunks=CHUNKS):
            response = client.post("/api/chat", json={"question": question, "mode": "Ask a question", "chunks": chunks, "history": list(history)})
            assert response.status_code == 200
            return response.json()
        summary = ask("tell me about myself")
        for fact in ("Priyansu Dhami", "Graphic Era Hill University", "Python", "QueryMind"):
            assert fact in summary["answer"]
        result = ask("how can i introduce myself")
        assert "Hi, I’m Priyansu Dhami" in result["answer"]
        assert "B.Tech" in result["answer"] and "Python" in result["answer"]
        assert "student@example.com" not in result["answer"]
        assert "Make it shorter" in result["followups"]
        history = [{"role": "user", "content": "how can i introduce myself"}, {"role": "assistant", "content": result["answer"]}]
        short = ask("Make it shorter", history)
        assert len(short["answer"]) < len(result["answer"])
        assert "Priyansu Dhami" in short["answer"]
        history += [{"role": "user", "content": "Make it shorter"}, {"role": "assistant", "content": short["answer"]}]
        formal = ask("Make it formal", history)
        assert "Hello, my name is Priyansu Dhami" in formal["answer"]
        assert "[S1]" in formal["answer"]
        assert "senior" not in formal["answer"].lower()
        # The draft itself restores context after the initial request leaves history.
        history = [{"role": "user", "content": "Make it shorter"}, {"role": "assistant", "content": short["answer"]}]
        assert "Hello, my name is Priyansu Dhami" in ask("Make it formal", history)["answer"]


def test_no_personal_facts_are_invented_or_mixed():
    with TestClient(app) as client:
        base = {"question": "how can i introduce myself", "mode": "Ask a question"}
        result = client.post("/api/chat", json={**base, "chunks": [{"source": "notes.pdf", "page": 1, "text": "Photosynthesis uses sunlight."}]}).json()
        assert "need a readable résumé" in result["answer"]
        other = {"source": "other.pdf", "page": 1, "text": "Student Name: Asha Rao\nSkills: JavaScript"}
        mixed = client.post("/api/chat", json={**base, "chunks": CHUNKS + [other]}).json()
        assert "more than one person" in mixed["answer"]
