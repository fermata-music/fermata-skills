#!/usr/bin/env python3
"""Training pairs for a music-reading model, from what the transcription
pipeline already has (Fermata's docs/omr-model.md, "Phase 1: the data", source 1).

  omr-pairs.py OUT_DIR SONG_DIR [SONG_DIR ...] [--dry-run]

A SONG_DIR is a song as the bench and the fair set keep it: `work/systems.json`
(what `transcribe-guide.py bars` wrote: each system's page, staves' lines and
bars), `header.fmn`, and a checked score, `key.musicxml` or else
`score.musicxml`. Each staff of each system becomes one pair: the staff cut
from the scan (OUT_DIR/SONG/sNN-K.png, the bars' whole width, five staff
spaces above and below or half way to the next staff) and its label
(the same name, .json): the part and staff, the clef at each bar's start
as the checked score has it, and per bar the checked score's notes on that staff as (onset, step,
alter, octave, length in quarters; a grace note's length is "g").

A system is kept only where the label can be trusted to describe the
picture: every one of its bars is in the checked score, and, where homr's
layout is at hand (`homr.layout.json`, transcribe-homr.py), homr counted
the page's bars as the crops did. OUT_DIR/pairs.jsonl lists every pair;
what was left out and why is printed, with the yield. Where homr's reading
is at hand, the pair says whether homr's notes for the staff equal the
label's (`homr_agrees`; nothing is said of a staff of rests, `rests_only`,
whose label is empty since rests are not kept): a free mark of the pairs homr already reads, and
of the ones it does not, which are the ones to learn from or to distrust.

The scans are public domain and the labels ours or CC0, but both stay out
of git with the songs they come from (fixtures/private/).
"""
import argparse
import collections
import importlib.util
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

from PIL import Image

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


def staff_ids(header, staves, reader):
    """[(part id as the MusicXML has it, staff number)] for a system's staves, top to bottom."""
    names = reader.staff_names(header, 99)  # every declared staff
    parts = []
    for n in names:
        pid = n.split(".")[0]
        if pid not in parts:
            parts.append(pid)
    out = [(f"P{parts.index(n.split('.')[0]) + 1}", n.split(".")[1] if "." in n else "1") for n in names]
    kept = out[len(out) - staves:]
    # a system that would start in the middle of a part (one staff of a piano) is not guessed at
    if kept and len(kept) < len(out) and out[len(out) - staves - 1][0] == kept[0][0]:
        return []
    return kept


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("songs", nargs="+")
    ap.add_argument("--dry-run", action="store_true", help="count, write nothing")
    a = ap.parse_args()
    reader = module("transcribe_read", "transcribe-read.py")
    ev = module("transcribe_eval", "transcribe-eval.py")
    total = collections.Counter()
    why = collections.Counter()
    rows = []
    for folder in a.songs:
        name = os.path.basename(os.path.normpath(folder))
        key = next((os.path.join(folder, k) for k in ("key.musicxml", "score.musicxml")
                    if os.path.exists(os.path.join(folder, k))), None)
        sysfile = os.path.join(folder, "work", "systems.json")
        if not key or not os.path.exists(sysfile) or not os.path.exists(os.path.join(folder, "header.fmn")):
            print(f"{name}: no checked score, no systems or no header; left out", file=sys.stderr)
            continue
        header = open(os.path.join(folder, "header.fmn"), encoding="utf-8").read()
        notes, _ = ev.read(ev.musicxml_of(key))
        root_bars = set()
        text = ev.musicxml_of(key)
        text = re.sub(r"<!DOCTYPE[^>]*>", "", text)
        score = ET.fromstring(text.split("?>", 1)[-1] if text.startswith("<?xml") else text)
        for m in score.iter("measure"):
            root_bars.add(m.get("number"))
        score_parts = {p.get("id") for p in score.findall("part")}
        # the clef on each staff at each bar's start, and the bars a clef changes within: from the
        # checked score, since the crops' own clefs are Audiveris's and miss a change now and then
        clef_at, clef_inside = {}, set()
        for part in score.findall("part"):
            now = {}
            for m in part.findall("measure"):
                started = False
                for el in m:
                    if el.tag == "attributes":
                        for c in el.findall("clef"):
                            st = c.get("number", "1")
                            new = (c.findtext("sign") or "") + (c.findtext("line") or "")
                            if started and now.get(st) != new:
                                clef_inside.add((m.get("number"), part.get("id"), st))
                            now[st] = new
                    elif el.tag in ("note", "backup", "forward"):
                        started = True
                    if not started:
                        for st, v in now.items():
                            clef_at[(m.get("number"), part.get("id"), st)] = v
                for st, v in now.items():
                    clef_at.setdefault((m.get("number"), part.get("id"), st), v)
        homr_notes = None
        if os.path.exists(os.path.join(folder, "homr.musicxml")):
            homr_notes, _ = ev.read(ev.musicxml_of(os.path.join(folder, "homr.musicxml")))
        bad_pages = set()
        layout = os.path.join(folder, "homr.layout.json")
        if os.path.exists(layout):
            bad_pages = {p["page"] for p in json.load(open(layout))["pages"] if not p.get("agreed")}
        pages = {}
        seen = kept = 0
        for s in json.load(open(sysfile)):
            ids = staff_ids(header, s["staves"], reader)
            bars = [str(b) for b in range(s["bars"][0], s["bars"][1] + 1)]
            seen += s["staves"]
            reason = None
            if s["page"] in bad_pages:
                reason = "homr counts the page's bars otherwise"
            elif any(b not in root_bars for b in bars):
                reason = "a bar of the system is not in the checked score"
            elif len(ids) != s["staves"]:
                reason = "its staves are not whole parts of the header's"
            elif any(pid not in score_parts for pid, _ in ids):
                reason = "a part of the header is not in the checked score"
            if reason:
                why[reason] += s["staves"]
                continue
            x0 = min(c["x"][0] for c in s["crops"])
            x1 = max(c["x"][1] for c in s["crops"])
            for k, ((pid, staff), lines) in enumerate(zip(ids, s["lines"])):
                space = (lines[-1] - lines[0]) / 4
                top, bottom = lines[0] - 5 * space, lines[-1] + 5 * space
                if k > 0:
                    top = max(top, (s["lines"][k - 1][-1] + lines[0]) / 2)
                if k + 1 < len(s["lines"]):
                    bottom = min(bottom, (lines[-1] + s["lines"][k + 1][0]) / 2)
                label_bars = []
                count = 0
                for b in bars:
                    ns = sorted(notes.get((b, pid, staff), collections.Counter()).elements())
                    count += len(ns)
                    label_bars.append({"bar": b, "notes": [list(n) for n in ns]})
                agrees = None
                if homr_notes is not None and count:  # a staff of rests says nothing about the reader
                    agrees = all(notes.get((b, pid, staff), {}) == homr_notes.get((b, pid, staff), {}) for b in bars)
                stem = f"{name}/s{s['system']:02d}-{k + 1}"
                row = {"image": stem + ".png", "label": stem + ".json", "song": name, "system": s["system"],
                       "page": s["page"], "part": pid, "staff": int(staff),
                       # the clef at each bar's start as the checked score has it (G2 treble, F4 bass),
                       # and the bars it changes within
                       "clefs": [[b, clef_at.get((b, pid, staff), "")] for b in bars],
                       "clef_changes_within": [b for b in bars if (b, pid, staff) in clef_inside],
                       "bars": [s["bars"][0], s["bars"][1]], "notes": count, "rests_only": count == 0,
                       "homr_agrees": agrees}
                rows.append(row)
                kept += 1
                total["notes"] += count
                total["agrees"] += 1 if agrees else 0
                total["judged"] += 1 if agrees is not None else 0
                if a.dry_run or int(bottom) <= int(top) or int(x1) <= int(x0):
                    continue
                if s["page_file"] not in pages:
                    pages[s["page_file"]] = Image.open(s["page_file"]).convert("L")
                page = pages[s["page_file"]]
                os.makedirs(os.path.join(a.out, name), exist_ok=True)
                page.crop((max(0, int(x0)), max(0, int(top)), min(page.width, int(x1)),
                           min(page.height, int(bottom)))).save(os.path.join(a.out, stem + ".png"))
                with open(os.path.join(a.out, stem + ".json"), "w", encoding="utf-8") as f:
                    json.dump(dict(row, bars_notes=label_bars), f, ensure_ascii=False)
        total["seen"] += seen
        total["kept"] += kept
        print(f"{name:32s} staves seen {seen:4d}, kept {kept:4d}")
    if not a.dry_run:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "pairs.jsonl"), "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    pct = lambda x, y: f"{100 * x / y:.0f}%" if y else "-"
    print(f"all: {total['kept']} of {total['seen']} staves kept ({pct(total['kept'], total['seen'])}), "
          f"{total['notes']} notes; homr already reads {total['agrees']} of the {total['judged']} it was "
          f"compared on ({pct(total['agrees'], total['judged'])})")
    for r, n in why.most_common():
        print(f"  left out, {n} staves: {r}")


if __name__ == "__main__":
    main()
