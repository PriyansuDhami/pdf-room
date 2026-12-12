"""Opt-in live download/inference check with a synthetic science document."""
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["PDF_CHAT_ENGINE"] = "browser"
import uvicorn
from playwright.sync_api import sync_playwright
from playwright.sync_api import expect
import app
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_app import pdf_bytes

listener = socket.socket()
listener.bind(("127.0.0.1", 8023))
server = uvicorn.Server(uvicorn.Config(app.app, log_level="error"))
thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
thread.start()
while not server.started:
    time.sleep(.05)
url = sys.argv[1] if len(sys.argv) > 1 else f"http://127.0.0.1:{listener.getsockname()[1]}"
try:
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            str(Path("test-results/free-model-profile").resolve()), channel="msedge", headless=True,
            args=[],
        )
        page = context.new_page()
        page.on("console", lambda message: print("BROWSER", message.type, message.text[:700], flush=True) if message.type in {"error", "warning"} else None)
        page.on("pageerror", lambda error: print("PAGE ERROR", error, flush=True))
        page.goto(url)
        print("GPU", page.evaluate("async()=>({gpu:!!navigator.gpu,adapter:navigator.gpu?!!(await navigator.gpu.requestAdapter()):false})"), flush=True)
        page.locator("#enable-browser-chat").click()
        expect(page.locator("#browser-chat-title")).to_have_text("Free chat is ready", timeout=310000)
        print("MODEL READY through actual UI", flush=True)
        result = page.evaluate("""async()=>{
          try {
            const result = await freeChat.answer({engine:'basic', answer:'fallback', sources:[{source:'science.pdf',page:1,text:'Photosynthesis converts light energy into chemical energy. Chlorophyll absorbs sunlight in plant leaves.'}],generation_tasks:[{question:'What absorbs sunlight in leaves?',label:'',answer:'fallback',source_ids:[1],generate:true,subject_names:[]}]});
            return result;
          }catch(error){return {error:String(error),stack:error.stack};}
        }""")
        print("RESULT", json.dumps(result), flush=True)
        assert result.get("engine") == "browser", result
        assert "chlorophyll" in result["answer"].lower(), result
        page.evaluate("()=>{window.liveResults=[]; const original=freeChat.answer.bind(freeChat); freeChat.answer=async(...args)=>{const result=await original(...args);window.liveResults.push(result);return result;};}")
        page.locator("#pdfs").set_input_files({"name": "science.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes("Photosynthesis converts light energy into chemical energy. Chlorophyll absorbs sunlight in plant leaves. Roots absorb water from the soil.")})
        page.locator("#prepare").click()
        expect(page.locator("#status")).to_contain_text("Ready to learn")
        for question, expected in [("What absorbs sunlight in leaves?", "chlorophyll"), ("Explain photosynthesis in simple words", "energy"), ("Who invented the bicycle?", "not")]:
            page.locator("#question").fill(question)
            page.locator("#send").click()
            expect(page.locator("#status")).to_contain_text("Answer ready", timeout=95000)
            answer = page.locator(".message.assistant").last.inner_text()
            print("CHAT", question, answer, flush=True)
            assert expected in answer.lower(), answer
        live = page.evaluate("window.liveResults")
        assert any(answer["engine"] == "browser" for answer in live), live
        page.get_by_role("button", name="Notes", exact=True).click()
        expect(page.locator("#status")).to_contain_text("Notes ready")
        page.get_by_role("button", name="Quiz", exact=True).click()
        expect(page.locator("#status")).to_contain_text("Quiz ready")
        page.screenshot(path="test-results/free-model-workspace.png", full_page=True)
        result["live_chat"] = live
        Path("test-results/free-model-result.json").write_text(json.dumps(result, indent=2))
        context.close()
finally:
    server.should_exit = True
    thread.join(timeout=5)
    listener.close()
