# PDF Room

A simple PDF workspace: chat, complete-document notes, and practice quizzes.

Live: [PDF Room](https://pdf-room-study-c71d5a.vercel.app).
Source: [PriyansuDhami/pdf-room](https://github.com/PriyansuDhami/pdf-room) (private).

## Free chat

The deployed configuration is `PDF_CHAT_ENGINE=browser`. Click **Enable free
chat** to download Qwen2.5-1.5B-Instruct through WebLLM. The initial download is
about 900 MB and the browser caches model files for later use. It needs WebGPU,
a compatible current browser, and about 2 GB of graphics memory. Loading and
answer speed depend on the device. This small model has limited reasoning
ability; check source pages for accuracy.

No API key, payment card, or paid inference service is needed. Generation runs
in a browser worker, using retrieved PDF excerpts and recent conversation.
The application server handles PDF parsing, keyword retrieval and NLP intent
recognition. The browser mode disables all server-side inference, including
Vercel AI Gateway. Existing hosting plan limits still apply.

Without enabling the download, or on unsupported devices, direct PDF answers,
notes and quizzes remain available. These extractive answers have limited
conversation ability. Failed model output falls back to a grounded PDF answer.

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
$env:PDF_CHAT_ENGINE='browser'
.\.venv\Scripts\python -m uvicorn app:app --port 8017
```

Open http://localhost:8017. Compiled browser assets are committed. After changing
`browser/` sources, rebuild them with `npm ci` and `npm run build`.

An optional local Ollama engine remains available with `PDF_CHAT_ENGINE=local`,
`llama3.2:3b` and `nomic-embed-text`. It is not used by the browser deployment.
The legacy gateway adapter is inactive and is not needed for this release.

## Use the workspace

- **Chat:** natural questions, follow-ups, or up to eight questions in one
  message. Enter sends; Shift+Enter adds a line. Source links open the PDF text.
- **Notes:** all readable passages in the selected pages are processed, in
  batches of four. Points remain in document order, with page references.
- **Quiz:** document-based practice questions, optional written attempts,
  answer reveal, navigation and review progress. Answers are not auto-graded.

Each view supports export and retains its state when switching tabs. Notes and
quizzes are reused for the same page range. New chat clears the conversation;
Reset clears uploaded document/session state, but keeps the downloaded model.

## Limits and privacy

Up to three text-based PDFs, 2 MB combined, 200 pages per PDF, and 200 prepared
passages combined. Scanned pages require OCR first. Full passage coverage does
not guarantee every possible fact or question is included.

Files, extracted text and conversation stay in tab memory and are sent to this
application's server as needed. They are not saved to disk or browser storage.
Refreshing clears the PDF session. Only public model assets are downloaded from
Hugging Face and the MLC project. Browser-model inference sends no prompts or
PDF text to an external inference provider. Hosting services may keep operational
logs. Cached model weights are separate from document/session data.

Citation validation, bounded output and some unsupported-claim checks reduce
errors, but cannot prove that every generated statement is correct. Documents
are treated as untrusted text and rendered without HTML injection.

## Tests and deployment

```powershell
npm ci
npm test
npm run build
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q
node --check frontend/app.js
.\.venv\Scripts\python -m pip check
```

The deterministic suite includes actual headless Edge workflows, complete-PDF
notes/quiz coverage, sources, exports, session reset, mobile layout, free-chat
opt-in, unsupported-device recovery and disabled server inference. A separate
opt-in live test downloads the model and uses synthetic science text:
`python scripts/test-browser-model.py`. It uses the browser's normal GPU
configuration; production does not change browser security settings.

See [DEPLOYMENT.md](DEPLOYMENT.md) for publishing instructions and
[WebLLM documentation](https://webllm.mlc.ai/docs/) for the inference runtime.
