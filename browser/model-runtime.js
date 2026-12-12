import {CreateWebWorkerMLCEngine, prebuiltAppConfig} from "@mlc-ai/web-llm";

export async function loadModel(onProgress) {
  const adapter = navigator.gpu && await navigator.gpu.requestAdapter();
  if (!adapter) {
    throw new Error("Free chat needs a compatible browser and graphics device. Try current Chrome or Edge. Direct PDF answers still work.");
  }
  const modelId = adapter.features.has("shader-f16") ? "Qwen2.5-1.5B-Instruct-q4f16_1-MLC" : "Qwen2.5-1.5B-Instruct-q4f32_1-MLC";
  const model = prebuiltAppConfig.model_list.find(record => record.model_id === modelId);
  if (!model) throw new Error("The free chat download is unavailable. Please try again later.");
  const worker = new Worker("/model/browser-model-worker.js", {type: "module"});
  let timer;
  try {
    const engine = await Promise.race([CreateWebWorkerMLCEngine(worker, model.model_id, {
      appConfig: {...prebuiltAppConfig, model_list: [model]},
      initProgressCallback: progress => onProgress(Math.max(0, Math.min(100, Math.round(progress.progress * 100)))),
    }, {context_window_size: 4096}), new Promise((_, reject) => { timer = setTimeout(() => reject(new Error("The download took too long. Try again to resume from the cache.")), 300000); })]);
    return {engine, dispose: () => worker.terminate()};
  } catch (error) { worker.terminate(); throw error; }
  finally { clearTimeout(timer); }
}
