"""Full-stack browser checks: real PDF parsing and HTTP, no external provider."""
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import sync_playwright, expect

import app as api
from test_app import pdf_bytes


@pytest.fixture
def browser_app():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(api.app, log_level="error", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(.05)
    assert server.started, "Test HTTP server did not start"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1100})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            yield page, f"http://127.0.0.1:{port}", errors
        finally:
            browser.close()
            server.should_exit = True
            thread.join(timeout=5)
            listener.close()


def prepare(page, url, name="biology.pdf", data=None):
    page.goto(url)
    page.locator("#pdfs").set_input_files({"name": name, "mimeType": "application/pdf", "buffer": data or pdf_bytes("Photosynthesis uses light energy.")})
    page.locator("#prepare").click()
    expect(page.locator("#status")).to_contain_text("Ready to learn")


def test_free_chat_opt_in_and_unsupported_device_recovery(browser_app, monkeypatch):
    monkeypatch.setenv("PDF_CHAT_ENGINE", "browser")
    page, url, errors = browser_app
    page.add_init_script("Object.defineProperty(navigator, 'gpu', {value: undefined})")
    downloads = []
    page.on("request", lambda request: downloads.append(request.url) if "huggingface" in request.url else None)
    prepare(page, url)
    expect(page.locator("#browser-chat-panel")).to_be_visible()
    expect(page.locator("#browser-chat-detail")).to_contain_text("900 MB")
    assert not downloads
    expect(page.locator("#deployment-notice")).to_be_hidden()
    page.locator("#enable-browser-chat").click()
    expect(page.locator("#browser-chat-title")).to_have_text("Direct PDF answers are available")
    assert not downloads
    expect(page.locator("#send")).to_be_enabled()
    page.locator("#question").fill("Explain photosynthesis")
    page.locator("#send").click()
    expect(page.locator("#status")).to_contain_text("Answer ready")
    page.get_by_role("button", name="Notes", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Notes ready")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert not errors


def test_hosted_basic_demo_discloses_limited_conversation(browser_app, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    page, url, errors = browser_app
    page.goto(url)
    expect(page.locator("#deployment-notice")).to_be_visible()
    expect(page.locator("#deployment-notice")).to_contain_text("Full conversation is not connected yet")
    assert not errors


def test_browser_full_study_workflow(browser_app, tmp_path):
    page, url, errors = browser_app
    page.goto(url)
    expect(page.locator("#send")).to_be_disabled()
    page.locator("#prepare").click()
    expect(page.locator("#status")).to_contain_text("one to three PDFs")
    prepare(page, url)
    expect(page.locator("#send")).to_be_enabled()
    page.locator("#question").fill("Explain photosynthesis")
    page.locator("#send").click()
    expect(page.locator("#status")).to_contain_text("Answer ready")
    page.get_by_role("button", name="Notes", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Notes ready")
    expect(page.locator(".note-sheet")).to_contain_text("Photosynthesis")
    page.get_by_role("button", name="Quiz", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Quiz ready")
    expect(page.locator(".quiz-card")).to_be_visible()
    page.get_by_role("button", name="Chat", exact=True).click()
    expect(page.locator(".message.assistant")).to_have_count(1)
    page.locator(".sources summary").last.click()
    expect(page.locator(".passage").last).to_contain_text("biology.pdf · page 1")
    expect(page.locator(".passage").last).to_contain_text("Photosynthesis uses light energy.")
    with page.expect_download() as downloaded:
        page.locator("#download").click()
    path = tmp_path / "notes.txt"
    downloaded.value.save_as(path)
    assert "biology.pdf, page 1" in path.read_text(encoding="utf-8")
    assert "test-key-not-real" not in path.read_text(encoding="utf-8")
    assert page.evaluate("localStorage.length + sessionStorage.length") == 0
    page.locator("#clear").click()
    expect(page.locator(".message")).to_have_count(0)
    expect(page.locator("#send")).to_be_disabled()
    assert not errors


def test_browser_errors_recovery_and_long_followups(browser_app):
    page, url, errors = browser_app
    prepare(page, url)
    page.locator("#pdfs").set_input_files({"name": "broken.pdf", "mimeType": "application/pdf", "buffer": b"invalid"})
    expect(page.locator("#send")).to_be_disabled()
    page.locator("#prepare").click()
    expect(page.locator("#status")).to_contain_text("Could not read")
    prepare(page, url)
    # Three maximum-length questions used to produce a 6,002-character query,
    # which the API correctly rejected. Exercise the complete follow-up path.
    for i in range(3):
        page.locator("#question").fill("Photosynthesis " + str(i) + "x" * 1984)
        page.locator("#question").press("Enter")
        expect(page.locator("#status")).to_contain_text("Answer ready")
    page.locator(".page-options summary").click()
    page.locator("#page-from").fill("2")
    page.locator("#question").fill("Explain this photosynthesis")
    page.locator("#send").click()
    expect(page.locator("#status")).to_contain_text("valid page range")
    page.locator("#page-from").fill("1")
    # A server error must preserve the question and allow retry.
    page.route("**/api/chat", lambda route: route.fulfill(status=502, json={"detail": "Temporary provider failure"}))
    page.locator("#send").click()
    expect(page.locator("#status")).to_contain_text("Temporary provider failure")
    expect(page.locator("#question")).to_have_value("Explain this photosynthesis")
    expect(page.locator("#send")).to_be_enabled()
    page.unroute("**/api/chat")
    page.locator("#send").click()
    expect(page.locator("#status")).to_contain_text("Answer ready")
    assert not errors


def test_browser_name_and_multiple_questions(browser_app):
    page, url, errors = browser_app
    prepare(page, url, name="student.pdf", data=pdf_bytes("Student Name: Arjun Sharma Roll No: 42 Course: Computer Science"))
    for question in ["whose pdf is this", "tell me the name entered in the pdf"]:
        page.locator("#question").fill(question)
        page.locator("#send").click()
        expect(page.locator("#status")).to_contain_text("Answer ready")
        expect(page.locator(".message.assistant").last).to_contain_text("Arjun Sharma")
    page.locator("#question").fill("What is my name?\nWhat is the roll number?")
    page.locator("#send").click()
    expect(page.locator("#status")).to_contain_text("Answer ready")
    expect(page.locator(".message.assistant").last).to_contain_text("Arjun Sharma")
    expect(page.locator(".message.assistant").last).to_contain_text("42")
    expect(page.locator(".message.assistant")).to_have_count(3)
    page.locator(".sources summary").last.click()
    expect(page.locator(".passage").last).to_contain_text("student.pdf · page 1")
    assert not errors


def test_browser_unlabelled_resume_and_bare_name(browser_app):
    page, url, errors = browser_app
    text = "Priyansu Dhami +91-9000000000|student@example.com|LinkedIn|GitHub Education Graphic Era Hill University Projects QueryMind Technical Skills Python"
    prepare(page, url, name="resume.pdf", data=pdf_bytes(text))
    for question in ["whose name is in the file", "name", "i dont want the header whose resume is this"]:
        page.locator("#question").fill(question)
        page.locator("#send").click()
        expect(page.locator("#status")).to_contain_text("Answer ready")
        expect(page.locator(".message.assistant").last).to_contain_text("Priyansu Dhami")
        expect(page.locator(".message.assistant").last).not_to_contain_text("Résumé header")
    expect(page.get_by_text("See page", exact=True)).to_have_count(3)
    assert not errors


@pytest.mark.parametrize("width,height", [(1440, 1000), (390, 844)])
def test_first_time_student_with_natural_language(browser_app, width, height):
    page, url, errors = browser_app
    page.set_viewport_size({"width": width, "height": height})
    page.goto(url)
    expect(page.locator("#question")).to_be_disabled()
    page.get_by_role("button", name="Open PDF", exact=True).click()
    expect(page.locator("#status")).to_contain_text("one to three PDFs")
    resume = "Priyansu Dhami +91-9000000000|student@example.com|LinkedIn Education Example University B.Tech in Computer Science Projects QueryMind converts natural language to SQL. Technical Skills Languages: Python, Java Certifications Example Certificate"
    page.get_by_label("Choose PDF files").set_input_files({"name": "resume.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes(resume)})
    page.get_by_role("button", name="Open PDF", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Ready to learn")
    page.get_by_role("button", name="Whose name is in the file?").click()
    expect(page.locator(".message.assistant").last).to_contain_text("Priyansu Dhami")
    for question, expected in [("wht is my nam?", "Priyansu Dhami"),
                               ("his skils", "Python, Java"),
                               ("where did he study?", "Example University"),
                               ("what is his email?", "student@example.com"),
                               ("hello", "Ask about a topic"),
                               ("quiz me about projects", "Answer key"),
                               ("what is quantum entanglement", "couldn’t find")]:
        page.locator("#question").fill(question)
        page.locator("#question").press("Enter")
        expect(page.locator("#status")).to_contain_text("Answer ready")
        expect(page.locator(".message.assistant").last).to_contain_text(expected)
        if question == "his skils":
            expect(page.locator("#status")).to_contain_text("Understood")
    page.locator("#question").fill("name?\nWhere did he study?\nWhat are his skills?")
    page.locator("#send").click()
    expect(page.locator(".message.assistant").last).to_contain_text("Priyansu Dhami")
    expect(page.locator(".message.assistant").last).to_contain_text("Example University")
    expect(page.locator(".message.assistant").last).to_contain_text("Python, Java")
    page.locator("#question").fill("\n".join(["name?"] * 9))
    page.locator("#send").click()
    expect(page.locator("#status")).to_contain_text("up to eight")
    expect(page.locator("#question")).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.screenshot(path=f"test-results/student-{width}.png", full_page=True)
    page.get_by_role("button", name="Clear session").click()
    expect(page.locator("#suggestions button")).to_have_count(0)
    expect(page.locator("#question")).to_be_disabled()
    assert not errors


def test_student_upload_limits_and_change_document(browser_app):
    page, url, errors = browser_app
    page.goto(url)
    files = [{"name": f"part{i}.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes("Photosynthesis uses light energy.")} for i in range(4)]
    page.locator("#pdfs").set_input_files(files)
    page.locator("#prepare").click()
    expect(page.locator("#status")).to_contain_text("one to three PDFs")
    page.locator("#pdfs").set_input_files({"name": "large.pdf", "mimeType": "application/pdf", "buffer": b"x" * (2 * 1024 * 1024 + 1)})
    page.locator("#prepare").click()
    expect(page.locator("#status")).to_contain_text("at most 2 MB")
    prepare(page, url)
    page.get_by_role("button", name="Make notes and key points", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Notes ready")
    expect(page.locator(".note-sheet")).to_contain_text("Photosynthesis")
    page.locator("#pdfs").set_input_files({"name": "new.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes("Gravity attracts objects with mass.")})
    expect(page.locator(".message")).to_have_count(0)
    expect(page.locator("#question")).to_be_disabled()
    page.locator("#prepare").click()
    expect(page.locator("#status")).to_contain_text("Ready to learn")
    page.locator("#question").fill("What is gravity?")
    page.locator("#send").click()
    expect(page.locator(".message.assistant").last).to_contain_text("Gravity attracts")
    expect(page.locator(".message.assistant").last).not_to_contain_text("Photosynthesis")
    assert not errors


@pytest.mark.parametrize("width,height", [(1440, 900), (1366, 768), (390, 844), (320, 700)])
def test_professional_workspace_controls_and_layout(browser_app, width, height):
    import re
    page, url, errors = browser_app
    page.set_viewport_size({"width": width, "height": height})
    page.goto(url)
    text = page.locator("body").inner_text().lower()
    for jargon in ("api key", "embedding", "nlp", "rag", "model", "retrieved", "passages indexed"):
        assert not re.search(r"\b" + re.escape(jargon) + r"\b", text)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    if width >= 1100:
        bounds = page.locator("#prepare").bounding_box()
        assert bounds["y"] + bounds["height"] <= height, "Open PDF control is clipped on a laptop screen"
    Path("test-results").mkdir(exist_ok=True)
    page.screenshot(path=f"test-results/workspace-{width}.png", full_page=True)
    prepare(page, url, name="resume.pdf", data=pdf_bytes("Priyansu Dhami student@example.com Education Example University Skills Python"))
    page.get_by_role("button", name="Whose name is in the file?").click()
    expect(page.locator(".message.assistant .message-body")).to_contain_text("This résumé is for Priyansu Dhami")
    expect(page.locator(".message.assistant .message-body")).not_to_contain_text("[S1]")
    page.get_by_role("button", name="View source 1, page 1", exact=True).click()
    expect(page.locator(".passage")).to_be_visible()
    expect(page.locator(".passage")).to_contain_text("resume.pdf · page 1")
    page.screenshot(path=f"test-results/workspace-chat-{width}.png", full_page=True)
    page.get_by_role("button", name="New chat", exact=True).click()
    expect(page.locator(".message")).to_have_count(0)
    expect(page.locator(".file-name")).to_have_text("resume.pdf")
    expect(page.locator("#question")).to_be_enabled()
    page.get_by_role("button", name="Remove resume.pdf", exact=True).click()
    expect(page.locator("#document-count")).to_have_text("0")
    expect(page.locator("#question")).to_be_disabled()
    expect(page.locator("#new-chat")).to_be_disabled()
    assert not errors


def test_drop_upload_and_copy_answer(browser_app):
    import base64
    page, url, errors = browser_app
    page.goto(url)
    data = base64.b64encode(pdf_bytes("Student Name: Arjun Sharma Roll No: 42")).decode()
    transfer = page.evaluate_handle("""data => {
      const transfer = new DataTransfer();
      transfer.items.add(new File([Uint8Array.from(atob(data), c => c.charCodeAt(0))], 'dropped.pdf', {type:'application/pdf'}));
      return transfer;
    }""", data)
    page.locator("#drop-zone").dispatch_event("drop", {"dataTransfer": transfer})
    expect(page.locator(".file-name")).to_have_text("dropped.pdf")
    page.locator("#prepare").click()
    expect(page.locator("#status")).to_contain_text("Ready to learn")
    page.locator("#question").fill("What is my name?")
    page.locator("#send").click()
    expect(page.locator(".message.assistant")).to_contain_text("Arjun Sharma")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.get_by_role("button", name="Copy answer", exact=True).click()
    expect(page.get_by_role("button", name="Copied", exact=True)).to_be_visible()
    assert "Arjun Sharma" in page.evaluate("navigator.clipboard.readText()")
    assert not errors


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_three_simple_study_options(browser_app, width, height):
    page, url, errors = browser_app
    page.set_viewport_size({"width": width, "height": height})
    prepare(page, url)
    expect(page.locator(".modes button")).to_have_count(3)
    expect(page.get_by_role("button", name="Flashcards", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Key points", exact=True)).to_have_count(0)
    study_requests = []
    page.on("request", lambda request: study_requests.append(request.url) if request.url.endswith("/api/study") else None)
    page.locator("#question").fill("What is photosynthesis?")
    page.locator("#send").click()
    expect(page.locator("#status")).to_contain_text("Answer ready")
    page.get_by_role("button", name="Notes", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Notes ready")
    expect(page.locator("#chat-form")).to_be_hidden()
    expect(page.locator(".note-sheet")).to_contain_text("Photosynthesis")
    expect(page.locator("#conversation")).to_be_hidden()
    page.locator(".note-sheet .page-reference").first.click()
    expect(page.locator("#source-dialog")).to_be_visible()
    expect(page.locator("#source-content")).to_contain_text("Photosynthesis")
    page.get_by_role("button", name="Close source", exact=True).click()
    page.screenshot(path=f"test-results/notes-view-{width}.png", full_page=True)
    with page.expect_download() as notes:
        page.locator("#download").click()
    assert notes.value.suggested_filename == "pdf-room-notes.txt"
    page.get_by_role("button", name="Quiz", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Quiz ready")
    expect(page.locator(".quiz-answer")).to_have_count(0)
    page.locator("#quiz-response").fill("My attempt")
    page.get_by_role("button", name="Reveal answer", exact=True).click()
    expect(page.locator(".quiz-answer")).to_contain_text("photosynthesis")
    expect(page.locator(".quiz-progress-row")).to_contain_text("1 of")
    page.screenshot(path=f"test-results/quiz-view-{width}.png", full_page=True)
    page.get_by_role("button", name="Chat", exact=True).click()
    expect(page.locator("#chat-form")).to_be_visible()
    expect(page.locator(".message.assistant")).to_have_count(1)
    page.get_by_role("button", name="Notes", exact=True).click()
    page.get_by_role("button", name="Quiz", exact=True).click()
    expect(page.locator("#quiz-response")).to_have_value("My attempt")
    expect(page.locator(".quiz-answer")).to_be_visible()
    assert len(study_requests) == 2, "Switching views should reuse prepared study materials"
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert not errors


def test_study_range_quiz_navigation_and_retry(browser_app):
    from io import BytesIO
    from pypdf import PdfWriter
    page, url, errors = browser_app
    writer = PdfWriter()
    writer.append(BytesIO(pdf_bytes("Photosynthesis converts sunlight into chemical energy. Chlorophyll absorbs sunlight.")))
    writer.append(BytesIO(pdf_bytes("Mitochondria release energy through cellular respiration. Respiration produces ATP.")))
    result = BytesIO(); writer.write(result)
    prepare(page, url, name="chapters.pdf", data=result.getvalue())
    page.get_by_role("button", name="Notes", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Notes ready")
    expect(page.locator(".note-sheet")).to_contain_text("Photosynthesis")
    expect(page.locator(".note-sheet")).to_contain_text("Mitochondria")
    page.locator(".page-options summary").click()
    page.locator("#page-from").fill("2")
    page.locator("#page-from").press("Tab")
    expect(page.locator("#status")).to_contain_text("Notes ready")
    expect(page.locator(".note-sheet")).not_to_contain_text("Photosynthesis")
    expect(page.locator(".note-sheet")).to_contain_text("Mitochondria")
    page.get_by_role("button", name="Quiz", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Quiz ready")
    page.locator("#quiz-response").fill("First attempt")
    page.get_by_role("button", name="Reveal answer", exact=True).click()
    page.get_by_role("button", name="Next question", exact=False).click()
    expect(page.locator("#quiz-response")).to_have_value("")
    page.locator("#quiz-response").fill("Second attempt")
    page.get_by_role("button", name="Previous", exact=False).click()
    expect(page.locator("#quiz-response")).to_have_value("First attempt")
    expect(page.locator(".quiz-answer")).to_be_visible()
    page.get_by_role("button", name="Notes", exact=True).click()
    page.route("**/api/study", lambda route: route.fulfill(status=503, json={"detail": "Please try again shortly."}))
    page.locator("#refresh-notes").click()
    expect(page.locator("#notes-output")).to_contain_text("Please try again shortly.")
    page.unroute("**/api/study")
    page.get_by_role("button", name="Try again", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Notes ready")
    expect(page.locator(".note-sheet")).to_contain_text("Mitochondria")
    assert not errors


def test_complete_document_notes_and_question_bank_across_batches(browser_app, tmp_path):
    from io import BytesIO
    from pypdf import PdfWriter
    page, url, errors = browser_app
    page.set_viewport_size({"width": 390, "height": 844})
    writer = PdfWriter()
    for number in range(1, 18):
        writer.append(BytesIO(pdf_bytes(f"Topic{number} describes principle{number} in this chapter. Example{number} demonstrates application{number} in practice.")))
    pdf = BytesIO(); writer.write(pdf)
    prepare(page, url, name="complete-book.pdf", data=pdf.getvalue())
    requests = []
    page.on("request", lambda request: requests.append(request.post_data_json) if request.url.endswith("/api/study") else None)
    page.get_by_role("button", name="Notes", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Notes ready", timeout=30000)
    for number in range(1, 18):
        expect(page.locator(".note-sheet")).to_contain_text(f"Topic{number}")
    expect(page.locator(".sheet-meta")).to_contain_text("17 of 17 readable pages reviewed")
    page.get_by_role("button", name="Read complete-book.pdf, page 17", exact=True).first.click()
    expect(page.locator("#source-content")).to_contain_text("Topic17")
    page.locator("#close-source").click()
    with page.expect_download() as saved:
        page.locator("#download").click()
    exported = tmp_path / "full-notes.txt"; saved.value.save_as(exported)
    assert "Topic17" in exported.read_text(encoding="utf-8")
    page.get_by_role("button", name="Quiz", exact=True).click()
    expect(page.locator("#status")).to_contain_text("Quiz ready", timeout=30000)
    assert page.locator(".question-nav button").count() > 5
    page.locator(".question-nav button").last.click()
    page.get_by_role("button", name="Reveal answer", exact=True).click()
    expect(page.locator(".quiz-answer")).to_contain_text("17")
    page.get_by_role("button", name="Read complete-book.pdf, page 17", exact=True).click()
    expect(page.locator("#source-content")).to_contain_text("Topic17")
    page.locator("#close-source").click()
    for kind in ("notes", "quiz"):
        batches = [request for request in requests if request["kind"] == kind]
        assert len(batches) == 5 and all(len(request["chunks"]) <= 4 for request in batches)
        assert [chunk["page"] for request in batches for chunk in request["chunks"]] == list(range(1, 18))
    before = len(requests)
    page.get_by_role("button", name="Notes", exact=True).click()
    assert len(requests) == before
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert not errors



def test_personal_summary_introduction_and_followup_buttons(browser_app):
    page, url, errors = browser_app
    text = "Priyansu Dhami student@example.com Education Example University B.Tech Projects QueryMind converts natural language to SQL. Technical Skills Python, Java Certifications Example Certificate"
    prepare(page, url, name="resume.pdf", data=pdf_bytes(text))
    page.get_by_role("button", name="Tell me about myself", exact=True).click()
    expect(page.locator(".message.assistant").last).to_contain_text("Priyansu Dhami")
    expect(page.locator(".message.assistant").last).to_contain_text("Python")
    page.get_by_role("button", name="How can I introduce myself?", exact=True).click()
    expect(page.locator(".message.assistant").last).to_contain_text("Hi, I’m Priyansu Dhami")
    page.get_by_role("button", name="Make it shorter", exact=True).click()
    expect(page.locator(".message.assistant").last).to_contain_text("Hi, I’m Priyansu Dhami")
    page.get_by_role("button", name="Make it formal", exact=True).click()
    expect(page.locator(".message.assistant").last).to_contain_text("Hello, my name is Priyansu Dhami")
    page.get_by_role("button", name="New chat", exact=True).click()
    expect(page.get_by_role("button", name="Tell me about myself", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Make it shorter", exact=True)).to_have_count(0)
    assert not errors


@pytest.mark.parametrize("width,height", [(1440, 1100), (390, 844)])
def test_browser_layout_and_untrusted_text(browser_app, width, height):
    page, url, errors = browser_app
    page.set_viewport_size({"width": width, "height": height})
    page.goto(url)
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    output = Path("test-results")
    output.mkdir(exist_ok=True)
    page.screenshot(path=str(output / f"home-{width}.png"), full_page=True)
    prepare(page, url, name="<script>alert(1)</script>.pdf")
    page.locator("#question").fill("<img src=x onerror=alert(1)> Photosynthesis")
    page.locator("#send").click()
    expect(page.locator("#status")).to_contain_text("Answer ready")
    page.locator(".sources summary").click()
    assert page.locator("#conversation script, #conversation img").count() == 0
    expect(page.locator(".passage")).to_contain_text("<script>alert(1)</script>.pdf")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.screenshot(path=str(output / f"chat-{width}.png"), full_page=True)
    page.reload()
    expect(page.locator("#api-key")).to_have_count(0)
    expect(page.locator("#send")).to_be_disabled()
    assert not errors
