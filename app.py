"""Stateless FastAPI application; supported directly by Vercel."""
import base64
import binascii
import os
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, FiniteFloat

from rag import MODES, Chunk, answer, extract_pdf, retrieve, document_names
from nlp import normalize_question, words, intent, requested_mode, resolve_followup
import local_engine
import study

if local_engine.enabled():
    local_engine.validate_config()

ROOT = Path(__file__).parent
app = FastAPI(title="PDF Study Room", docs_url=None, redoc_url=None)
app.mount("/assets", StaticFiles(directory=ROOT / "frontend"), name="assets")
if not os.getenv("VERCEL"):
    # Vercel serves public/ directly from its CDN, outside function size limits.
    app.mount("/model", StaticFiles(directory=ROOT / "public" / "model"), name="model")
MAX_BODY = 3 * 1024 * 1024


@app.middleware("http")
async def request_guard(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        body = bytearray()
        async for part in request.stream():
            body.extend(part)
            if len(body) > MAX_BODY:
                return JSONResponse({"detail": "Request too large. Use PDFs totaling at most 2 MB."}, status_code=413)
        request._body = bytes(body)
    # Vercel injects runtime identity into the request header, rather than the
    # build-time environment. ContextVar keeps simultaneous requests isolated.
    identity = request.headers.get("x-vercel-oidc-token", "") if os.getenv("VERCEL") and local_engine.gateway_enabled() else ""
    context = local_engine.request_identity.set(identity)
    try:
        response = await call_next(request)
    finally:
        local_engine.request_identity.reset(context)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; "
        "worker-src 'self'; connect-src 'self' https://huggingface.co https://*.hf.co https://raw.githubusercontent.com; "
        "img-src 'self' data:; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    return response


@app.exception_handler(ValueError)
async def input_error(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=400)


class PDF(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    data: str = Field(min_length=1, max_length=2_800_000)


class IndexRequest(BaseModel):
    files: list[PDF] = Field(min_length=1, max_length=3)


class Source(BaseModel):
    source: str = Field(min_length=1, max_length=150)
    page: int = Field(ge=1, le=200)
    text: str = Field(min_length=1, max_length=1800)
    embedding: list[FiniteFloat] | None = Field(default=None, min_length=1, max_length=1024)


class Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=16000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    mode: str
    chunks: list[Source] = Field(min_length=1, max_length=200)
    page_from: int = Field(default=1, ge=1, le=200)
    page_to: int = Field(default=200, ge=1, le=200)
    history: list[Turn] = Field(default_factory=list, max_length=6)
    embedding_model: str | None = Field(default=None, max_length=100)


class StudyRequest(BaseModel):
    kind: str = Field(pattern="^(notes|quiz)$")
    chunks: list[Source] = Field(min_length=1, max_length=200)
    page_from: int = Field(default=1, ge=1, le=200)
    page_to: int = Field(default=200, ge=1, le=200)


@app.post("/api/study")
def study_material(payload: StudyRequest):
    if payload.page_from > payload.page_to:
        raise HTTPException(400, "Choose a valid page range.")
    chunks = [Chunk(**c.model_dump(exclude={"embedding"})) for c in payload.chunks]
    return study.build(payload.kind, chunks, (payload.page_from, payload.page_to))


@app.get("/")
def home():
    return FileResponse(ROOT / "frontend" / "index.html")


@app.get("/api/health")
def health():
    browser_chat = os.getenv("PDF_CHAT_ENGINE") == "browser"
    return {"status": "ok", "browser_chat": browser_chat,
            "limited_demo": bool(os.getenv("VERCEL")) and not local_engine.enabled() and not browser_chat}


@app.post("/api/index")
def index_pdf(payload: IndexRequest, background_tasks: BackgroundTasks):
    chunks, skipped, total_bytes = [], 0, 0
    for file in payload.files:
        try:
            data = base64.b64decode(file.data, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(400, "Invalid PDF upload encoding.") from exc
        total_bytes += len(data)
        if total_bytes > 2 * 1024 * 1024:
            raise HTTPException(413, "Choose PDFs totaling at most 2 MB for this demo.")
        extracted, empty = extract_pdf(file.name, data)
        chunks.extend(extracted)
        skipped += empty
    if len(chunks) > 200:
        raise HTTPException(400, "This document is too long to open at once. Try uploading one chapter at a time.")
    resume = any(document_names(c) for c in chunks)
    suggestions = (["Tell me about myself", "How can I introduce myself?", "Whose name is in the file?"]
                   if resume else ["Summarize this PDF", "Make notes and key points", "Quiz me on the key ideas"])
    vectors = local_engine.embeddings([c.text for c in chunks])
    if vectors:
        background_tasks.add_task(local_engine.warm_chat)
    records = [{**c.__dict__, **({"embedding": vectors[i]} if vectors else {})} for i, c in enumerate(chunks)]
    return {"chunks": records, "skipped_pages": skipped, "suggestions": suggestions,
            "embedding_model": local_engine.EMBED_MODEL if vectors else None}


@app.post("/api/chat")
def chat(payload: ChatRequest):
    if payload.mode not in MODES:
        raise HTTPException(400, "Choose a supported study mode.")
    if payload.page_from > payload.page_to:
        raise HTTPException(400, "Choose a valid page range.")
    chunks = [Chunk(**source.model_dump(exclude={"embedding"})) for source in payload.chunks]
    questions = [q.strip() for q in re.split(r"(?<=[?])\s+|\n+", payload.question) if q.strip()]
    if not questions:
        raise HTTPException(400, "Type a question or choose a suggested question.")
    if len(questions) > 8:
        raise HTTPException(400, "Please ask up to eight questions in one message.")
    sources, replies, corrections, generation_tasks = [], [], [], []
    used_local, generation_failed = False, False
    vocabulary = set(word for c in chunks for word in words(c.text))
    previous = ""
    for turn in payload.history:
        if turn.role == "user":
            previous = resolve_followup(turn.content, previous)
        elif turn.content.startswith("Here’s a draft you can adapt:") and intent(previous) != "introduction":
            previous = "How can I introduce myself? " + previous
        elif turn.content.startswith("Here’s a quick overview of the résumé") and intent(previous) != "profile":
            previous = "Tell me about myself. " + previous
    previous, _ = normalize_question(previous, vocabulary)
    for question in questions:
        normalized, fixed = normalize_question(question, vocabulary)
        corrections.extend(fixed)
        search = resolve_followup(normalized, previous)
        category = intent(search)
        pages = (payload.page_from, payload.page_to)
        matches = [] if category in {"help", "greeting"} else retrieve(search, chunks, pages=pages)
        context_only = False
        if os.getenv("PDF_CHAT_ENGINE") == "browser" and not matches and category == "search":
            context_only = True
            matches = retrieve("Summarize this document", chunks, pages=pages)
        if category == "search":
            semantic = local_engine.semantic_retrieve(search, chunks, [c.embedding for c in payload.chunks], payload.embedding_model, pages)
            if semantic:
                # Keep exact matches as well as semantic matches.
                merged = list(dict.fromkeys([c for c, _ in matches[:2]] + [c for c, _ in semantic]))[:6]
                matches = [(c, 1.0) for c in merged]
        selected_mode = requested_mode(normalized, payload.mode)
        reply = "The PDF does not state that in the selected pages. Try a topic covered in your document." if context_only else answer(search, selected_mode, matches)
        can_generate = category not in {"name", "location", "email", "phone", "help", "greeting"}
        personal_unavailable = category in {"profile", "introduction"} and ("more than one person" in reply or "need a readable résumé" in reply)
        if can_generate and matches and not personal_unavailable and local_engine.CHAT_MODEL in local_engine.models():
            generated = local_engine.generate(search, selected_mode, matches, [turn.model_dump() for turn in payload.history])
            if generated:
                reply, used_local = generated, True
            else:
                generation_failed = True
        mapping = {}
        for number, (chunk, _) in enumerate(matches, 1):
            source = chunk.__dict__
            if source not in sources:
                sources.append(source)
            mapping[number] = sources.index(source) + 1
        reply = re.sub(r"\[S(\d+)\]", lambda m: f"[S{mapping[int(m[1])]}]", reply)
        if os.getenv("PDF_CHAT_ENGINE") == "browser":
            generation_tasks.append({"question": search, "label": question + "\n\n" if len(questions) > 1 else "", "answer": reply,
                                     "source_ids": list(mapping.values()), "generate": bool(can_generate and matches and not personal_unavailable),
                                     "subject_names": list(dict.fromkeys(name for c, _ in matches for _, name in document_names(c))) if category in {"profile", "introduction"} else []})
        replies.append((question + "\n\n" if len(questions) > 1 else "") + reply)
        previous = search
    category = intent(previous)
    followups = (["Make it shorter", "Make it formal", "Tell me about myself"] if category == "introduction" else
                 ["How can I introduce myself?", "What are my skills?", "Where did I study?"] if category in {"profile", "name"} else [])
    return {"answer": "\n\n———\n\n".join(replies), "sources": sources,
            "corrections": [{"from": a, "to": b} for a, b in dict.fromkeys(corrections)], "followups": followups,
            "engine": local_engine.engine_name() if used_local else "basic",
            **({"generation_tasks": generation_tasks} if os.getenv("PDF_CHAT_ENGINE") == "browser" else {}),
            "notice": "Showing a brief document-based answer. Please try again for a fuller response." if generation_failed else ""}
