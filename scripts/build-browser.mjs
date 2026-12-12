import {build} from "esbuild";
import {readFile, readdir, writeFile} from "node:fs/promises";
await build({
  entryPoints: {"browser-model-runtime": "browser/model-runtime.js", "browser-model-worker": "browser/model-worker.js"},
  outdir: "public/model", bundle: true, splitting: true, format: "esm", platform: "browser", target: "es2022",
  minify: true, legalComments: "linked",
});
const lock = JSON.parse(await readFile("package-lock.json", "utf8"));
const notices = ["PDF Room browser runtime third-party notices.\nModel: Qwen2.5-1.5B-Instruct, Apache-2.0, downloaded separately from mlc-ai on Hugging Face.\n"];
for (const [path, record] of Object.entries(lock.packages)) {
  if (!path || record.dev) continue;
  const files = await readdir(path);
  notices.push(`\n--- ${path.replace("node_modules/", "")} ${record.version} (${record.license || "see license below"}) ---\n`);
  for (const file of files.filter(name => /^(license|licence|notice|copyright)(\.|$)/i.test(name))) {
    notices.push(await readFile(`${path}/${file}`, "utf8"));
  }
}
await writeFile("public/model/third-party-notices.txt", notices.join("\n"));
