#!/usr/bin/env python3
"""The piece's page in the browser: the bridge between Fermata, where the
person reviews the transcription, and Claude (score.py starts this; nobody
runs it by hand).

  review_server.py DIR [--wait SECONDS]

One page on 127.0.0.1, under a random path, for one piece's folder. Its one
button opens Fermata in a new tab and posts it the score, the questions and
the scan (the app's handoff.js); from then on the page relays. What Fermata
says is posted here:

  answer    the person chose an option. Where the option carries its bar
            already rewritten (transcribe-questions.py's `patch`), the bar is
            swapped in score.fmn and the score compiled, at once; otherwise
            the answer waits for Claude in work/pending.json.
  flag      the person marked a bar as wrong, with a note: for Claude.
  finished  the review is over.

and what changes here goes back: a new score whenever score.musicxml changes
(an applied answer, or Claude's fix followed by `score.py finish`), and which
bars Claude still owes. The person can also answer the questions on this page
itself, for a Fermata that does not take a review (the same answers, the same
rules), and take the MusicXML from it: download, show in folder, copy path.

It serves only this folder's score, scan pages and question pictures, only
under its own path and this machine's name, and writes only answers.json,
score.fmn / score.musicxml (through the compiler) and work/pending.json.
It ends when the review is finished, or after --wait seconds without a request.
"""
import argparse
import html
import http.server
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time

FERMATA = "https://app.fermatissimo.com/"
SCAN_SIDE = 2600  # the scan's pages are sent no larger than this on their longer side
LOCK = threading.Lock()


def state_file(d):
    return os.path.join(d, "work", "review.json")


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def read_state(d):
    return read_json(state_file(d), {})


def write_state(d, **changes):
    s = read_state(d)
    s.update(changes)
    write_json(state_file(d), s)
    return s


def piece_title(d):
    for name in ("score.fmn", "header.fmn"):
        p = os.path.join(d, name)
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                if line.startswith("title:"):
                    return line.split(":", 1)[1].strip() or "The transcription"
    return "The transcription"


def file_name(title):
    """The name the piece gets in Fermata's library: the title in the plain letters the app's
    handoff.js accepts (it refuses anything else)."""
    plain = re.sub(r"\.{2,}", ".", re.sub(r" +", " ", re.sub(r"[^A-Za-z0-9 ._()'-]+", " ", title)))
    plain = re.sub(r"^[^A-Za-z0-9]+", "", plain)[:80].rstrip(" .-")
    return (plain or "score") + ".musicxml"


def split_bars(text):
    """The .fmn text as chunks, each starting at a `bar N` line (the first chunk is the header)."""
    return re.split(r"(?m)^(?=bar \d)", text)


def bar_of(chunk):
    m = re.match(r"bar (\d+)", chunk)
    return int(m.group(1)) if m else None


def bar_text(path, bar):
    if not os.path.exists(path):
        return None
    for chunk in split_bars(open(path, encoding="utf-8").read()):
        if bar_of(chunk) == bar:
            return chunk
    return None


def compile_score(d):
    """score.fmn to score.musicxml; the compiler's refusal, or None."""
    fmn = os.environ.get("FMN_COMPILER")
    if not fmn:
        return "no compiler"
    out = os.path.join(d, "score.musicxml")
    r = subprocess.run([fmn, os.path.join(d, "score.fmn"), "--out", out + ".new"], capture_output=True, text=True)
    if r.returncode != 0:
        return (r.stderr or r.stdout).strip()[-400:]
    os.replace(out + ".new", out)
    return None


APPLYING = threading.Lock()


def apply_answer(d, q, key):
    with APPLYING:
        return _apply_answer(d, q, key)


def _apply_answer(d, q, key):
    """An answer written into score.fmn where it can write itself: "applied", "as read" (nothing to
    do), or "claude" (it needs a reader: no rewrite for this option, or the bar is no longer one this
    question knows, or the rewrite does not compile here)."""
    if not q["bar"].isdigit():
        return "as read" if key == "reading" else "claude"
    bar = int(q["bar"])
    read = bar_text(os.path.join(d, "score.read.fmn"), bar)
    texts = {o["key"]: o["patch"]["fmn"] for o in q["options"] if o.get("patch")}
    if read is not None:
        texts["reading"] = read
    path = os.path.join(d, "score.fmn")
    whole = open(path, encoding="utf-8").read()
    chunks = split_bars(whole)
    at = next((i for i, c in enumerate(chunks) if bar_of(c) == bar), None)
    if at is None:
        return "claude"
    now = chunks[at]
    if key not in texts:
        # "as read" with no first reading of the bar to go back to: nothing to do unless an
        # earlier answer's rewrite stands in the bar, which a reader then has to take out
        rewritten = key == "reading" and now.strip() in {t.strip() for t in texts.values()}
        return "as read" if key == "reading" and not rewritten else "claude"
    if now.strip() == texts[key].strip():
        return "as read" if key == "reading" else "applied"
    if now.strip() not in {t.strip() for t in texts.values()}:
        return "claude"  # the bar was changed by something else: a person's eye is wanted
    chunks[at] = texts[key].strip() + now[len(now.rstrip()):]
    wrote = "".join(chunks)
    with open(path, "w", encoding="utf-8") as f:
        f.write(wrote)
    if compile_score(d):
        # put back, unless someone else has written the file while it compiled
        if open(path, encoding="utf-8").read() == wrote:
            with open(path, "w", encoding="utf-8") as f:
                f.write(whole)
        return "claude"
    return "applied"


def pending(d):
    return read_json(os.path.join(d, "work", "pending.json"), [])


class pending_lock:
    """pending.json is written here and by `score.py finish`: one at a time (a lock file made
    exclusively; one left by a program that died is taken after 10 s)."""

    def __init__(self, d):
        self.path = os.path.join(d, "work", "pending.lock")

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        for _ in range(200):
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > 10:
                        os.remove(self.path)
                except OSError:
                    pass
                time.sleep(0.05)
        return self

    def __exit__(self, *_):
        try:
            os.remove(self.path)
        except OSError:
            pass


def add_pending(d, item):
    with pending_lock(d):
        _add_pending(d, item)


def drop_pending(d, qid):
    with pending_lock(d):
        _drop_pending(d, qid)


def _add_pending(d, item):
    items = [p for p in pending(d) if not (item.get("id") and p.get("id") == item["id"] and not p.get("resolved"))]
    item.update(n=1 + max([p.get("n", 0) for p in items] or [0]), resolved=False,
                at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    write_json(os.path.join(d, "work", "pending.json"), items + [item])


def _drop_pending(d, qid):
    items = pending(d)
    kept = [p for p in items if not (p.get("id") == qid and not p.get("resolved"))]
    if len(kept) != len(items):
        write_json(os.path.join(d, "work", "pending.json"), kept)


def scan_of(d):
    """The scan as Fermata is given it: each page's size as sent, where each system and each bar is
    on it (in the sent page's pixels), and whether the bars of a system were found plainly."""
    from PIL import Image
    systems = read_json(os.path.join(d, "work", "systems.json"), [])
    pages, scale = {}, {}
    out_dir = os.path.join(d, "work", "scan")
    os.makedirs(out_dir, exist_ok=True)
    for s in systems:
        n = s["page"]
        if n in pages:
            continue
        jpg = os.path.join(out_dir, f"p-{n}.jpg")
        with Image.open(s["page_file"]) as im:
            k = min(1.0, SCAN_SIDE / max(im.size))
            size = (round(im.width * k), round(im.height * k))
            if not os.path.exists(jpg) or os.path.getmtime(jpg) < os.path.getmtime(s["page_file"]):
                im.convert("L").resize(size, Image.LANCZOS).save(jpg, "JPEG", quality=72, optimize=True)
        pages[n], scale[n] = {"n": n, "w": size[0], "h": size[1]}, k
    lines, bars = [], {}
    for s in systems:
        k = scale[s["page"]]
        space = (s["lines"][0][4] - s["lines"][0][0]) / 4
        y0, y1 = s["lines"][0][0] - 6 * space, s["lines"][-1][4] + 5 * space
        x0 = min(c["x"][0] for c in s["crops"]) - 7 * space
        x1 = max(c["x"][1] for c in s["crops"]) + 2 * space
        sure = s.get("source") != "homr-unsure"
        lines.append({"system": s["system"], "page": s["page"], "first": s["bars"][0], "last": s["bars"][1], "sure": sure,
                      "x0": round(max(0, x0) * k), "x1": round(x1 * k), "y0": round(max(0, y0) * k), "y1": round(y1 * k)})
        for c in s["crops"]:
            for b in range(c["bars"][0], c["bars"][1] + 1):
                bars[str(b)] = {"system": s["system"], "x0": round(c["x"][0] * k), "x1": round(c["x"][1] * k)}
    return {"pages": [pages[n] for n in sorted(pages)], "systems": lines, "bars": bars, "scale": scale}


def review_of(d):
    """What Fermata is told of the review: the questions without their rewrites (the app never edits
    music), each with where its mark sits on the sent page; the scan; the answers so far."""
    try:
        scan = scan_of(d)
    except Exception:  # no layout, or nothing to draw pictures with: the review goes on without the scan
        scan = {"pages": [], "systems": [], "bars": {}, "scale": {}}
    scale = scan.pop("scale")
    systems = {s["system"]: s for s in read_json(os.path.join(d, "work", "systems.json"), [])}
    qs = []
    for q in read_json(os.path.join(d, "questions", "questions.json"), []):
        page = systems.get(q.get("system"), {}).get("page")
        k = scale.get(page, 1.0)
        qs.append({"id": q["id"], "kind": q["kind"], "bar": q["bar"], "part": q.get("part"), "system": q.get("system"),
                   "ask": q["ask"], "why": q["why"], "image": q.get("image"),
                   "options": [{"key": o["key"], "label": o["label"], "applies_itself": bool(o.get("patch")) or o["key"] == "reading"}
                               for o in q["options"]],
                   "bands": [{"y": round(b["y"] * k), "half": round(b["half"] * k, 1), "colour": b["colour"]} for b in q.get("bands", [])]})
    return {"version": 2, "title": piece_title(d), "questions": qs, "scan": scan,
            "answers": read_json(os.path.join(d, "answers.json"), {}).get("answers", {})}


PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
body{font:17px/1.5 system-ui,sans-serif;max-width:1000px;margin:28px auto;padding:0 18px;color:#111;background:#fff}
h1{font-size:24px;margin:0 0 4px}section{border-top:1px solid #ccc;padding:18px 0}
img{max-width:100%;max-height:75vh;border:1px solid #ddd;display:block;margin:8px 0}
label{display:block;margin:4px 0;padding:8px 10px;border-radius:8px;cursor:pointer}label:hover{background:#f2f2f2}
input[type=text]{width:min(100%,520px);font:inherit;padding:6px}
button{font:inherit;font-weight:600;padding:12px 22px;border-radius:999px;border:1px solid #111;background:#111;color:#fff;cursor:pointer}
button.quiet{background:#fff;color:#111;font-weight:500;border-color:#bbb}button:disabled{opacity:.5;cursor:default}
.quiet-text{color:#555;font-size:15px}code{font-size:14px;word-break:break-all}
.centre{max-width:600px;margin:6vh auto}.file{border:1px solid #ccc;border-radius:12px;padding:12px 14px;margin:18px 0}
.acts{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}.dot{font-size:14px}.ok{color:#1b7a45}.busy{color:#b45309}
a.link{color:#111}
</style>
<div id="main"></div>
<script>
const APP = __APP__, ORIGIN = new URL(APP).origin, NAME = __NAME__, PATH = __PATH__, TITLE = __TITLEJS__;
const main = document.getElementById("main"), el = (h) => { const d = document.createElement("div"); d.innerHTML = h; return d; };
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const post = async (what, body) => (await fetch(what, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) })).json().catch(() => ({}));
let tab = null, sent = false, linked = false, settled = false, rev = null, mode = "bridge", last = {};

function fileBox() {
  return `<div class="file"><b>${esc(NAME)}</b><div class="quiet-text"><code>${esc(PATH)}</code></div>
    <div class="acts"><a class="link" href="score.musicxml" download="${esc(NAME)}"><button class="quiet" type="button">Download MusicXML</button></a>
    <button class="quiet" id="reveal">Show in folder</button><button class="quiet" id="copy">Copy path</button></div></div>`;
}
function wireFile() {
  const r = document.getElementById("reveal"), c = document.getElementById("copy");
  if (r) r.onclick = () => post("reveal");
  if (c) c.onclick = async () => { try { await navigator.clipboard.writeText(PATH); c.textContent = "Copied"; } catch (e) { c.textContent = PATH; } };
}

function showBridge() {
  main.replaceChildren(el(`<div class="centre"><h1>${esc(TITLE)}</h1>
    <p>Your transcription is ready to check. Fermata shows the score, plays it, and puts each question on the bar it is about, with your scan beside it.</p>
    <p><button id="go">Open in Fermata</button></p>
    <p id="say" class="quiet-text">The score opens in a new tab and is kept in that browser's library. The music stays on this machine and is not uploaded; when the review ends Fermata counts its bars and questions, numbers only.</p>
    <p id="status" class="dot"></p>
    ${fileBox()}
    <p class="quiet-text"><a class="link" href="#" id="here">Answer the questions on this page instead</a></p></div>`));
  wireFile();
  document.getElementById("here").onclick = (e) => { e.preventDefault(); mode = "here"; showQuestions(); };
  document.getElementById("go").onclick = () => {
    sent = false; linked = false; settled = false;
    tab = window.open(APP + "#open=handoff");
    if (!tab) { say("The browser blocked the new tab. Allow pop-ups for this page and press again."); return; }
    document.getElementById("go").disabled = true;
    say("Waiting for Fermata to load…");
    setTimeout(() => { if (!linked && !settled) { say("Fermata did not take the review. You can answer the questions on this page instead, or drop the file on Fermata yourself."); document.getElementById("go").disabled = false; } }, 30000);
  };
}
const say = (t) => { const s = document.getElementById("say"); if (s) s.textContent = t; };
const status = (t, cls) => { const s = document.getElementById("status"); if (s) { s.textContent = t; s.className = "dot " + (cls || ""); } };

// fit:begin
// What to send the Fermata that said `ready`: {send, review, why} (Fermata's docs/handoff.md, "The
// page fits what it sends"). The app's own limits come in `ready`; this page keeps none. Pure, so
// the tests run it against the published contract (tests/test_handoff.py).
function fitHandoff(ready, name, scoreSize, review, pageSizes) {
  const SPEAKS = 2, WRITES = 2;
  // a Fermata from before `ready` said its version speaks 2 and checks it itself
  if (ready.version !== undefined && ready.version !== SPEAKS) return { send: false, review: false, why: "version" };
  const l = ready.limits;
  if (l && (scoreSize > l.max_bytes || !new RegExp(l.name).test(name) || name.includes(".."))) return { send: false, review: false, why: "score" };
  if (ready.review !== WRITES) return { send: true, review: false, why: "review-version" };
  if (l && (review.questions.length > l.max_questions || pageSizes.length > l.max_pages
      || pageSizes.some((n) => n > l.max_page_bytes) || review.questions.some((q) => !new RegExp(l.question_id).test(q.id)))) {
    return { send: true, review: false, why: "review-limits" };
  }
  return { send: true, review: true, why: "" };
}
// fit:end

let fitWhy = "";
async function handOver(ready) {
  const review = await (await fetch("review.json")).json();
  const score = await (await fetch("score.musicxml")).arrayBuffer();
  const pages = [];
  for (const p of review.scan.pages) { p.bytes = await (await fetch("scan/" + p.n)).arrayBuffer(); pages.push(p.bytes); }
  const fit = fitHandoff(ready, NAME, score.byteLength, review, pages.map((b) => b.byteLength));
  fitWhy = fit.why;
  if (!fit.send) {
    settled = true;
    say(fit.why === "version"
      ? "This Fermata speaks another version of the handoff than this skill. Update the skill (or reload Fermata), or download the file below and drop it on Fermata."
      : "This score is too large, or its name is one Fermata does not take. Download the file below and drop it on Fermata.");
    document.getElementById("go").disabled = false;
    return;
  }
  const msg = { type: "fermata-handoff", version: 2, name: NAME, bytes: score };
  if (fit.review) msg.review = review;
  tab.postMessage(msg, ORIGIN, fit.review ? [score, ...pages] : [score]);
}

addEventListener("message", async (e) => {
  if (e.origin !== ORIGIN || !tab || e.source !== tab || !e.data) return;
  const m = e.data;
  if (m.type === "fermata-handoff-ready" && !sent) { sent = true; await handOver(m); }
  else if (m.type === "fermata-handoff-done") {
    linked = !!m.review;
    await post("linked", { review: linked });
    say(linked ? "Fermata has the score. Keep this tab open while you review: it connects Fermata to Claude."
               : fitWhy === "review-limits" ? "Fermata has the score, but the review is larger than Fermata takes. Answer the questions on this page."
               : "Fermata has the score, but this Fermata does not show the questions. Answer them on this page.");
    if (!linked) { mode = "here"; showQuestions(); }
  } else if (m.type === "fermata-handoff-refused") { settled = true; say("Fermata did not take the file" + (m.reason ? " (" + String(m.reason).slice(0, 120) + ")" : "") + ". Answer the questions on this page, or drop the file on Fermata yourself."); document.getElementById("go").disabled = false; }
  else if (m.type === "fermata-review" && linked) {
    if (m.kind === "answer") await post("answer", { id: m.id, answer: m.answer, note: m.note || "" });
    else if (m.kind === "flag") await post("flag", { bar: m.bar, part: m.part || "", note: m.note || "" });
    else if (m.kind === "finished") await post("finished", {});
    poll();
  }
});

async function showQuestions() {
  const review = await (await fetch("review.json")).json(), qs = review.questions;
  main.replaceChildren(el(`<h1>${esc(TITLE)}</h1><p>Two readers went through every bar. Here is where they disagreed: ${qs.length} question${qs.length === 1 ? "" : "s"},
    each about one thing in the print. The picture is your scan; a red or blue band marks the line or space asked about.
    Skip what you cannot tell. Each answer is worked into the score as you give it.</p>`));
  qs.forEach((q, i) => {
    const a = review.answers[q.id] || {};
    const opts = q.options.map((o) => `<label><input type="radio" name="${esc(q.id)}" value="${esc(o.key)}" ${a.answer === o.key ? "checked" : ""}> ${esc(o.label)}</label>`).join("");
    main.append(el(`<section><p><b>${i + 1}.</b> ${esc(q.ask)}</p>${q.image ? `<img src="q/${esc(q.image)}" alt="the bar from your scan">` : ""}${opts}
      <p><input type="text" data-note="${esc(q.id)}" placeholder="a note, if the answer needs one" value="${esc(a.note || "")}"></p>
      <p class="quiet-text">${esc(q.why)}</p></section>`));
  });
  main.append(el(`<section><p id="status" class="dot"></p>${fileBox()}<p><button id="done">Done</button></p></section>`));
  wireFile();
  let timer = {};
  const send = (q) => {
    const r = document.querySelector(`input[name="${CSS.escape(q.id)}"]:checked`), t = document.querySelector(`input[data-note="${CSS.escape(q.id)}"]`);
    if (!r && !t.value) return;
    clearTimeout(timer[q.id]);
    timer[q.id] = setTimeout(async () => { await post("answer", { id: q.id, answer: r ? r.value : "else", note: t.value }); poll(); }, 250);
  };
  for (const q of qs) for (const i of document.querySelectorAll(`input[name="${CSS.escape(q.id)}"], input[data-note="${CSS.escape(q.id)}"]`)) i.addEventListener("input", () => send(q));
  document.getElementById("done").onclick = async () => { await post("finished", {}); poll(); };
}

function showDone() {
  main.replaceChildren(el(`<div class="centre"><h1>${esc(TITLE)}</h1><p class="dot ok">✓ Reviewed</p><p>Your score is ready.</p>${fileBox()}
    <p class="quiet-text">You can close this tab. The piece stays in Fermata's library.</p></div>`));
  wireFile();
}

async function poll() {
  let s; try { s = await (await fetch("state")).json(); } catch (e) { status("This page has lost its server: the session has ended.", "busy"); return; }
  if (s.state === "done") { if (last.state !== "done") showDone(); last = s; return; }
  if (s.working.length) status("Claude is fixing bar" + (s.working.length > 1 ? "s " : " ") + s.working.join(", ") + "…", "busy");
  else if (linked) status("● Fermata is connected to Claude", "ok"); else status("");
  if (linked && tab && (s.rev !== rev || JSON.stringify(s.working) !== JSON.stringify(last.working || []))) {
    if (s.rev !== rev && rev !== null) {
      const bytes = await (await fetch("score.musicxml")).arrayBuffer();
      tab.postMessage({ type: "fermata-review-score", name: NAME, bytes, rev: s.rev }, ORIGIN, [bytes]);
    }
    tab.postMessage({ type: "fermata-review-status", connected: true, working: s.working, rev: s.rev }, ORIGIN);
  }
  rev = s.rev; last = s;
}
showBridge(); poll(); setInterval(poll, 1500);
</script>"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    ap.add_argument("--wait", type=int, default=3600, help="seconds without a request before the page goes away")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    app = os.environ.get("FERMATA_APP", FERMATA)
    token = secrets.token_urlsafe(18)
    title = piece_title(d)
    score = os.path.join(d, "score.musicxml")
    in_script = lambda v: json.dumps(v).replace("<", "\\u003c")
    fill = {"__TITLE__": html.escape(title), "__TITLEJS__": in_script(title), "__PATH__": in_script(score),
            "__APP__": in_script(app), "__NAME__": in_script(file_name(title))}
    # one pass: a title that spells a placeholder is not filled in again
    page = re.sub("|".join(sorted(fill, key=len, reverse=True)), lambda m: fill[m.group(0)], PAGE).encode()
    last = [time.time()]

    def questions():
        return read_json(os.path.join(d, "questions", "questions.json"), [])

    def rev():
        return int(os.path.getmtime(score) * 1000) if os.path.exists(score) else 0

    class Handler(http.server.BaseHTTPRequestHandler):
        def answer(self, code, kind="text/plain", body=b""):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def as_json(self, value):
            self.answer(200, "application/json", json.dumps(value, ensure_ascii=False).encode())

        def send_file(self, path, kind):
            with open(path, "rb") as f:
                self.answer(200, kind, f.read())

        def mine(self):
            """The rest of the path under this server's own, or None: not without the path, and not
            under another host name (a page elsewhere whose name was made to resolve here)."""
            last[0] = time.time()
            if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
                return None
            prefix = f"/{token}/"
            return self.path[len(prefix):] if self.path.startswith(prefix) else None

        def do_GET(self):
            what = self.mine()
            if what is None:
                return self.answer(404)
            if what == "":
                return self.answer(200, "text/html; charset=utf-8", page)
            if what == "state":
                s = read_state(d)
                return self.as_json({"state": s.get("state", "review"), "rev": rev(), "linked": bool(s.get("linked")),
                                     "working": sorted({str(p["bar"]) for p in pending(d) if not p.get("resolved")},
                                                       key=lambda b: int(b) if b.isdigit() else 0)})
            if what == "review.json":
                with LOCK:
                    return self.as_json(review_of(d))
            if what == "score.musicxml" and os.path.exists(score):
                return self.send_file(score, "application/vnd.recordare.musicxml+xml")
            m = re.fullmatch(r"scan/(\d+)", what)
            if m and os.path.exists(os.path.join(d, "work", "scan", f"p-{m.group(1)}.jpg")):
                return self.send_file(os.path.join(d, "work", "scan", f"p-{m.group(1)}.jpg"), "image/jpeg")
            # a question's picture: only one a question names
            if what.startswith("q/") and what[2:] in {q.get("image") for q in questions()}:
                return self.send_file(os.path.join(d, "questions", what[2:]), "image/png")
            self.answer(404)

        def do_POST(self):
            what = self.mine()
            if what is None:
                return self.answer(404)
            size = max(0, int(self.headers.get("Content-Length") or 0))
            if size > 1_000_000:
                return self.answer(413)
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except ValueError:
                return self.answer(400)
            if not isinstance(body, dict):
                return self.answer(400)
            if what == "reveal":
                folder = os.path.dirname(score)
                try:
                    if sys.platform == "darwin":
                        subprocess.Popen(["open", "-R", score])
                    elif os.name == "nt":
                        subprocess.Popen(["explorer", "/select,", score])
                    else:
                        subprocess.Popen(["xdg-open", folder], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError:
                    pass
                return self.as_json({})
            if read_state(d).get("state", "review") == "done":
                return self.answer(409)
            with LOCK:
                if what == "linked":
                    write_state(d, linked=bool(body.get("review")))
                    return self.as_json({})
                if what == "answer":
                    q = next((q for q in questions() if q["id"] == body.get("id")), None)
                    key = body.get("answer")
                    if not q or key not in {o["key"] for o in q["options"]} | {"else"}:
                        return self.answer(400)
                    note = body["note"][:500] if isinstance(body.get("note"), str) else ""
                    answers = read_json(os.path.join(d, "answers.json"), {}).get("answers", {})
                    answers[q["id"]] = {"answer": key, "note": note}
                    write_json(os.path.join(d, "answers.json"), {"answers": answers})
                    how = apply_answer(d, q, key)
                    if how == "claude":
                        o = next((o for o in q["options"] if o["key"] == key), {"label": "something else", "means": "as the person's note says"})
                        add_pending(d, {"kind": "answer", "id": q["id"], "bar": q["bar"], "part": q.get("part") or "",
                                        "ask": q["ask"], "chose": o["label"], "means": o.get("means", ""), "note": note,
                                        "picture": os.path.join(d, "questions", q["image"]) if q.get("image") else ""})
                    else:
                        drop_pending(d, q["id"])
                    return self.as_json({"result": how, "rev": rev()})
                if what == "flag":
                    bar = str(body.get("bar", ""))
                    if not re.fullmatch(r"\d{1,5}", bar):
                        return self.answer(400)
                    add_pending(d, {"kind": "flag", "bar": bar, "part": str(body.get("part", ""))[:8],
                                    "note": body["note"][:500] if isinstance(body.get("note"), str) else ""})
                    return self.as_json({})
                if what == "finished":
                    write_state(d, state="done")
                    return self.as_json({})
            self.answer(404)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    try:
        scan_of(d)  # the pages as they are sent, made once before anyone waits on them
    except Exception as e:  # no PIL here, or no layout: the review goes on without the scan
        print(f"the scan could not be prepared: {e}", file=sys.stderr)
    write_state(d, url=f"http://127.0.0.1:{server.server_address[1]}/{token}/", pid=os.getpid(), linked=False)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while True:
        time.sleep(1)
        state = read_state(d)
        if state.get("pid") != os.getpid():
            break  # another page has taken the piece over
        if state.get("state") == "done" and not any(not p.get("resolved") for p in pending(d)):
            # finished with nothing owed. With something owed the page stays, so that the score
            # Claude mends still reaches Fermata
            time.sleep(4)  # the page's last requests
            break
        if time.time() - last[0] > a.wait:
            break
    server.shutdown()
    if read_state(d).get("pid") == os.getpid():
        write_state(d, url=None, pid=None)


if __name__ == "__main__":
    sys.exit(main())
