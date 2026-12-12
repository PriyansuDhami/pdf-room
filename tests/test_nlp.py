import pytest
from nlp import normalize_question, search_terms, intent, requested_mode, resolve_followup
from rag import Chunk, retrieve, answer


@pytest.mark.parametrize("text,expected", [
    ("wht is my nam", "what is my name"),
    ("his skils", "his skills"),
    ("explain photosynthsis", "explain photosynthesis"),
    ("unknown blackhole", "unknown blackhole"),
])
def test_typo_normalization(text, expected):
    actual, fixes = normalize_question(text, {"photosynthesis"})
    assert actual == expected
    assert bool(fixes) == (actual != text)


@pytest.mark.parametrize("question,expected", [
    ("name", "name"), ("whose name is in the file", "name"),
    ("what can he do?", "skills"), ("what are his qualifications", "education"),
    ("where did they study?", "education"), ("what is his email", "email"),
    ("contact number", "phone"), ("summarize this", "summary"),
    ("what is this pdf about?", "summary"), ("what can i ask", "help"),
    ("hi", "greeting"), ("what is photosynthesis", "search"),
    ("what is the project name", "projects"),
])
def test_intents(question, expected):
    assert intent(question) == expected


def test_word_forms_synonyms_and_unrelated_questions():
    chunks = [Chunk("r.pdf", 1, "Education: Computer science at Example University. Skills: Python and Java."),
              Chunk("r.pdf", 2, "Plants absorb sunlight through chlorophyll.")]
    assert retrieve("qualifications", chunks)[0][0].page == 1
    assert retrieve("what can he do", chunks)[0][0].page == 1
    assert retrieve("plant absorbs sunlight", chunks)[0][0].page == 2
    assert retrieve("quantum mechanics", chunks) == []
    assert search_terms("skills") == search_terms("abilities")


def test_followups_and_auto_study_modes():
    assert "photosynthesis" in resolve_followup("tell me more", "explain photosynthesis")
    assert resolve_followup("what is his name", "explain photosynthesis") == "what is his name"
    assert requested_mode("quiz me on plants", "Ask a question") == "Quiz me"
    assert requested_mode("give me key points", "Ask a question") == "Study notes"
    assert requested_mode("summarize this pdf", "Ask a question") == "Study notes"
    assert requested_mode("plants", "Study notes") == "Study notes"


def test_email_without_label_and_section_extraction():
    chunks = [Chunk("r.pdf", 1, "Priyansu Dhami +91-9000000000|student@example.com|LinkedIn Education Example University Projects QueryMind Technical Skills Languages: Python, Java Certifications Example Certificate")]
    for question, expected in [("what is his email", "student@example.com"),
                               ("what can he do", "Python, Java"),
                               ("where did he study", "Example University"),
                               ("phone number", "+91-9000000000")]:
        result = answer(question, "Ask a question", retrieve(question, chunks))
        assert expected in result and "[S1]" in result
    assert "Certifications" not in answer("his skills", "Ask a question", retrieve("his skills", chunks))
