# Deploy PDF Room

The app is prepared for Vercel's FastAPI runtime. No frontend build is needed.
The basic demo is deployed at
[pdf-room-study-c71d5a.vercel.app](https://pdf-room-study-c71d5a.vercel.app)
in the `dhami1/pdf-room-study-c71d5a` Vercel project. This folder is linked to
that project. Source repository: [PriyansuDhami/pdf-room](https://github.com/PriyansuDhami/pdf-room).

Production and preview environments have `PDF_CHAT_ENGINE=basic`. The demo
clearly labels its limited conversation mode. To enable full generation,
configure the secured inference settings below and change this variable to
`local`, then redeploy.

## Full chat on Vercel

### Vercel-native option (prepared full release)

The code supports `PDF_CHAT_ENGINE=gateway`, which uses Vercel AI Gateway with
the application's runtime identity. No hosted Ollama server or copied local
credential file is needed. Defaults are:

| Setting | Value |
| --- | --- |
| `PDF_CHAT_ENGINE` | `gateway` |
| `GATEWAY_CHAT_MODEL` | `google/gemini-2.5-flash-lite` |
| `GATEWAY_EMBED_MODEL` | `openai/text-embedding-3-small` |

Gateway calls consume available credits. The owner approved a $1/month project
usage cap, and that cap is active. No credit purchase or automatic top-up was
enabled. Real preview requests receive HTTP 403 classified as account
verification: Vercel requires a payment method on file. The account owner must
complete that check in Vercel before hosted generation can run.

The runtime reads `x-vercel-oidc-token` from the platform request into a
request-scoped ContextVar, and uses `ai-gateway-auth-method: oidc`. It never
copies a private environment file or returns tokens to the browser.

Production retains `PDF_CHAT_ENGINE=basic` and clearly states the current chat
limitation. The updated UI removes the demo label and decorative slogans while
preserving that factual notice. Do not hide the limitation before the connection
works.

After account verification, deploy a preview with these
settings, and test real embeddings, cited conversational answers, complete notes
and quizzes. A hosted chat response reports `engine: "gateway"`; study output
reports `gateway` or `mixed` if missing topics required source-text supplements.
Once those checks pass, update the saved production/preview engine setting,
publish the production release, and verify the public URL again. The existing
demo notice automatically disappears when the full engine is active.

References: [Runtime identity authentication](https://vercel.com/docs/ai-gateway/authentication-and-byok),
[Gateway pricing](https://vercel.com/docs/ai-gateway/pricing).

### Hosted Ollama alternative

Vercel cannot reach Ollama running on your laptop. Use a hosted Ollama service
with an HTTPS endpoint, bearer authentication, and these installed models:

- `llama3.2:3b`
- `nomic-embed-text:latest`

The endpoint must support `/api/tags`, `/api/embed`, and `/api/chat`, including
structured JSON responses. It receives PDF excerpts and conversation context.
Use a service you trust with the uploaded material. Keep its token server-side.

1. Push this project to your GitHub repository when you are ready.
2. Import that repository into Vercel. The included `vercel.json` selects FastAPI.
3. Add project environment variables before deploying:

   | Variable | Value |
   | --- | --- |
   | `OLLAMA_BASE_URL` | Your HTTPS service URL, without `/api` at the end |
   | `OLLAMA_API_KEY` | The service's bearer token (mark sensitive) |
   | `STUDYROOM_MODEL` | `llama3.2:3b` |
   | `STUDYROOM_EMBED_MODEL` | `nomic-embed-text:latest` |
   | `PDF_CHAT_ENGINE` | `local` |

4. Deploy. Visit `/api/health` and check for `{"status":"ok"}`.
5. Upload a small text-based PDF. Ask a question and a follow-up, open Notes,
   then Quiz and reveal an answer. Check the cited text against the PDF.
   `/api/index` should return `embedding_model`, and a generative `/api/chat`
   response should report `engine: "local"` (this label also covers hosted Ollama).

The app rejects missing/insecure Vercel inference settings at startup. If the
configured service is unreachable later, it uses limited extractive answers;
a healthy web endpoint alone does not prove the model connection works.

For a limited demo without an inference host, set `PDF_CHAT_ENGINE=basic`.
That mode needs no inference URL or key, but does not provide open-ended chat.

The function duration is configured to 180 seconds. Check the duration and
resource allowances of your Vercel plan. The app limits PDFs to 2 MB combined,
and API requests to 3 MB. Large books should be split into chapters.

## Container alternative

The included Dockerfile packages Python 3.12 and the application as a non-root
user. It does not package Ollama or download models. Supply a reachable inference
service separately.

```powershell
docker build -t pdf-room .
Copy-Item .env.example .env
# Edit .env: set OLLAMA_BASE_URL to your reachable HTTPS host and its token.
docker run --rm -p 8000:8000 --env-file .env pdf-room
```

Open `http://localhost:8000`. `127.0.0.1` inside a container refers to that
container, so the local default cannot reach the host computer's Ollama service.

## What is verified

Local backend and browser tests cover uploads, natural-language follow-ups,
notes, quiz, source links, exports, validation, and mobile layouts. Configuration
tests cover HTTPS and authentication forwarding. The Docker image builds
successfully, and a temporary container passed real HTTP checks for health,
frontend assets, PDF upload, chat, notes and quiz using the basic engine.
Real model workflows were verified separately on the local application.
The public Vercel production deployment passed a real browser workflow with a
five-page synthetic PDF: upload, document chat, notes covering all five pages,
a ten-question bank covering all five pages, source dialogs, notes export and
mobile layout. No browser errors were observed. The ignored verification report
is `test-results/production-smoke-report.json`. A hosted inference connection
has not been configured or verified.

## Update the deployed demo

After code changes, deploy from this linked folder:

```powershell
npx.cmd --yes vercel@latest deploy --prod --yes
```

The project's saved environment setting keeps the basic demo working. The
production alias remains the same. No GitHub repository is required for CLI
deployments; Git integration can be added later.

References: [Vercel FastAPI](https://vercel.com/docs/frameworks/backend/fastapi),
[Ollama chat API](https://docs.ollama.com/api/chat).
