"use strict";
const $ = id => document.getElementById(id);
const welcome = $("conversation").firstElementChild.cloneNode(true);
fetch("/api/health", {signal: AbortSignal.timeout(5000)}).then(response => {
  if (!response.ok) throw new Error("Health check unavailable");
  return response.json();
}).then(config => { $("deployment-notice").hidden = !config.limited_demo; $("browser-chat-panel").hidden = !config.browser_chat; }).catch(() => {});
let index = null, messages = [], mode = "Ask a question", busy = false;
let freeChat = null;
const artifacts = {notes: null, quiz: null};
let quizPosition = 0, quizResponses = [], quizRevealed = new Set();
function status(message, error = false) {
  $("status").textContent = message;
  $("status").classList.toggle("error", error);
}
function lock(value) {
  busy = value;
  $("status").classList.toggle("working", value);
  $("prepare").disabled = value;
  $("send").disabled = value || !index;
  $("new-chat").disabled = value || !index;
  $("clear").disabled = value;
  $("pdfs").disabled = value;
  $("enable-browser-chat").disabled = value || Boolean(freeChat);
  $("question").disabled = value || !index;
  $("chat-form").setAttribute("aria-busy", String(value));
  document.querySelectorAll(".mode, .filters input, #suggestions button, .file-remove, .study-action").forEach(e => e.disabled = value || (!index && e.classList.contains("study-action")));
}
$("enable-browser-chat").addEventListener("click", async () => {
  if (busy || freeChat) return;
  lock(true);
  $("browser-chat-title").textContent = "Preparing free chat…";
  $("browser-chat-progress").textContent = "Starting download. Keep this tab open.";
  status("Preparing free chat on your device…");
  try {
    const [{loadModel}, {FreePDFChat}] = await Promise.all([import("/model/browser-model-runtime.js"), import("/assets/browser-ai.js")]);
    const {engine} = await loadModel(progress => { $("browser-chat-progress").textContent = `Loading model · ${progress}%`; });
    freeChat = new FreePDFChat(engine);
    $("browser-chat-title").textContent = "Free chat is ready";
    $("browser-chat-detail").textContent = "Your questions are answered on this device. No paid AI service is connected.";
    $("browser-chat-progress").textContent = "The downloaded model is cached by your browser. Your PDFs are not saved.";
    $("enable-browser-chat").hidden = true;
    status("Free chat is ready. Open a PDF or ask your next question.");
  } catch {
    $("browser-chat-title").textContent = "Direct PDF answers are available";
    $("browser-chat-progress").textContent = "Free chat could not start. Try current Chrome or Edge with graphics acceleration enabled, enough memory and a stable connection.";
    $("enable-browser-chat").textContent = "Try free chat again";
    status("You can still read answers, notes and quizzes from your PDF.");
  } finally { lock(false); }
});
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`); svg.append(use); svg.setAttribute("aria-hidden", "true");
  return svg;
}
function showFiles(ready = false) {
  const files = [...$("pdfs").files]; $("document-count").textContent = files.length;
  document.body.classList.toggle("files-selected", files.length > 0);
  $("file-list").replaceChildren();
  if (!files.length) {
    const empty = document.createElement("div"); empty.className = "no-files";
    empty.append(icon("doc"), document.createTextNode("Your documents will appear here.")); $("file-list").append(empty);
  }
  files.forEach((file, position) => {
    const card = document.createElement("div"); card.className = "file-card";
    const info = document.createElement("div"); info.className = "file-info";
    const name = document.createElement("div"); name.className = "file-name"; name.textContent = file.name; name.title = file.name;
    const meta = document.createElement("div"); meta.className = "file-meta"; meta.textContent = `PDF · ${(file.size / 1024).toFixed(0)} KB`;
    info.append(name, meta);
    const state = document.createElement("span"); state.className = "file-state"; state.textContent = ready ? "Ready" : "Added";
    const remove = document.createElement("button"); remove.type = "button"; remove.className = "file-remove"; remove.textContent = "×";
    remove.setAttribute("aria-label", `Remove ${file.name}`); remove.title = "Remove document";
    remove.addEventListener("click", () => {
      const transfer = new DataTransfer(); files.filter((_, i) => i !== position).forEach(f => transfer.items.add(f));
      $("pdfs").files = transfer.files; $("pdfs").dispatchEvent(new Event("change"));
    });
    card.append(icon("doc"), info, state, remove); $("file-list").append(card);
  });
}
function setMode(value) {
  mode = value;
  $("composer-hint").textContent = "Enter to send · Shift + Enter for a new line";
  if (index) $("question").placeholder = "Ask about your PDF…";
  document.querySelectorAll(".mode").forEach(item => {
    item.classList.toggle("selected", item.dataset.mode === value);
    item.setAttribute("aria-pressed", String(item.dataset.mode === value));
  });
  const kind = value === "Study notes" ? "notes" : value === "Quiz me" ? "quiz" : "chat";
  document.body.dataset.view = kind;
  $("conversation").hidden = kind !== "chat";
  document.querySelector(".composer-area").hidden = kind !== "chat";
  $("notes-view").hidden = kind !== "notes";
  $("quiz-view").hidden = kind !== "quiz";
  $("new-chat").hidden = kind !== "chat";
  if (index) {
    $("chat-heading").textContent = kind === "chat" ? "Chat" : kind === "notes" ? "Notes" : "Quiz";
    document.querySelector(".breadcrumb strong").textContent = kind === "chat" ? "Chat" : kind === "notes" ? "Notes" : "Quiz";
  }
  $("download").replaceChildren(icon("download"), document.createTextNode(`Save ${kind}`));
  $("download").setAttribute("aria-label", `Save ${kind}`);
  $("download").title = `Save ${kind}`;
  $("download").disabled = kind === "chat" ? !messages.length : !artifacts[kind];
}
function clearArtifacts() {
  artifacts.notes = null; artifacts.quiz = null;
  quizPosition = 0; quizResponses = []; quizRevealed = new Set();
  $("notes-output").replaceChildren(); $("quiz-output").replaceChildren();
  if ($("source-dialog").open) $("source-dialog").close();
  $("source-content").textContent = ""; $("source-title").textContent = "Page text";
}
function showWelcome(ready = false) {
  const empty = welcome.cloneNode(true);
  if (ready) {
    empty.querySelector("h3").textContent = "Your document is ready";
    empty.querySelector("p").textContent = "Ask a question below. You can follow up whenever you need more detail.";
    empty.querySelector(".prompts").remove();
  }
  $("conversation").replaceChildren(empty);
  document.body.classList.remove("chat-active");
}
function resetChat() {
  messages = []; setMode("Ask a question"); showWelcome(Boolean(index));
  if (index) showSuggestions(index.suggestions || []);
  $("download").disabled = true; $("question").value = "";
  $("page-from").value = 1; $("page-to").value = index ? Math.max(...index.chunks.map(c => c.page)) : 1;
}
function updateHeading() {
  const files = [...$("pdfs").files];
  $("chat-heading").textContent = "Chat";
  $("chat-subheading").textContent = index ? `${files.length} document${files.length === 1 ? "" : "s"} ready to explore` : "Upload a PDF to get started.";
  updatePageCaption();
}
function updatePageCaption() {
  const from = Number($("page-from").value), to = Number($("page-to").value);
  const max = index ? Math.max(...index.chunks.map(c => c.page)) : 1;
  $("page-caption").textContent = from === 1 && to === max ? "All pages" : `Pages ${from}–${to}`;
}
async function api(path, data) {
  let response;
  try {
    response = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data), signal: AbortSignal.timeout(180000)});
  } catch (error) {
    throw new Error(error.name === "TimeoutError" ? "This is taking longer than expected. Please try again." : "We couldn’t connect. Check your connection and try again.");
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Something went wrong. Please try again.");
  return result;
}
function fileBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader(); reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(new Error("We couldn’t read this file. Try choosing it again.")); reader.readAsDataURL(file);
  });
}
$("pdfs").addEventListener("change", () => {
  index = null; clearArtifacts(); resetChat(); showFiles(); updateHeading();
  document.body.classList.remove("documents-ready"); $("suggestions").replaceChildren();
  $("question").placeholder = "Upload a PDF to start a conversation…";
  lock(false);
  status($("pdfs").files.length ? "Your files are added. Select Open PDF when you’re ready." : "Choose your PDFs, then select Open PDF.");
});
for (const event of ["dragenter", "dragover"]) $("drop-zone").addEventListener(event, e => { e.preventDefault(); if (!busy) $("drop-zone").classList.add("drag-over"); });
for (const event of ["dragleave", "drop"]) $("drop-zone").addEventListener(event, e => { e.preventDefault(); $("drop-zone").classList.remove("drag-over"); });
$("drop-zone").addEventListener("drop", event => {
  if (busy || !event.dataTransfer.files.length) return;
  $("pdfs").files = event.dataTransfer.files; $("pdfs").dispatchEvent(new Event("change"));
});
$("upload-form").addEventListener("submit", async event => {
  event.preventDefault(); if (busy) return;
  try {
    const files = [...$("pdfs").files];
    if (!files.length || files.length > 3) throw new Error("Choose one to three PDFs.");
    if (files.some(f => !f.name.toLowerCase().endsWith(".pdf"))) throw new Error("Please choose PDF files only.");
    if (files.some(f => f.name.length > 150)) throw new Error("Please shorten the filename to 150 characters or fewer.");
    if (files.reduce((sum, f) => sum + f.size, 0) > 2 * 1024 * 1024) throw new Error("Choose PDFs totaling at most 2 MB. Try uploading one chapter at a time.");
    lock(true); status("Reading your documents…");
    const payload = await Promise.all(files.map(async f => ({name: f.name, data: await fileBase64(f)})));
    index = await api("/api/index", {files: payload});
    clearArtifacts(); resetChat(); showFiles(true); updateHeading(); showSuggestions(index.suggestions || []);
    document.body.classList.add("documents-ready");
    $("question").placeholder = "What would you like to know?";
    const maxPage = Math.max(...index.chunks.map(c => c.page));
    for (const id of ["page-from", "page-to"]) $(id).max = maxPage;
    status(`Ready to learn. Ask a question or choose a suggestion.${index.skipped_pages ? ` ${index.skipped_pages} page${index.skipped_pages === 1 ? " had" : "s had"} no readable text.` : ""}`);
  } catch (error) { status(error.message, true); }
  finally { lock(false); }
});
document.querySelectorAll(".mode").forEach(button => button.addEventListener("click", () => activateView(button.dataset.mode)));
function showSuggestions(suggestions) {
  $("suggestions").replaceChildren();
  for (const prompt of suggestions) {
    const button = document.createElement("button"); button.type = "button"; button.textContent = prompt;
    button.addEventListener("click", () => {
      if (/quiz/i.test(prompt)) { activateView("Quiz me"); return; }
      if (/notes|key points|summari[sz]e/i.test(prompt)) { activateView("Study notes"); return; }
      setMode("Ask a question"); $("question").value = prompt; $("chat-form").requestSubmit();
    });
    $("suggestions").append(button);
  }
}
$("conversation").addEventListener("click", event => {
  const button = event.target.closest("[data-prompt]"); if (!button) return;
  if (!index) { status("Choose a PDF first, then select Open PDF."); $("pdfs").focus(); return; }
  if (/notes|key points/i.test(button.dataset.prompt)) { activateView("Study notes"); return; }
  $("question").value = button.dataset.prompt; $("question").focus();
});
function renderMessage(role, content, sources = []) {
  $("conversation").querySelector(".empty-state")?.remove(); document.body.classList.add("chat-active");
  const article = document.createElement("article"); article.className = `message ${role}`;
  const label = document.createElement("div"); label.className = "message-label"; label.textContent = role === "user" ? "You" : "Answer";
  const body = document.createElement("div"); body.className = "message-body";
  const details = document.createElement("details"); details.className = "sources";
  if (role === "user") body.textContent = content;
  else content.split(/(\[S\d+\])/g).forEach(part => {
    const match = /^\[S(\d+)\]$/.exec(part), source = match && sources[Number(match[1]) - 1];
    if (!source) { body.append(document.createTextNode(part)); return; }
    const citation = document.createElement("button"); citation.type = "button"; citation.className = "citation-button"; citation.textContent = match[1];
    citation.setAttribute("aria-label", `View source ${match[1]}, page ${source.page}`); citation.title = `${source.source} · page ${source.page}`;
    citation.addEventListener("click", () => { details.open = true; details.querySelectorAll(".passage")[Number(match[1]) - 1]?.scrollIntoView({behavior: "smooth", block: "nearest"}); });
    body.append(citation);
  });
  article.append(label, body);
  if (sources.length) {
    const summary = document.createElement("summary"); summary.textContent = sources.length === 1 ? "See page" : `See ${sources.length} pages`; details.append(summary);
    sources.forEach((source, i) => {
      const passage = document.createElement("div"); passage.className = "passage";
      const heading = document.createElement("strong"); heading.textContent = `${i + 1} · ${source.source} · page ${source.page}`;
      passage.append(heading, document.createTextNode(source.text)); details.append(passage);
    });
    article.append(details);
  }
  if (role === "assistant") {
    const copy = document.createElement("button"); copy.type = "button"; copy.className = "copy-answer"; copy.setAttribute("aria-label", "Copy answer"); copy.append(icon("copy"), document.createTextNode("Copy"));
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(content.replace(/\[S(\d+)\]/g, "[$1]")); copy.textContent = "Copied"; copy.setAttribute("aria-label", "Copied"); }
      catch { copy.textContent = "Use Save chat to download this answer"; }
    });
    article.append(copy);
  }
  $("conversation").append(article); article.scrollIntoView({behavior: "smooth", block: "nearest"});
}
$("chat-form").addEventListener("submit", async event => {
  event.preventDefault(); if (busy) return;
  const question = $("question").value.trim(); if (!question) { status("Type a question or choose a suggestion."); return; }
  try {
    if (!index) throw new Error("Choose a PDF and select Open PDF first.");
    const from = Number($("page-from").value), to = Number($("page-to").value);
    if (!Number.isInteger(from) || !Number.isInteger(to) || from < 1 || to < from || to > Number($("page-to").max)) throw new Error("Choose a valid page range within your documents.");
    if (!index.chunks.some(c => c.page >= from && c.page <= to)) throw new Error("These pages have no readable text. Try a different range.");
    lock(true); status("Finding your answer…");
    const history = messages.slice(-6).map(({role, content}) => ({role, content: content.slice(0, 16000)}));
    let result = await api("/api/chat", {question, mode, chunks: index.chunks, embedding_model: index.embedding_model, page_from: from, page_to: to, history});
    if (freeChat) { status("Writing your answer…"); result = await freeChat.answer(result, history); }
    renderMessage("user", question); renderMessage("assistant", result.answer, result.sources);
    if (result.followups?.length) showSuggestions(result.followups);
    messages.push({role: "user", content: question}, {role: "assistant", content: result.answer, sources: result.sources});
    $("question").value = ""; $("download").disabled = false;
    const correction = (result.corrections || []).map(c => `“${c.from}” as “${c.to}”`).join(", ");
    status("Answer ready." + (result.notice ? ` ${result.notice}` : correction ? ` Understood ${correction}.` : " Ask a follow-up anytime."));
  } catch (error) { status(error.message, true); }
  finally { lock(false); }
});
$("question").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); $("chat-form").requestSubmit(); }
});
$("new-chat").addEventListener("click", () => { if (!index || busy) return; resetChat(); lock(false); status("A fresh conversation. Your documents are still ready."); $("question").focus(); });
$("clear").addEventListener("click", () => {
  index = null; clearArtifacts(); $("pdfs").value = ""; resetChat(); showFiles(); updateHeading();
  document.body.classList.remove("documents-ready"); $("suggestions").replaceChildren();
  $("question").placeholder = "Upload a PDF to start a conversation…";
  $("page-from").max = 1; $("page-to").max = 1; lock(false); status("Session cleared. Choose a PDF to start again.");
});
$("download").addEventListener("click", () => {
  if (mode !== "Ask a question") { exportArtifact(mode === "Study notes" ? "notes" : "quiz"); return; }
  const text = messages.map(m => `${m.role === "user" ? "YOU" : "PDF ROOM"}: ${m.content.replace(/\[S(\d+)\]/g, "[$1]")}\n${(m.sources || []).map((s, i) => `[${i + 1}] ${s.source}, page ${s.page}: ${s.text}`).join("\n")}`).join("\n\n");
  const url = URL.createObjectURL(new Blob([text], {type: "text/plain;charset=utf-8"}));
  const link = document.createElement("a"); link.href = url; link.download = "pdf-room-chat.txt"; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
function studyRange() {
  const from = Number($("page-from").value), to = Number($("page-to").value);
  if (!Number.isInteger(from) || !Number.isInteger(to) || from < 1 || to < from || to > Number($("page-to").max)) throw new Error("Choose a valid page range within your documents.");
  return {from, to, key: `${from}:${to}`};
}
async function activateView(value, force = false) {
  if (busy) return;
  setMode(value);
  if (value === "Ask a question") {
    if (index) { status("Your conversation is ready. Ask anything about your PDF."); $("question").focus(); }
    return;
  }
  const kind = value === "Study notes" ? "notes" : "quiz";
  if (!index) {
    renderStudyEmpty(kind, "Upload a PDF to begin", "Choose your document, select Open PDF, then open this tab.");
    status("Choose a PDF first, then select Open PDF."); return;
  }
  let range;
  try { range = studyRange(); }
  catch (error) { status(error.message, true); return; }
  if (!force && artifacts[kind]?.key === range.key) {
    status(kind === "notes" ? "Your notes are ready to revisit." : "Your quiz is ready. Pick up where you left off."); return;
  }
  artifacts[kind] = null; $("download").disabled = true;
  const output = $(`${kind}-output`);
  const loading = document.createElement("div"); loading.className = "artifact-loading";
  const bars = document.createElement("div"); bars.className = "loading-lines"; bars.append(document.createElement("span"), document.createElement("span"), document.createElement("span"));
  const title = document.createElement("h3"); title.textContent = kind === "notes" ? "Preparing notes…" : "Preparing quiz…";
  const description = document.createElement("p"); description.textContent = "Reviewing every readable page. Larger PDFs take longer.";
  loading.append(bars, title, description); output.replaceChildren(loading);
  lock(true); status(kind === "notes" ? "Preparing your notes…" : "Preparing your quiz…");
  try {
    const chunks = index.chunks.filter(c => c.page >= range.from && c.page <= range.to).map(({source, page, text}) => ({source, page, text}));
    if (!chunks.length) throw new Error("These pages have no readable text. Try a different range.");
    const totalPages = new Set(chunks.map(c => JSON.stringify([c.source, c.page]))).size;
    const result = {kind, title: kind === "notes" ? "Notes from your PDF" : "Your PDF question bank", overview: "Important points, in document order.", sources: [], sections: [], questions: [], scope: {selected_passages: 0, total_passages: chunks.length, pages: totalPages, reviewed_pages: 0}};
    for (let start = 0; start < chunks.length; start += 4) {
      let batch = await api("/api/study", {kind, chunks: chunks.slice(start, start + 4), page_from: range.from, page_to: range.to});
      const offset = result.sources.length;
      const remap = item => ({...item, source_ids: item.source_ids.map(id => id + offset)});
      result.sources.push(...batch.sources);
      if (kind === "notes") result.sections.push(...batch.sections.map(section => ({...section, points: section.points.map(remap)})));
      else result.questions.push(...batch.questions.map(remap));
      if (chunks.length <= 4) { result.title = batch.title; result.overview = batch.overview || ""; }
      result.scope.selected_passages += batch.scope.selected_passages;
      const pendingPages = new Set(chunks.slice(start + 4).map(c => JSON.stringify([c.source, c.page])));
      result.scope.reviewed_pages = totalPages - pendingPages.size;
      const progress = `Reviewed ${result.scope.reviewed_pages} of ${totalPages} readable pages…`;
      description.textContent = progress; status(progress);
      if (kind === "notes") renderNotes(result);
    }
    artifacts[kind] = {key: range.key, data: result};
    if (kind === "notes") renderNotes(result);
    else { quizPosition = 0; quizResponses = result.questions.map(() => ""); quizRevealed = new Set(); renderQuiz(); }
    $("download").disabled = false;
    status(kind === "notes" ? "Notes ready. Read the key points or open a source page." : "Quiz ready. Try each question before revealing the answer.");
  } catch (error) {
    renderStudyEmpty(kind, "Let’s try that again", error.message, true); status(error.message, true);
  } finally { lock(false); }
}
function renderStudyEmpty(kind, title, message, retry = false) {
  const wrapper = document.createElement("div"); wrapper.className = "artifact-empty";
  const heading = document.createElement("h3"); heading.textContent = title;
  const text = document.createElement("p"); text.textContent = message; wrapper.append(heading, text);
  if (retry) { const button = document.createElement("button"); button.className = "study-action"; button.textContent = "Try again"; button.addEventListener("click", () => activateView(kind === "notes" ? "Study notes" : "Quiz me", true)); wrapper.append(button); }
  $(`${kind}-output`).replaceChildren(wrapper);
}
function artifactRefs(ids, data) {
  const wrapper = document.createElement("span"); wrapper.className = "artifact-refs";
  for (const id of ids) {
    const source = data.sources[id - 1]; if (!source) continue;
    const button = document.createElement("button"); button.type = "button"; button.className = "page-reference";
    button.textContent = `p. ${source.page}`; button.title = source.source;
    button.setAttribute("aria-label", `Read ${source.source}, page ${source.page}`);
    button.addEventListener("click", () => {
      $("source-title").textContent = `${source.source} · page ${source.page}`;
      $("source-content").textContent = source.text; $("source-dialog").showModal();
    }); wrapper.append(button);
  }
  return wrapper;
}
function renderNotes(data) {
  const output = $("notes-output"); output.replaceChildren();
  const sheet = document.createElement("article"); sheet.className = "note-sheet";
  const label = document.createElement("div"); label.className = "sheet-meta";
  const count = data.sections.reduce((sum, section) => sum + section.points.length, 0);
  const reviewed = data.scope.reviewed_pages ?? data.scope.pages;
  label.textContent = `${count} point${count === 1 ? "" : "s"} · ${reviewed} of ${data.scope.pages} readable page${data.scope.pages === 1 ? "" : "s"} reviewed`;
  const title = document.createElement("h3"); title.textContent = data.title;
  const overview = document.createElement("p"); overview.className = "notes-overview"; overview.textContent = data.overview;
  sheet.append(label, title, overview);
  data.sections.forEach((section, number) => {
    const block = document.createElement("section"); block.className = "note-section";
    const heading = document.createElement("h4");
    const numeral = document.createElement("span"); numeral.textContent = String(number + 1).padStart(2, "0"); heading.append(numeral, document.createTextNode(section.heading));
    const list = document.createElement("ul");
    section.points.forEach(point => { const item = document.createElement("li"); item.append(document.createTextNode(point.text), artifactRefs(point.source_ids, data)); list.append(item); });
    block.append(heading, list); sheet.append(block);
  });
  const scope = document.createElement("p"); scope.className = "scope-note";
  scope.textContent = data.scope.total_passages > data.scope.selected_passages
    ? "Your notes are growing as the remaining pages are reviewed."
    : "Every readable page in your selected range was reviewed. Use the page links to check details in the original PDF.";
  sheet.append(scope);
  output.append(sheet);
}
function renderQuiz() {
  const data = artifacts.quiz.data, question = data.questions[quizPosition], count = data.questions.length;
  const output = $("quiz-output"); output.replaceChildren();
  const progressRow = document.createElement("div"); progressRow.className = "quiz-progress-row";
  const progressText = document.createElement("span"); progressText.textContent = `${quizRevealed.size} of ${count} reviewed · ${data.scope.pages} readable page${data.scope.pages === 1 ? "" : "s"}`;
  const progress = document.createElement("progress"); progress.max = count; progress.value = quizRevealed.size; progress.setAttribute("aria-label", "Quiz review progress"); progressRow.append(progressText, progress);
  const navigator = document.createElement("div"); navigator.className = "question-nav"; navigator.setAttribute("aria-label", "Quiz questions");
  data.questions.forEach((_, i) => {
    const button = document.createElement("button"); button.type = "button"; button.textContent = String(i + 1); button.classList.toggle("current", i === quizPosition); button.classList.toggle("reviewed", quizRevealed.has(i));
    button.setAttribute("aria-label", `Question ${i + 1}`); button.setAttribute("aria-current", i === quizPosition ? "step" : "false");
    button.addEventListener("click", () => { quizPosition = i; renderQuiz(); }); navigator.append(button);
  });
  const card = document.createElement("article"); card.className = "quiz-card";
  const eyebrow = document.createElement("div"); eyebrow.className = "question-number"; eyebrow.textContent = `Question ${quizPosition + 1} of ${count}`;
  const heading = document.createElement("h3"); heading.textContent = question.question;
  const label = document.createElement("label"); label.textContent = "Your answer"; label.htmlFor = "quiz-response";
  const input = document.createElement("textarea"); input.id = "quiz-response"; input.rows = 3; input.maxLength = 2000; input.placeholder = "Write your answer here (optional)."; input.value = quizResponses[quizPosition] || "";
  const position = quizPosition; input.addEventListener("input", () => { quizResponses[position] = input.value; });
  const reveal = document.createElement("button"); reveal.type = "button"; reveal.className = "reveal-answer"; reveal.setAttribute("aria-label", "Reveal answer"); reveal.textContent = quizRevealed.has(quizPosition) ? "Answer shown" : "Show answer"; reveal.disabled = quizRevealed.has(quizPosition);
  reveal.addEventListener("click", () => { quizRevealed.add(quizPosition); renderQuiz(); });
  card.append(eyebrow, heading, label, input, reveal);
  if (quizRevealed.has(quizPosition)) {
    const answer = document.createElement("section"); answer.className = "quiz-answer";
    const caption = document.createElement("strong"); caption.textContent = "Answer";
    const text = document.createElement("p"); text.textContent = question.answer;
    const explanation = document.createElement("p"); explanation.className = "answer-explanation"; explanation.textContent = question.explanation;
    answer.append(caption, text, explanation, artifactRefs(question.source_ids, data)); card.append(answer);
  }
  const controls = document.createElement("div"); controls.className = "quiz-controls";
  const previous = document.createElement("button"); previous.type = "button"; previous.textContent = "← Previous"; previous.disabled = quizPosition === 0; previous.addEventListener("click", () => { quizPosition--; renderQuiz(); });
  const next = document.createElement("button"); next.type = "button"; next.textContent = "Next question →"; next.disabled = quizPosition === count - 1; next.addEventListener("click", () => { quizPosition++; renderQuiz(); });
  controls.append(previous, next);
  output.append(progressRow, navigator, card, controls);
  if (quizRevealed.size === count) {
    const complete = document.createElement("p"); complete.className = "quiz-complete"; complete.textContent = "All done. Review your answers, or start a new quiz."; output.append(complete);
  }
}
function exportArtifact(kind) {
  const data = artifacts[kind]?.data; if (!data) return;
  const content = kind === "notes" ? data.sections.map(section => `${section.heading}\n${section.points.map(p => `• ${p.text} ${p.source_ids.map(id => `[${id}]`).join(" ")}`).join("\n")}`).join("\n\n") : data.questions.map((q, i) => `${i + 1}. ${q.question}\nAnswer: ${q.answer}\n${q.explanation}\n${q.source_ids.map(id => `[${id}]`).join(" ")}`).join("\n\n");
  const sources = data.sources.map((source, i) => `[${i + 1}] ${source.source}, page ${source.page}: ${source.text}`).join("\n\n");
  const url = URL.createObjectURL(new Blob([`${data.title}\n\n${data.overview || ""}\n\n${content}\n\nSOURCES\n${sources}`], {type: "text/plain;charset=utf-8"}));
  const link = document.createElement("a"); link.href = url; link.download = `pdf-room-${kind}.txt`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
$("refresh-notes").addEventListener("click", () => activateView("Study notes", true));
$("refresh-quiz").addEventListener("click", () => activateView("Quiz me", true));
$("close-source").addEventListener("click", () => $("source-dialog").close());
for (const id of ["page-from", "page-to"]) $(id).addEventListener("change", () => { updatePageCaption(); if (index && mode !== "Ask a question") activateView(mode); });
