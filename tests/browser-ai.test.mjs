import test from "node:test";
import assert from "node:assert/strict";
import {FreePDFChat, validateAnswer} from "../frontend/browser-ai.js";

const sources = [{source: "science.pdf", page: 1, text: "Chlorophyll absorbs sunlight. Photosynthesis stores chemical energy."}];
const task = {question: "What absorbs sunlight?", label: "", answer: "Grounded fallback [S1]", source_ids: [1], generate: true};
const baseline = {engine: "basic", answer: task.answer, sources, generation_tasks: [task]};
function model(result, inspect = () => {}) {
  return {chat: {completions: {create: async input => {
    inspect(input);
    return {choices: [{message: {content: JSON.stringify(result)}}]};
  }}}};
}

test("valid answers receive real source citations", () => {
  assert.equal(validateAnswer({answer: "Chlorophyll absorbs sunlight.", supported: true, source_ids: [1]}, [1], sources), "Chlorophyll absorbs sunlight. [S1]");
});
test("unknown, missing and fabricated references are rejected", () => {
  for (const result of [
    {answer: "Text", supported: true, source_ids: []},
    {answer: "Text [S2]", supported: true, source_ids: [1]},
    {answer: "Text", supported: false, source_ids: [9]},
    {answer: "Text", supported: true, source_ids: ["1"]},
  ]) assert.throws(() => validateAnswer(result, [1], sources));
});
test("unsupported personal status and identity are rejected", () => {
  assert.throws(() => validateAnswer({answer: "He is currently studying.", supported: true, source_ids: [1]}, [1], sources));
  assert.throws(() => validateAnswer({answer: "I am a helpful assistant.", supported: true, source_ids: [1]}, [1], sources, ["Example Student"]));
});
test("additional facts and numbers outside the cited text use fallback", () => {
  assert.throws(() => validateAnswer({answer: "Photosynthesis makes glucose and oxygen from carbon dioxide and water.", supported: true, source_ids: [1]}, [1], sources));
  assert.throws(() => validateAnswer({answer: "Chlorophyll absorbs 99 percent of sunlight.", supported: true, source_ids: [1]}, [1], sources));
});
test("missing facts can be acknowledged without a citation", () => {
  assert.match(validateAnswer({answer: "The PDF does not state that.", supported: false, source_ids: []}, [1], sources), /The PDF does not state that/);
  assert.match(validateAnswer({answer: "A made up inventor invented it in 1895.", supported: false, source_ids: []}, [1], sources), /^The PDF does not state that/);
});
test("generation uses retrieved excerpts and bounded conversation", async () => {
  const chat = new FreePDFChat(model({answer: "Chlorophyll.", supported: true, source_ids: [1]}, request => {
    const input = request.messages[1].content;
    assert.ok(input.includes(sources[0].text));
    assert.equal((input.match(/user: /g) || []).length, 2);
    assert.ok(!input.includes("a".repeat(401)));
    assert.equal(request.response_format.type, "json_object");
  }));
  const response = await chat.answer({...baseline, generation_tasks: [{...task, question: "Explain that"}]}, Array.from({length: 6}, () => ({role: "user", content: "a".repeat(800)})));
  assert.equal(response.engine, "browser");
  assert.equal(response.answer, "Chlorophyll. [S1]");
});
test("invalid output and inference failures preserve the grounded answer", async () => {
  for (const engine of [model({answer: "Fabricated [S99]", supported: true, source_ids: [99]}), {chat: {completions: {create: async () => {throw new Error("Device lost");}}}}]) {
    const response = await new FreePDFChat(engine).answer(baseline);
    assert.equal(response.answer, task.answer);
    assert.equal(response.engine, "basic");
  }
});
test("multiple questions keep separate answers and global source IDs", async () => {
  let calls = 0;
  const engine = model({answer: "Chemical energy.", supported: true, source_ids: [2]}, () => calls++);
  const response = await new FreePDFChat(engine).answer({...baseline, sources: [...sources, {...sources[0], page: 2}], generation_tasks: [
    {...task, label: "First question\n\n", generate: false},
    {...task, label: "Second question\n\n", source_ids: [2]},
  ]});
  assert.equal(calls, 1);
  assert.match(response.answer, /First question\n\nGrounded fallback \[S1\]/);
  assert.match(response.answer, /Second question\n\nChemical energy\. \[S2\]/);
});
