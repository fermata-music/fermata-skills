// node tests/handoff-e2e.mjs <piece folder of the transcription skill>
//
// The app's half is Fermata's handoff.js as production serves it (found
// through https://app.fermatissimo.com/'s page), so the review page is tested
// against the app people use; HANDOFF_JS names another copy (a path, or an
// address), such as a Fermata checkout's apps/fermata-web/handoff.js before
// its change is deployed. The protocol is Fermata's; its published contract is https://app.fermatissimo.com/handoff/v2.json.
//
// The review of a transcription between the skill and the app, in headless
// Chromium (playwright on NODE_PATH): the skill's own commands and server
// (`plugins/scan-to-score/skills/scan-to-score/scripts/score.py review | finish`,
// `review_server.py`, on 127.0.0.1) against a stub of the app that carries
// the real handoff.js and a `wasmBindings.open_file` that comes up a second
// late, as the wasm does. The stub stands on http://localhost, another origin
// than the skill's page, as the real app is; the test plays the app's part
// through `window.fermataReview`, as src/review.rs will.
// The folder is one `score.py read` left, with questions of which one at
// least has an answer that applies itself (TRANSCRIBE_HOME set as for the skill).
//
// Checks: one press opens the app's tab; the score arrives whole under a plain
// name with the questions, the scan's pages and where every bar is on them;
// an answer that applies itself changes score.fmn and a new score reaches the
// app, and "as read" puts the first score back; a flagged bar reaches Claude
// (`review` returns naming it) and the app is told it is being worked on;
// `finish` clears that; "finished" ends the review with its counts; the page
// offers the download; nothing is reachable without the page's path or under
// another host name; a page not on this machine cannot hand a file over.
// What the script reads is state, never log text: the page's address from the
// file the server writes (work/review.json), the review's end from its exit
// code and its counts file. The review command's own output (the FLAG line
// naming the bar and the note, "marked as mended", "The review is finished")
// is its documented protocol, what Claude reads, and is asserted as that.
// Not run by CI (it needs Python, the skill's tools and a browser); run it
// after a change to review_server.py or score.py's review commands, and before
// a release when Fermata's handoff.js has changed.
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

// playwright from NODE_PATH, as the other browser tests take it (an import does not look there)
const { chromium } = createRequire(import.meta.url)("playwright");

const here = path.dirname(fileURLToPath(import.meta.url));

// The app's handoff.js: HANDOFF_JS, else production's, through its page (the
// script sits in the build's own folder, b/<mark>/).
async function appHandoff() {
  const at = process.env.HANDOFF_JS;
  if (at && !/^https?:/.test(at)) return fs.readFileSync(at, "utf8");
  let url = at;
  if (!url) {
    const page = await (await fetch("https://app.fermatissimo.com/")).text();
    const src = page.match(/src="([^"]*handoff\.js)"/);
    if (!src) throw new Error("production's page names no handoff.js");
    url = new URL(src[1], "https://app.fermatissimo.com/").href;
  }
  const r = await fetch(url);
  const text = await r.text();
  if (!r.ok || !text.includes("fermata-handoff")) throw new Error(`no handoff.js at ${url}`);
  return text;
}
const handoffJs = await appHandoff();
const dir = process.argv[2];
if (!dir || !fs.existsSync(path.join(dir, "questions", "questions.json"))) throw new Error("give a piece folder with questions/");
const questions = JSON.parse(fs.readFileSync(path.join(dir, "questions", "questions.json")));
const own = questions.find((q) => q.options.some((o) => o.key === "other" && o.patch));
if (!own) throw new Error("the piece has no answer that applies itself: give one that has");
for (const f of ["answers.json", "work/review.json", "work/pending.json", "review-stats.json"]) fs.rmSync(path.join(dir, f), { force: true });
fs.copyFileSync(path.join(dir, "score.read.fmn"), path.join(dir, "score.fmn"));

const stub = http.createServer((req, res) => {
  if (req.url.startsWith("/handoff.js")) return res.end(handoffJs);
  res.setHeader("Content-Type", "text/html");
  res.end(`<!doctype html><title>stub app</title><script>
    window.got = null;
    // the wasm comes up late, as it does: after the handoff has arrived, in a task of its own
    addEventListener("message", (e) => {
      if (e.data && e.data.type === "fermata-handoff" && !window.wasmBindings) setTimeout(() => { window.wasmBindings = { open_file: (name, bytes) => { window.got = { name, bytes: Array.from(bytes) }; } }; });
    });
    // the app's frame: what has come for the review since the last look (read, it drains)
    const kept = [];
    Object.defineProperty(window, "seen", { get() {
      if (window.fermataReview) for (const m of window.fermataReview.take()) kept.push(m.kind === "score" ? { kind: "score", bytes: Array.from(m.bytes), rev: m.rev } : m);
      return kept;
    } });
  </script><button id="press" type="button">Press</button><script src="/handoff.js"></script>`);
});
await new Promise((r) => stub.listen(0, "127.0.0.1", r));
const app = `http://localhost:${stub.address().port}/`;

const skill = path.join(here, "..", "plugins", "scan-to-score", "skills", "scan-to-score");
const score = path.join(skill, "scripts", "score.py");
function run(...args) {
  const p = spawn("python3", [score, ...args], { env: { ...process.env, FERMATA_APP: app } });
  const o = { out: "", p };
  p.stdout.on("data", (d) => (o.out += d));
  p.stderr.on("data", (d) => (o.out += d));
  o.ended = new Promise((r) => p.on("exit", r));
  return o;
}
// Waits for a state; the count of looks is only a hang guard.
const until = async (what, f, looks = 150) => {
  for (let i = 0; i < looks; i++, await new Promise((r) => setTimeout(r, 100))) { const v = await f(); if (v) return v; }
  throw new Error("timed out: " + what);
};
const pageState = () => { try { return JSON.parse(fs.readFileSync(path.join(dir, "work", "review.json"), "utf8")); } catch { return {}; } };
const fail = (m) => { console.error("FAIL: " + m); process.exitCode = 1; };
const get = (u, host) => new Promise((r) => http.get(u, host ? { headers: { Host: host } } : {}, (res) => { res.resume(); r(res.statusCode); }));
const fmn = () => fs.readFileSync(path.join(dir, "score.fmn"), "utf8");

// the review can only be opened on a compiled score
const first = run("finish", dir);
if ((await first.ended) !== 0) throw new Error("finish: " + first.out);
const want = fs.readFileSync(path.join(dir, "score.musicxml"));
const read0 = fmn();

const browser = await chromium.launch();
let server = null;
try {
  let review = run("review", dir, "--no-browser", "--wait", "90");
  // the page's address and its server, as the review wrote them down
  const url = await until("the page's address", () => pageState().url);
  server = (await until("the page's server", () => pageState().pid));
  const base = new URL(url);
  for (const [u, host] of [[`${base.origin}/score.musicxml`], [`${base.origin}/x/review.json`], [url + "score.musicxml", "evil.example"], [url + "q/../../score.fmn"], [url + "scan/../../score.fmn"]]) {
    if ((await get(u, host)) === 200) fail(`${u} (Host ${host}) answered 200`);
  }

  const ctx = await browser.newContext({ acceptDownloads: true });
  const page = await ctx.newPage();
  await page.goto(url);
  if (!(await page.locator('a[download]').count())) fail("the page offers no download");
  const [tab] = await Promise.all([ctx.waitForEvent("page"), page.click("#go")]);
  await tab.waitForFunction(() => window.got && window.fermataReview, null, { timeout: 20000 });
  const got = await tab.evaluate(() => window.got);
  if (!/^[A-Za-z0-9][A-Za-z0-9 ._()'-]*\.musicxml$/.test(got.name)) fail("name " + got.name);
  if (Buffer.compare(Buffer.from(got.bytes), want) !== 0) fail("the bytes differ");
  if ((await tab.evaluate(() => location.hash)) !== "") fail("the fragment stayed");
  const told = await tab.evaluate(() => {
    const r = window.fermataReview.review;
    return { questions: r.questions.length, ids: r.questions.map((q) => q.id), pages: r.scan.pages.map((p) => [p.w, p.h, p.bytes.length, p.bytes[0], p.bytes[1]]),
             systems: r.scan.systems.length, bars: Object.keys(r.scan.bars).length, patched: JSON.stringify(r).includes('"patch"'),
             bands: r.questions.filter((q) => q.bands.length).length };
  });
  if (told.questions !== questions.length || told.ids.join() !== questions.map((q) => q.id).join()) fail("the questions: " + JSON.stringify(told.ids));
  if (!told.pages.length || told.pages.some((p) => p[2] < 1000 || p[3] !== 0xff || p[4] !== 0xd8 || Math.max(p[0], p[1]) > 2600)) fail("the scan's pages: " + JSON.stringify(told.pages));
  if (!told.systems || told.bars < 2) fail("no map of the bars");
  if (told.patched) fail("the app was sent the rewrites: it never edits music");
  if (!told.bands) fail("no question says where its mark is on the page");
  await page.waitForFunction(() => document.getElementById("say").textContent.includes("Keep this tab open"), null, { timeout: 5000 });

  // an answer that applies itself: the bar changes, a new score comes, with no Claude
  // the scan's bar for a question, decoded and cut by the browser as src/review.rs asks for it
  await tab.evaluate((id) => window.fermataReview.crop("q:" + id), own.id);
  const crop = await until("the scan's crop", () => tab.evaluate((id) => {
    const c = window.fermataReview.cropped("q:" + id);
    if (!c) return null;
    let ink = 0;
    if (c.rgba) for (let i = 0; i < c.rgba.length; i += 4) if (c.rgba[i] < 100) ink++;
    return { failed: !!c.failed, w: c.w, h: c.h, bytes: c.rgba ? c.rgba.length : 0, ink };
  }, own.id));
  if (crop.failed || crop.w < 200 || crop.h < 60 || crop.bytes !== crop.w * crop.h * 4 || crop.ink < 500) fail("the scan's crop: " + JSON.stringify(crop));
  await tab.evaluate(() => window.fermataReview.crop("b:99999"));
  if (!(await tab.evaluate(() => (window.fermataReview.cropped("b:99999") || {}).failed))) fail("a crop of a bar the scan lacks did not fail");
  // the file saved on the release of a press the app armed, and at no other
  const [download] = await Promise.all([
    tab.waitForEvent("download"),
    tab.evaluate(() => { window.fermataReview.save.armed = { name: window.fermataReview.name, bytes: new Uint8Array([60, 63]) }; })
      .then(() => tab.getByRole("button", { name: "Press" }).click()),
  ]);
  if (!/\.musicxml$/.test(download.suggestedFilename())) fail("the download's name: " + download.suggestedFilename());
  await tab.evaluate((id) => window.fermataReview.answer(id, "other", ""), own.id);
  const changed = await until("the new score in the app", () => tab.evaluate(() => window.seen.filter((m) => m.kind === "score").pop()));
  if (Buffer.compare(Buffer.from(changed.bytes), want) === 0) fail("the score did not change");
  if (fmn() === read0) fail("score.fmn did not change");
  if (JSON.parse(fs.readFileSync(path.join(dir, "answers.json"))).answers[own.id]?.answer !== "other") fail("the answer was not kept");
  if (fs.existsSync(path.join(dir, "work", "pending.json")) && JSON.parse(fs.readFileSync(path.join(dir, "work", "pending.json"))).length) fail("Claude was asked for an answer that applies itself");
  // and "as read" puts the first score back
  await tab.evaluate((id) => window.fermataReview.answer(id, "reading", ""), own.id);
  await until("the first score back", async () => {
    const m = await tab.evaluate(() => window.seen.filter((m) => m.kind === "score").pop());
    return Buffer.compare(Buffer.from(m.bytes), want) === 0;
  });
  if (fmn() !== read0) fail("score.fmn is not as first read after 'as read'");
  // an answer to a question that was not asked changes nothing
  await tab.evaluate(() => window.fermataReview.answer("nope", "other", ""));

  // a flagged bar reaches Claude, and the app is told
  const bar = String(own.bar);
  await tab.evaluate((b) => window.fermataReview.flag(b, "P2", "the second chord should be tied over"), bar);
  if ((await review.ended) !== 0 || !review.out.includes(`FLAG bar ${bar}`) || !review.out.includes("tied over")) fail("review did not return the flag: " + review.out);
  await until("the app told Claude is working", () => tab.evaluate((b) => window.seen.some((m) => m.kind === "status" && m.working.includes(b)), bar));
  await page.waitForFunction((b) => document.getElementById("status").textContent.includes("fixing bar " + b), bar, { timeout: 5000 });
  // Claude mends it and finishes: the app is told nothing is owed
  const finish = run("finish", dir);
  if ((await finish.ended) !== 0 || !finish.out.includes("marked as mended")) fail("finish: " + finish.out);
  await until("the app told nothing is owed", () => tab.evaluate(() => { const s = window.seen.filter((m) => m.kind === "status").pop(); return s && s.working.length === 0; }));

  // the person finishes: the review ends with its counts
  review = run("review", dir, "--no-browser", "--wait", "60");
  await tab.evaluate(() => window.fermataReview.finished());
  if ((await review.ended) !== 0 || !review.out.includes("The review is finished")) fail("review did not end: " + review.out);
  const stats = JSON.parse(fs.readFileSync(path.join(dir, "review-stats.json")));
  if (stats.questions !== questions.length || stats.answered !== 1 || stats.flagged_bars !== 1 || stats.answers_not_as_read !== 0) fail("the counts: " + JSON.stringify(stats));
  await page.waitForFunction(() => document.body.textContent.includes("Reviewed"), null, { timeout: 5000 });
  await until("the page's server ends", () => { try { process.kill(server, 0); return false; } catch { return true; } }, 120);
  server = null;

  // a page that is not on this machine cannot hand a file over: about:blank's origin is not it
  const far = await ctx.newPage();
  await far.goto("about:blank");
  const [tab3] = await Promise.all([ctx.waitForEvent("page"), far.evaluate((a) => { window.t = window.open(a + "#open=handoff"); }, app)]);
  // the app's page has handled the message when a listener added after its own hears it
  const handled = tab3.evaluate(() => new Promise((r) => addEventListener("message", () => r(), { once: true })));
  await far.evaluate(() => window.t.postMessage({ type: "fermata-handoff", name: "x.musicxml", bytes: new ArrayBuffer(4) }, "*"));
  await handled;
  // a late wasm (a task after the message) would have bound by a round trip more
  await tab3.evaluate(() => new Promise((r) => setTimeout(r)));
  if (await tab3.evaluate(() => window.got)) fail("a page not on this machine handed a file over");
  if (!process.exitCode) console.log(`handoff: ok (${questions.length} questions, ${told.pages.length} scan pages, ${told.bars} bars mapped, ${got.name})`);
} finally {
  await browser.close();
  stub.close();
  if (server) { try { process.kill(server); } catch {} }
}
