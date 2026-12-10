#!/usr/bin/env python3
"""Order a reading's bars by how much they are to be doubted, and lay them
out for a person to proof, worst first (Fermata's docs/transcribing.md, "Towards a
reading to trust").

  transcribe-doubt.py WORK READING.fmn OUT_DIR [--other READING2.fmn ...]
                      [--compare VERDICTS.json] [--omr BOOK.omr] [--json F]

No model is asked. A bar is doubted for each of: another reading of it
(--other: one made otherwise, with no draft or by another model) having
other notes in a part, whichever staff (2 points a reading and part) or
other words (1; a reading with no words at all, as homr's MusicXML from
transcribe-homr.py, is the free second reading and is asked about the notes
alone); transcribe-compare.py having faulted it (--compare, 3); a
written pitch with no notehead at its line or space (--omr,
transcribe-verify.py's check, 1 a staff). OUT_DIR/index.html shows every doubted bar, the most doubted
first: the scan's crop, the reading engraved (transcribe-engrave-bars.mjs),
why it is doubted, and the bar as written; then how many bars nothing
speaks against. On the bench's five hardest songs, a bar of a part on
which two unlike readings agree is wrong by the key in about 3%, half of
those the key's own choices; no check here makes a bar certain.
"""
import argparse
import collections
import html
import urllib.parse
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# the skill's own scripts, which these measure (research/ is not shipped with the plugin)
PIPELINE = os.path.join(os.path.dirname(HERE), "plugins", "scan-to-score", "skills", "scan-to-score", "scripts")


def at(file):
    """A script of the pipeline's, else one of research/'s."""
    return os.path.join(PIPELINE if os.path.exists(os.path.join(PIPELINE, file)) else HERE, file)


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, at(file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def doubts(work, reading, others=(), compare=None, omr=None):
    """{bar: (points, [reasons])} for every bar of the reading."""
    agree = module("transcribe_agree", "transcribe-agree.py")
    ev = agree.ev
    out = collections.defaultdict(lambda: [0, []])
    notes = agree.units(reading, True, "notes")
    words = agree.units(reading, True, "words")
    bars = sorted({k[0] for k in set(notes) | set(words)}, key=ev.bar_key)
    for b in bars:
        out[b]
    empty = (frozenset(), ())
    for i, other in enumerate(others, 2):
        for what, mine, points in (("notes", notes, 2), ("words", words, 1)):
            theirs = agree.units(other, True, what)
            if what == "words" and not any(v[1] for v in theirs.values()):
                continue  # a reading with no words at all (homr's) says nothing about them
            for k in sorted(set(mine) | set(theirs)):
                if mine.get(k, empty) != theirs.get(k, empty):
                    out[k[0]][0] += points
                    out[k[0]][1].append(f"reading {i} has other {what} in {k[1]}")
    if compare:
        for b, v in json.load(open(compare)).items():
            if v.get("unchecked"):
                out[b][0] += 1
                out[b][1].append("the comparison could not judge it")
            elif not v.get("same"):
                out[b][0] += 3
                out[b][1] += ["compared with the print: " + d for d in v.get("differences") or ["differs"]]
    if omr:
        verify = module("transcribe_verify", "transcribe-verify.py")
        flags, _, _ = verify.check(work, reading, omr)
        for f in flags:
            out[f["bar"]][0] += 1
            out[f["bar"]][1].append(f"no notehead at {' '.join(f['missing'])} on staff {f['staff'] + 1} "
                                    f"(heads at {' '.join(f['heads']) or 'none'})")
    return {b: (v[0], v[1]) for b, v in out.items()}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work")
    ap.add_argument("reading")
    ap.add_argument("out")
    ap.add_argument("--other", action="append", default=[])
    ap.add_argument("--compare")
    ap.add_argument("--omr")
    ap.add_argument("--json")
    a = ap.parse_args()
    d = doubts(a.work, a.reading, a.other, a.compare, a.omr)
    if a.json:
        json.dump({b: {"points": p, "why": why} for b, (p, why) in d.items()}, open(a.json, "w"), indent=1,
                  ensure_ascii=False)
    cmp_ = module("transcribe_compare", "transcribe-compare.py")
    reader = cmp_.reader
    os.makedirs(a.out, exist_ok=True)
    engraved = cmp_.cut_bars(cmp_.ev.musicxml_of(a.reading), os.path.join(a.out, "bars"))
    r = subprocess.run(["node", at("transcribe-engrave-bars.mjs"), os.path.join(a.out, "bars")],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(f"no engravings ({r.stderr.strip()[-200:]}): the page shows the crops alone", file=sys.stderr)
    crops = {}
    for s in json.load(open(os.path.join(a.work, "systems.json"))):
        for c in s["crops"]:
            for b in range(c["bars"][0], c["bars"][1] + 1):
                crops[str(b)] = os.path.abspath(os.path.join(a.work, c["file"]))
    text = reader.bars_of(open(a.reading, encoding="utf-8").read()) if a.reading.endswith(".fmn") else {}
    rel = lambda p: html.escape(urllib.parse.quote(os.path.relpath(p, a.out).replace(os.sep, "/")))
    doubted = sorted((b for b in d if d[b][0] > 0), key=lambda b: (-d[b][0], cmp_.ev.bar_key(b)))
    rows = []
    for b in doubted:
        points, why = d[b]
        crop = crops.get(b)
        png = engraved.get(b)
        rows.append(
            f'<section><h2>Bar {html.escape(b)} <small>doubt {points}</small></h2>'
            f'<ul>{"".join(f"<li>{html.escape(w)}</li>" for w in why)}</ul><div class="row">'
            f'<figure><figcaption>the print</figcaption>{f"<img src={chr(34)}{rel(crop)}{chr(34)}>" if crop else ""}</figure>'
            f'<figure><figcaption>as read</figcaption>'
            f'{f"<img src={chr(34)}{rel(png)}{chr(34)}>" if png and os.path.exists(png) else ""}'
            f'<pre>{html.escape(text.get(int(b), "") if b.isdigit() else "")}</pre></figure></div></section>')
    page = f"""<!doctype html><meta charset="utf-8"><title>Bars to proof</title>
<style>
:root{{color-scheme:light}}
body{{font:14px system-ui;margin:16px;background:#f4f4f4;color:#111}}
section{{background:#fff;padding:12px;margin-bottom:20px;box-shadow:0 1px 3px #0003}}
.row{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}
figure{{margin:0}} img{{max-width:100%;display:block}} figcaption,small{{color:#555}}
pre{{white-space:pre-wrap;font-size:12px}}
</style>
<h1>{html.escape(os.path.basename(a.reading))}: {len(doubted)} of {len(d)} bars to proof</h1>
<p>Most doubted first. Nothing speaks against the other {len(d) - len(doubted)} bars; that is no proof of them.</p>
{chr(10).join(rows)}
"""
    with open(os.path.join(a.out, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print(f"{len(doubted)} of {len(d)} bars doubted; {os.path.join(a.out, 'index.html')}")


if __name__ == "__main__":
    main()
