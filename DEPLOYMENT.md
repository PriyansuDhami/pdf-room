# Deploy PDF Room

Live URL: https://pdf-room-study-c71d5a.vercel.app
Vercel project: `dhami1/pdf-room-study-c71d5a`
GitHub: https://github.com/PriyansuDhami/pdf-room (private)

## Free browser inference

Set `PDF_CHAT_ENGINE=browser` in production and preview environments. This mode
disables all server inference. No gateway credentials, credit card or paid API
is required. The existing gateway spending cap can remain as a dormant safeguard;
this release does not call that service.

Compiled browser assets are committed, so Vercel's FastAPI deployment can serve
them directly. After editing `browser/` sources, run:

```powershell
npm ci
npm run build
npm test
.\.venv\Scripts\python -m pytest -q
```

Publish from this already linked folder:

```powershell
npx.cmd --yes vercel@latest deploy --prod --yes --env PDF_CHAT_ENGINE=browser --build-env PDF_CHAT_ENGINE=browser
```

Persist `PDF_CHAT_ENGINE=browser` in the Vercel project dashboard for later
releases too. `/api/health` should return `browser_chat: true` and
`limited_demo: false`. The site offers **Enable free chat**, explaining the
roughly 900 MB download and graphics memory requirement before it starts.

Check a synthetic science PDF: upload, chat, follow-up, page-linked sources,
Notes, Quiz, exports and mobile layout. Direct PDF answers, full-passage notes
and quizzes work before the model loads and on unsupported devices. Model
failure must preserve those features and must never call a paid fallback.

The content security policy allows same-origin workers/Wasm and public model
asset downloads from Hugging Face and the MLC GitHub repository. A current
WebGPU-compatible browser and device are required for conversational generation.
The model cache may be evicted by the browser. First-load/download time and
inference speed depend on the connection and hardware.

Vercel hosting remains subject to its plan and usage limits. Free inference
does not guarantee unlimited free hosting. Upload limits remain 2 MB combined.

## Container

```powershell
docker build -t pdf-room .
docker run --rm -p 8000:8000 -e PDF_CHAT_ENGINE=browser pdf-room
```

Model generation runs on the visitor's device, so the container needs no GPU or
inference service. Use localhost for local testing or HTTPS for public deployment;
WebGPU requires a secure context.
