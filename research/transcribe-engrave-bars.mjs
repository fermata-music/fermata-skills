// node research/transcribe-engrave-bars.mjs <dir> [--scale 100]
//
// Engraves every <dir>/*.musicxml (a bar or a few, as
// transcribe-compare.py cuts them from a reading) on one system with the
// Verovio the web player uses (verovio 6.2.0's Emscripten build, as Fermata
// pins it) and writes <name>.png beside each, for a model to compare with the
// scan's crop (Fermata's docs/transcribing.md, "Engrave and compare"). The
// toolkit is fetched once from npm through jsDelivr into research/.cache/
// (VEROVIO_TOOLKIT names another copy); needs playwright.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const args = process.argv.slice(2);
const si = args.indexOf("--scale");
const scale = si >= 0 ? Number(args.splice(si, 2)[1]) : 100;
const dir = args[0];
if (!dir) {
  console.error("usage: node research/transcribe-engrave-bars.mjs <dir> [--scale 100]");
  process.exit(2);
}
const TOOLKIT_URL = "https://cdn.jsdelivr.net/npm/verovio@6.2.0/dist/verovio-toolkit-wasm.js";
const TOOLKIT_BYTES = 7044038;
const here = path.dirname(fileURLToPath(import.meta.url));
const toolkitPath = process.env.VEROVIO_TOOLKIT || path.join(here, ".cache", "verovio-6.2.0-toolkit-wasm.js");
if (!fs.existsSync(toolkitPath) || (!process.env.VEROVIO_TOOLKIT && fs.statSync(toolkitPath).size !== TOOLKIT_BYTES)) {
  const r = await fetch(TOOLKIT_URL);
  const bytes = Buffer.from(await r.arrayBuffer());
  if (!r.ok || bytes.length !== TOOLKIT_BYTES) {
    console.error(`could not fetch the toolkit (${r.status}, ${bytes.length} bytes): ${TOOLKIT_URL}`);
    process.exit(3);
  }
  fs.mkdirSync(path.dirname(toolkitPath), { recursive: true });
  fs.writeFileSync(toolkitPath, bytes);
}
const require = createRequire(import.meta.url);
const verovio = require(toolkitPath);
const tk = await new Promise((resolve) => {
  verovio.module.onRuntimeInitialized = () => resolve(new verovio.toolkit());
});
tk.setOptions({
  breaks: "none",
  adjustPageWidth: true,
  adjustPageHeight: true,
  pageMarginTop: 40,
  pageMarginBottom: 40,
  pageMarginLeft: 40,
  pageMarginRight: 40,
  scale,
  footer: "none",
  header: "none",
  mnumInterval: 1,
  spacingNonLinear: 0.5,
  spacingLinear: 0.4,
});
let playwright;
try {
  playwright = require("playwright");
} catch {
  playwright = createRequire(path.join(process.cwd(), "x.js"))("playwright");
}
const browser = await playwright.chromium.launch();
const page = await browser.newPage({ viewport: { width: 1600, height: 1200 }, deviceScaleFactor: 1 });
let done = 0;
for (const f of fs.readdirSync(dir).filter((f) => f.endsWith(".musicxml")).sort()) {
  if (!tk.loadData(fs.readFileSync(path.join(dir, f), "utf8"))) {
    console.error(`${f}: Verovio could not load it`);
    continue;
  }
  const svg = tk.renderToSVG(1);
  await page.setContent(`<html><body style="margin:0;background:#fff">${svg}</body></html>`);
  await page.locator("svg").first().screenshot({ path: path.join(dir, f.replace(/\.musicxml$/, ".png")) });
  done++;
}
await browser.close();
console.log(`${done} engraved in ${dir}`);
