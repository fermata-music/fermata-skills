#!/usr/bin/env python3
"""Check a reading's pitches against the scan's noteheads, with no model
(Fermata's docs/transcribing.md, "Checking a reading against the page").

  transcribe-verify.py WORK READING.fmn|.musicxml [--bars] [--json OUT]

WORK is what `transcribe-guide.py bars` wrote (systems.json: each bar's
page, x span and staves' lines). For every bar and staff the noteheads on
the page are found (the staff lines erased, hollow heads filled, stems,
beams and text left out by their size and shape; a stack of heads in a
chord counted a head to each line or space it spans), each placed against
the staff's lines as a step (a line or a space), and the reading's notes of
that bar and staff placed by the system's clef. A note whose step no head
on the page has is flagged: a pitch read a line or a space off, a chord
note that is not there. Accidentals and rhythm are not checked; grace notes
are left out. The bars flagged are the ones to read again (by eye, or by
the model with transcribe-settle.py); the rest have a head at every written
pitch.
"""
import argparse
import collections
import importlib.util
import json
import os
import sys

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
# the skill's own scripts, which these measure (research/ is not shipped with the plugin)
PIPELINE = os.path.join(os.path.dirname(HERE), "plugins", "scan-to-score", "skills", "scan-to-score", "scripts")


def at(file):
    """A script of the pipeline's, else one of research/'s."""
    return os.path.join(PIPELINE if os.path.exists(os.path.join(PIPELINE, file)) else HERE, file)
STEPS = "CDEFGAB"
BOTTOM = {"T": 30, "B": 18, "S": 28, "A": 24, "N": 22}


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, at(file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def components(mask):
    """Connected components of a boolean array (4-neighbour), as lists of
    (y, x)."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    out = []
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        pts = []
        while stack:
            y, x = stack.pop()
            pts.append((y, x))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        out.append(pts)
    return out


def heads(gray, x0, x1, lines, top_limit, bottom_limit):
    """The steps (0 the bottom line, 1 the space above, ...) of the
    noteheads between x0 and x1 on the staff whose five line heights are
    `lines`, looking from top_limit to bottom_limit."""
    il = (lines[4] - lines[0]) / 4
    y0, y1 = int(max(0, top_limit)), int(min(gray.shape[0], bottom_limit))
    ink = gray[y0:y1, x0:x1] < 140
    if ink.size == 0:
        return set()
    # erase the staff lines and ledger-height lines: short vertical runs at a
    # line's height
    thick = max(2, int(round(il * 0.2)))
    for k in range(-6, 11):
        # k counts lines up from the bottom one: 0 to 4 the staff's, the rest ledger heights
        y = lines[4 - k] if 0 <= k <= 4 else lines[4] - k * il
        y = int(round(y)) - y0
        if not (0 <= y < ink.shape[0]):
            continue
        for x in range(ink.shape[1]):
            if not ink[y, x]:
                continue
            a = y
            while a > 0 and ink[a - 1, x]:
                a -= 1
            b = y
            while b < ink.shape[0] - 1 and ink[b + 1, x]:
                b += 1
            if b - a + 1 <= thick + 1:
                ink[a:b + 1, x] = False
    # fill the holes (hollow heads): background not reachable from the edge
    im = Image.fromarray(np.where(ink, 0, 255).astype(np.uint8))
    from PIL import ImageDraw
    pad = Image.new("L", (im.width + 2, im.height + 2), 255)
    pad.paste(im, (1, 1))
    ImageDraw.floodfill(pad, (0, 0), 128)
    filled = np.array(pad)[1:-1, 1:-1] != 128
    # an opening the size of half a space: lines, stems, thin strokes go
    r = max(3, int(il * 0.5)) | 1
    opened = Image.fromarray((filled * 255).astype(np.uint8)).filter(ImageFilter.MinFilter(r)).filter(ImageFilter.MaxFilter(r))
    mask = np.array(opened) > 0
    steps = set()
    for pts in components(mask):
        ys = [p[0] for p in pts]
        xs = [p[1] for p in pts]
        h = max(ys) - min(ys) + 1
        w = max(xs) - min(xs) + 1
        if w < 0.9 * il or w > 2.2 * il or h < 0.6 * il or len(pts) < 0.5 * il * il:
            continue  # not a head: a dot, a beam, a clef, a letter
        n = max(1, int(round(h / il)))
        top = y0 + min(ys)
        for k in range(n):
            yc = top + il * (k + 0.5) if n > 1 else y0 + (min(ys) + max(ys)) / 2
            steps.add(int(round((lines[4] - yc) / (il / 2))))
    return steps


def omr_heads(book):
    """heads[(page, system on the page)] = per staff of the system (top
    to bottom) a list of (x centre, step): every notehead Audiveris kept,
    its step counted from the staff's bottom line."""
    import re
    import xml.etree.ElementTree as ET
    import zipfile
    z = zipfile.ZipFile(book)
    sheets = sorted((n for n in z.namelist() if re.match(r"sheet#\d+/sheet#\d+\.xml$", n)),
                    key=lambda n: int(re.search(r"#(\d+)", n).group(1)))
    out = {}
    for pi, n in enumerate(sheets, 1):
        root = ET.fromstring(z.read(n))
        by_staff = collections.defaultdict(list)
        for h in root.iter("head"):
            b = h.find("bounds")
            if b is None or h.get("staff") is None:
                continue
            x = int(b.get("x")) + int(b.get("w")) / 2
            by_staff[h.get("staff")].append((x, 4 - int(h.get("pitch"))))
        for si, sysm in enumerate((s for s in root.iter("system")
                                   if any(True for _ in s.iter("staff")) and s.findall("stack")), 1):
            out[(pi, si)] = [by_staff.get(st.get("id"), []) for st in sysm.iter("staff")
                             if len(st.findall("lines/line")) == 5]
    return out


CLEF_BOTTOM = {("G", "2"): 30, ("F", "4"): 18, ("C", "1"): 28, ("C", "3"): 24, ("C", "4"): 22}


def reading_notes(path):
    """notes[(bar, part, staff)] = set of (diatonic index (C0 = 0), the bottom
    line of the clef the reading has in force there), grace notes left out."""
    ev = module("transcribe_eval", "transcribe-eval.py")
    import xml.etree.ElementTree as ET
    xml = ev.musicxml_of(path)
    root = ET.fromstring(xml.split("?>", 1)[-1] if xml.startswith("<?xml") else xml)
    out = collections.defaultdict(set)
    for part in root.iter("part"):
        clef = {}  # staff -> bottom line's diatonic index, as the reading has it
        for m in part.iter("measure"):
            for el in m:
                if el.tag == "attributes":
                    for c in el.findall("clef"):
                        b = CLEF_BOTTOM.get((c.findtext("sign"), c.findtext("line")))
                        if b is not None:
                            clef[c.get("number", "1")] = b - 7 * -int(c.findtext("clef-octave-change") or 0)
                if el.tag != "note":
                    continue
                p = el.find("pitch")
                if p is None or el.find("grace") is not None or el.find("cue") is not None:
                    continue
                d = int(p.findtext("octave")) * 7 + STEPS.index(p.findtext("step"))
                staff = el.findtext("staff", "1")
                out[(m.get("number"), part.get("id"), staff)].add((d, clef.get(staff)))
    return out


def check(work, reading, omr=None):
    """The flags: one per bar and staff where a written pitch has no head at
    its step, as dicts: bar, the system's number, the staff's index in it
    (top to bottom), the written notes with no head, and the heads found
    (names by the clef in force at the bar's start; a note placed by the
    clef in force at its end, where the clef changes in the bar, counts
    too). Also the count of bar-staves checked and the systems."""
    from_omr = omr_heads(omr) if omr else None
    systems = json.load(open(os.path.join(work, "systems.json")))
    notes = reading_notes(reading)
    flags = []
    pages = {}
    checked = 0
    for s in systems:
        page = s["page_file"]
        if page not in pages:
            pages[page] = np.array(Image.open(page).convert("L"))
        gray = pages[page]
        lines = s["lines"]
        n = len(lines)
        # the staves from the bottom: the piano's left hand, its right hand,
        # then the voice (a system of the piano alone has no voice staff)
        roles = [("P2", "2"), ("P2", "1"), ("P1", "1")][:n][::-1] if n <= 3 else None
        if roles is None:
            continue
        for crop in s["crops"]:
            x0, x1 = crop["x"]
            bars = list(range(crop["bars"][0], crop["bars"][1] + 1))
            if len(bars) != 1:
                continue
            bar = str(bars[0])
            for i, (pid, staff) in enumerate(roles):
                ls = crop.get("lines", lines)[i]
                il = (ls[4] - ls[0]) / 4
                lo = (lines[i - 1][4] + ls[0]) / 2 if i > 0 else ls[0] - 5 * il
                hi = (ls[4] + lines[i + 1][0]) / 2 if i + 1 < n else ls[4] + 5 * il
                if from_omr is not None and s.get("source") == "omr":
                    staves = from_omr.get((s["page"], s["on_page"]), [])
                    found = {k for x, k in staves[i] if x0 <= x <= x1} if i < len(staves) else set()
                else:
                    found = heads(gray, int(x0) + 4, int(x1) - 4, ls, lo, hi)
                bottom = BOTTOM.get(crop.get("clefs", s["clefs"])[i], 30)
                bottom_end = BOTTOM.get(crop.get("clefs_end", crop.get("clefs", s["clefs"]))[i], bottom)
                written = notes.get((bar, pid, staff), set())
                checked += 1
                # on the page by the clef the crop names, at the bar's start or
                # end, or by the reading's own clef there (a clef Audiveris missed)
                missing = sorted({d for d, own in written
                                  if d - bottom not in found and d - bottom_end not in found
                                  and (own is None or d - own not in found)})
                if missing:
                    name = lambda d: f"{STEPS[d % 7]}{d // 7}"
                    flags.append({"bar": bar, "system": s["system"], "staff": i,
                                  "missing": [name(d) for d in missing],
                                  "heads": [name(k + bottom) for k in sorted(found)]})
    return flags, checked, systems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work")
    ap.add_argument("reading")
    ap.add_argument("--bars", action="store_true", help="print every flagged bar and why")
    ap.add_argument("--json")
    ap.add_argument("--omr", help="Audiveris's project (.omr) the crops were cut from: take the "
                                  "noteheads it found, rather than finding them here")
    a = ap.parse_args()
    flags, checked, systems = check(a.work, a.reading, a.omr)
    roles = {3: ["P1 staff 1", "P2 staff 1", "P2 staff 2"], 2: ["P2 staff 1", "P2 staff 2"], 1: ["P2 staff 2"]}
    flagged = {}
    for f in flags:
        n = next(s["staves"] for s in systems if s["system"] == f["system"])
        flagged.setdefault(f["bar"], []).append(
            f"{roles[n][f['staff']]}: no head at {' '.join(f['missing'])} (heads at {' '.join(f['heads']) or '-'})")

    def key(b):
        try:
            return (0, int(b))
        except ValueError:
            return (1, b)
    print(f"{len(flagged)} bars flagged of {len({str(b) for s in systems for b in range(s['bars'][0], s['bars'][1] + 1)})} "
          f"({checked} bar-staves checked)")
    if a.bars:
        for b in sorted(flagged, key=key):
            for line in flagged[b]:
                print(f"  bar {b}: {line}")
    if a.json:
        json.dump({"flagged": flagged, "flags": flags}, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
