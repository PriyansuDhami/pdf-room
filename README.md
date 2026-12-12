# PDF Room

A simple PDF workspace with natural-language chat, important notes, and practice
quizzes. Python 3.12, FastAPI, pypdf, NLTK, and Ollama; no frontend build step.

Live demo: [pdf-room-study-c71d5a.vercel.app](https://pdf-room-study-c71d5a.vercel.app).
The deployed version uses basic document answers, notes and quizzes. Full
conversational generation requires connecting a hosted inference service.

Source repository: [PriyansuDhami/pdf-room](https://github.com/PriyansuDhami/pdf-room)
(private). The prepared full release supports Vercel AI Gateway with automatic
runtime identity, structured answers, and 512-dimensional document embeddings.
The owner approved a $1/month usage cap, which is active for this project.
Real preview requests currently receive HTTP 403 because Vercel requires payment
method/account verification before allowing gateway usage. Full generation
remains disabled on the public site until that account requirement is completed.

## Run locally

Install [Ollama](https://ollama.com/) and download the models once:

```powershell
ollama pull llama3.2:3b
ollama pull nomic-embed-text
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn app:app --port 8017
```

Keep Ollama running. Open [localhost:8017](http://localhost:8017), choose your
PDFs and select **Open PDF**. Local use needs no API key. The application does
not automatically download models or read `.env` files; configure environment
variables through your shell, container, or hosting dashboard when needed.

## Use the workspace

- **Chat:** ask naturally phrased questions and follow up with requests such as
  “explain about him” or “make it shorter.” You can ask up to eight questions
  in one message, separated by question marks or new lines. Enter sends;
  Shift+Enter adds a line.
- **Notes:** opening the tab prepares important points automatically, with
  clickable page references. Refresh notes rebuilds them.
- **Quiz:** opening the tab creates practice questions. Type an optional attempt,
  reveal the answer, and move between questions. Progress tracks reviewed
  answers, rather than automatically grading them.

Each view has its own export. Switching tabs keeps your conversation, notes,
quiz attempts and revealed answers. Notes and quizzes are reused for the same
page range. New chat clears the conversation; Reset clears everything.

## Retrieval and performance

PDF text is split into overlapping, page-aware passages and embedded with
`nomic-embed-text:latest`. Natural-language questions use semantic retrieval
combined with keyword matching. `llama3.2:3b` receives relevant excerpts and
recent conversation to compose a cited answer. Direct name/contact lookups
and unsupported hometown questions use conservative extraction.

Chat processes up to four retrieved passages and four recent turns of up to
800 characters each. Model output is bounded, and loaded models are kept warm
for 20 minutes. A background warm-up starts after PDF indexing. Chat, notes,
and warm-up share the same context setting to avoid unnecessary model reloads.
The browser caches notes and quizzes in tab memory for each page range.

Actual latency depends on hardware, document length, and whether the model is
already loaded. The first upload still needs text extraction and embeddings.
Notes and quizzes process every prepared passage in the selected page range,
in batches of four. The browser shows progress and builds notes as batches
finish; each batch uses a separate request so a long document does not require
one long-running hosted function. Questions grow with the document rather than
stopping at five. Excerpts omitted by generation are supplemented with grounded
source-text points or questions. These fallbacks may use fill-in-the-blank tasks.
Coverage of every passage does not guarantee every possible fact or question;
source links remain available for detailed checking. Scanned/image-only content
still requires OCR before upload.

## Grounding and limits

- Up to three text-based PDFs, 2 MB combined, 200 pages per PDF and 200 passages
  combined. Split larger books into chapters. Scanned pages need OCR first.
- Answers validate source IDs and reject some unsupported status claims. Models
  can still make mistakes: citations identify supplied excerpts, rather than
  proving every claim. Check the original text when accuracy matters.
- If inference is unavailable or a response fails validation, the app falls back
  to limited extractive answers. Set `PDF_CHAT_ENGINE=basic` to use only these.
  This mode cannot handle unrestricted conversation.
- Files, extracted text, embeddings, and chat live in browser tab memory and
  are sent to the application server as needed. The app does not save them to
  disk or browser storage. Refreshing clears the session.
- Inference receives relevant PDF text and conversation context. By default
  this stays on your local machine. A hosted endpoint receives this material
  instead. Hosting/inference services may retain operational logs.
- PDF content is treated as untrusted text and rendered without HTML injection.

## Configuration and deployment

For the Vercel-native full release, set `PDF_CHAT_ENGINE=gateway` after completing
the account verification described above. Defaults are `google/gemini-2.5-flash-lite` for grounded chat
and `openai/text-embedding-3-small` for embeddings. Vercel supplies the runtime
identity token on each request; a ContextVar carries it safely into worker
threads without sharing tokens across requests. The application does not
download credentials or expose them to the browser. JSON schemas, citation validation, full-document study batching,
and source-text fallback apply to this engine as well as Ollama.

The hosted release is implemented and covered by transport and browser tests.
Real preview tests confirmed the account-verification rejection; successful
hosted generation is still blocked by that external requirement. The current
production website shows its direct-excerpt limitation until activation.

See [.env.example](.env.example) for model and inference settings and
[DEPLOYMENT.md](DEPLOYMENT.md) for Vercel and container instructions.

Vercel configuration, an authenticated hosted-inference adapter, a Dockerfile,
and deployment exclusions are included. Full chat on Vercel requires a secured
HTTPS Ollama endpoint accessible from Vercel; it cannot use your laptop's local
service, or use the built-in gateway described above. The basic demo is published
to Vercel. The container image builds
successfully and passes a real HTTP smoke test in basic mode. The production
demo passed real browser checks for upload, chat, five-page notes and quiz
coverage, source links, notes export and mobile layout. A hosted inference
connection has not been configured or verified.

## Tests

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q
node --check frontend/app.js
.\.venv\Scripts\python -m pip check
```

Deterministic tests use the basic engine and headless Microsoft Edge. Coverage
includes uploads and limits, PDF parsing, natural-language intents and follow-ups,
source references, separate study views, caching, quiz navigation, exports,
session controls, desktop/mobile layouts, and hosted-inference authentication.

To exercise the installed models through real HTTP and browser requests:

```powershell
.\.venv\Scripts\python -m pytest -q tests/test_local_engine.py -m local_model -s
```

Generated screenshots and live-response reports go into ignored `test-results/`.
Tests use synthetic PDF fixtures and contact details.
