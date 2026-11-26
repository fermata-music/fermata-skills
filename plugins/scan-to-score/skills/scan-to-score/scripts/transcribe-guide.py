#!/usr/bin/env python3
"""Reading aids for a hand transcription (docs/transcribing.md, step 2).

  transcribe-guide.py layout PAGE.png [PAGE.png ...]
      Every staff found on each scanned page (its top and bottom line, in
      pixels) and the x of its barlines: where the systems and bars are, so
      bars can be cropped one or two at a time and counted.

  transcribe-guide.py crop PAGE.png X0 X1 Y0 Y1 CLEFS OUT.png [SCALE]
      Crops that stretch of the page and names every line and space of each
      staff in it, in gutters left and right (red: lines, blue: spaces), with
      faint guides at ledger-line heights. CLEFS gives each staff in the crop,
      top to bottom: T treble, B bass, S soprano, A alto, N tenor (e.g. TTB
      for voice and piano). Reading
      a pitch against a named line is far surer than counting lines by eye.

  transcribe-guide.py bars OUT_DIR PAGE.png [PAGE.png ...] [--from P:S] [--to P:S] [--first-bar N] [--clefs TTB]
      The deterministic half of reading: finds every system on the pages (the
      staves a system's opening line joins), its barlines (the x a line
      crosses every staff of the system at), numbers the bars from
      --first-bar, and writes each system's bars a bar at a time as named crops
      (OUT_DIR/sNN-bAA-BB.png, the staves' lines and spaces named, the lowest
      staff of a system read as bass, the rest treble, unless --clefs names
      each staff's clef as `crop` does; a system with fewer staves takes
      the last of them, its top staves left out; with --omr BOOK.omr the
      systems, staves and bars are Audiveris's, read from its project file,
      the pages being its sheets in order, rather than found here, a
      measure narrower than 2.5 staff spaces (a courtesy key at a system's
      end) left out and a page where Audiveris found no system read here, and
      each crop's lines named for the clefs Audiveris found in force at its
      start) with OUT_DIR/systems.json
      saying which page, staves and bars each crop holds. --from and --to name
      the piece's first and last system as page:system (1-based, in the order
      the pages are given), to leave out what precedes or follows it;
      --per-crop N bars to a crop (default 1), --scale S to enlarge them
      (default 1.4: what read best, docs/transcribing.md); with
      OUT_DIR "-" and neither, it only lists the systems found, to choose them.

Needs Pillow and numpy. Scans at 300 dpi (pdftoppm -r 300) read best.
"""
import re
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

STEPS = "CDEFGAB"
# the diatonic index (C0 = 0) of each clef's bottom line: treble E4, bass
# G2, soprano C4, alto F3, tenor D3
BOTTOM = {"T": 30, "B": 18, "S": 28, "A": 24, "N": 22}


def staves_of(gray):
    """Five-line staves: lists of five line heights."""
    ink = gray < 128
    # a line that tilts spreads over a few rows: count each row with the
    # rows either side of it (a short or tilted staff otherwise falls short)
    near = ink.copy()
    near[1:] |= ink[:-1]
    near[:-1] |= ink[1:]
    rows = np.where(near.sum(1) > ink.shape[1] * 0.30)[0]
    lines = []
    for r in rows:
        if lines and r - lines[-1][-1] <= 2:
            lines[-1].append(r)
        else:
            lines.append([r])
    lines = [sum(l) / len(l) for l in lines]
    # rows a few pixels apart are one thick line, not two
    merged = []
    for l in lines:
        if merged and l - merged[-1][-1] <= 6:
            merged[-1].append(l)
        else:
            merged.append([l])
    lines = [sum(l) / len(l) for l in merged]
    staves = []
    i = 0
    while i + 4 < len(lines):
        group = lines[i:i + 5]
        gaps = [b - a for a, b in zip(group, group[1:])]
        # a staff: five lines evenly spaced (a stray row taken in is not one)
        if max(gaps) < 30 and min(gaps) > 0 and max(gaps) <= 1.3 * min(gaps):
            staves.append(group)
            i += 5
        else:
            i += 1
    return staves


def _lines_x(ink, t, b, frac=0.9):
    col = ink[t : b + 1, :].sum(0)
    xs = np.where(col >= (b - t + 1) * frac)[0]
    groups = []
    for x in xs:
        if groups and x - groups[-1][-1] <= 6:
            groups[-1].append(x)
        else:
            groups.append([x])
    return [int(sum(g) / len(g)) for g in groups]


def systems_of(path):
    """The systems of a page: staves joined by the system's opening line, and
    the barlines that cross all of them."""
    gray = np.array(Image.open(path).convert("L"))
    ink = gray < 128
    staves = staves_of(gray)
    xs = [_lines_x(ink, int(s[0]), int(s[4])) for s in staves]
    systems = []
    for i, s in enumerate(staves):
        joined = False
        if systems:
            prev = staves[i - 1]
            gap_t, gap_b = int(prev[4]) + 1, int(s[0]) - 1
            for x in xs[i][:1]:
                # the opening line runs on down through the gap between staves
                band = ink[gap_t:gap_b, max(0, x - 3) : x + 4].any(1)
                if gap_b > gap_t and band.mean() > 0.9:
                    joined = True
        if joined:
            systems[-1].append(i)
        else:
            systems.append([i])
    out = []
    for group in systems:
        common = []
        for x in xs[group[0]]:
            if all(any(abs(x - y) <= 6 for y in xs[j]) for j in group[1:]):
                common.append(x)
        # a double or final barline is two lines: one barline
        merged = []
        for x in common:
            if merged and x - merged[-1] <= 24:
                merged[-1] = x
            else:
                merged.append(x)
        out.append({
            "staves": [[round(staves[j][0]), round(staves[j][4])] for j in group],
            "barlines": merged,
        })
    return out


def line_at(pts, x):
    """A staff line's height at x, between the points Audiveris measured
    along it (a scan's lines bow and tilt)."""
    if x <= pts[0][0]:
        return pts[0][1]
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        if x <= xb:
            return ya + (yb - ya) * (x - xa) / (xb - xa) if xb > xa else ya
    return pts[-1][1]


def staves_lines(page, tops_bottoms):
    """Each staff's five line heights, where the staves were found by their
    top and bottom lines (evenly between them)."""
    return [[t + (b - t) * k / 4 for k in range(5)] for t, b in tops_bottoms]


def omr_systems(book):
    """The systems of each sheet of an Audiveris project (.omr): per system its
    staves (each staff's five lines' heights at its middle) and its measures'
    left and right x, as Audiveris found them."""
    import xml.etree.ElementTree as ET
    import zipfile

    z = zipfile.ZipFile(book)
    sheets = sorted((n for n in z.namelist() if re.match(r"sheet#\d+/sheet#\d+\.xml$", n)),
                    key=lambda n: int(re.search(r"#(\d+)", n).group(1)))
    pages = []
    kinds = {"TREBLE": "T", "BASS": "B", "SOPRANO": "S", "ALTO": "A", "TENOR": "N"}
    for n in sheets:
        root = ET.fromstring(z.read(n))
        clefs = {}  # staff id -> [(x, letter)]
        for c in root.iter("clef"):
            b = c.find("bounds")
            # an octave clef (G_CLEF_8VA, ...) or a kind not named here is not
            # trusted: the clef given stands (Audiveris read Paradis's soprano
            # C clefs as treble 8va); nor is a clef within a system Audiveris is
            # unsure of: its spurious bass clefs (Mayer's bar 21, Chausson's
            # bar 9) graded 0.50 and 0.51, the real changes 0.59 (a small
            # clef, Chaminade's bar 16) to 0.78
            sure = c.get("frozen") == "true" or float(c.get("grade", "0")) >= 0.56
            if (b is not None and c.get("staff") and c.get("kind") in kinds and sure
                    and c.get("shape") in ("G_CLEF", "F_CLEF", "C_CLEF", "G_CLEF_SMALL", "F_CLEF_SMALL")):
                clefs.setdefault(c.get("staff"), []).append((int(b.get("x")), kinds[c.get("kind")]))
        found = []
        for sysm in root.iter("system"):
            staves = []
            staff_clefs = []
            curves = []
            for st in sysm.iter("staff"):
                ys = []
                pts_of = []
                for line in st.findall("lines/line"):
                    pts = sorted((float(p.get("x")), float(p.get("y"))) for p in line.findall("point"))
                    if pts:
                        ys.append(sum(y for _, y in pts) / len(pts))
                        pts_of.append(pts)
                if len(ys) == 5:
                    staves.append(sorted(ys))
                    curves.append(sorted(pts_of, key=lambda p: sum(y for _, y in p) / len(p)))
                    staff_clefs.append(sorted(clefs.get(st.get("id"), [])))
            stacks = [(int(s.get("left")), int(s.get("right"))) for s in sysm.findall("stack")]
            if staves:
                # a sliver at a system's end (a courtesy key or time) is no bar
                il = (staves[0][4] - staves[0][0]) / 4
                stacks = [(l, r) for l, r in stacks if r - l >= 2.5 * il]
            if staves and stacks:
                order = sorted(range(len(staves)), key=lambda i: staves[i][0])
                found.append({"staves": [staves[i] for i in order], "stacks": stacks,
                              "clefs": [staff_clefs[i] for i in order],
                              "curves": [curves[i] for i in order]})
        pages.append(found)
    return pages


def _comb(dark, a, b, sp_lo, sp_hi):
    """The five evenly spaced rows between a and b that are darkest together:
    (score, top row, spacing). `dark` is each row's mean darkness."""
    best = (-1.0, a, sp_lo)
    sp = sp_lo
    while sp <= sp_hi:
        y = float(a)
        while y + 4 * sp <= b:
            rows = [int(round(y + k * sp)) for k in range(5)]
            # lines, not a black slab: the rows between them count against it
            between = [int(round(y + (k + 0.5) * sp)) for k in range(4)]
            score = sum(dark[r] for r in rows) - sum(dark[r] for r in between)
            if score > best[0]:
                best = (score, y, sp)
            y += 1
        sp += 0.25
    return best


def homr_systems(folder, pages, given=None):
    """The systems of each page from what homr left beside it in FOLDER
    (`p-N.txt`, the staff boxes `homr --write-staff-positions` writes, a
    grand staff one box; `p-N.musicxml`, its reading, whose system breaks
    give each system's bar count), for a machine without Audiveris. homr's
    count of a system's bars is taken (on the fair set's 97 systems it was
    Audiveris's every time) and the staff lines and that many barlines are
    found in the picture inside homr's boxes; a system where the picture
    does not show that many says so (`sure` false), which is a question for
    the person. `given` is {system number in the piece's order: its bar
    count as a person counted it}, which overrides homr's."""
    import os
    import xml.etree.ElementTree as ET

    out = []
    nth = 0
    for n, page in enumerate(pages, 1):
        txt = os.path.join(folder, f"p-{n}.txt")
        xml = os.path.join(folder, f"p-{n}.musicxml")
        if not os.path.exists(txt):
            out.append([])
            continue
        gray = np.array(Image.open(page).convert("L")).astype(np.float32)
        H, W = gray.shape
        paper = float(np.median(gray))
        dark = np.clip(paper - gray, 0, None) / max(paper, 1.0)
        ink = gray < paper * 0.62
        boxes = []
        for line in open(txt):
            f = line.split()
            if len(f) != 5:
                continue
            kind, cx, cy, w, h = int(float(f[0])), *map(float, f[1:])
            boxes.append((kind, int((cx - w / 2) * W), int((cy - h / 2) * H), int((cx + w / 2) * W), int((cy + h / 2) * H)))
        boxes.sort(key=lambda b: b[2])
        # homr's bars per system, from the first part's system breaks
        counts = []
        if os.path.exists(xml):
            part = ET.parse(xml).getroot().find("part")
            for m in (part.findall("measure") if part is not None else []):
                pr = m.find("print")
                if not counts or (pr is not None and pr.get("new-system") == "yes"):
                    counts.append(0)
                counts[-1] += 1
        # a system ends with its grand staff; with no grand staff on the page, every staff is one
        groups, now = [], []
        grand = any(b[0] == 1 for b in boxes)
        for b in boxes:
            now.append(b)
            if b[0] == 1 or not grand:
                groups.append(now)
                now = []
        if now:
            groups.append(now)
        singles = [b[4] - b[2] for b in boxes if b[0] == 0]
        found = []
        for gi, group in enumerate(groups):
            staves, curves = [], []
            for kind, x0, y0, x1, y1 in group:
                h = y1 - y0
                # a staff space is about a 4.5th of a single staff's box, less where the scan tilts
                # (the box is then taller than the staff); a grand staff's box says less
                one = sorted(singles)[len(singles) // 2] if singles else None
                lo, hi = (h / 7.5, h / 4.2) if kind == 0 else (one / 7.5, one / 4.2) if one else (h / 24, h / 9)
                regions = [(y0 - hi, y1 + hi)] if kind == 0 else [(y0 - hi, (y0 + y1) / 2), ((y0 + y1) / 2, y1 + hi)]
                width = x1 - x0
                for a, b in regions:
                    def strip(k):
                        return dark[:, x0 + width * k // 9: x0 + width * (k + 1) // 9].mean(1)
                    # the middle strip first, wherever its five lines are in the region, then outwards,
                    # each strip's lines close to its neighbour's (a scan's lines tilt and bow; a beam
                    # or a slur must not pull a strip a line off)
                    _, y, sp = _comb(strip(4), max(0, int(a)), min(H - 1, int(b)), lo, hi)
                    got = {4: y}
                    for order in (range(5, 9), range(3, -1, -1)):
                        prev = y
                        for k in order:
                            _, prev, _ = _comb(strip(k), max(0, int(prev - 0.35 * sp)),
                                               min(H - 1, int(prev + 4.35 * sp) + 1), sp, sp)
                            got[k] = prev
                    pts = [[(x0 + width * (k + 0.5) / 9, got[k] + q * sp) for k in range(9)] for q in range(5)]
                    staves.append([sum(yy for _, yy in line) / len(line) for line in pts])
                    curves.append(pts)
            last = group[-1]
            il = (staves[-1][4] - staves[-1][0]) / 4
            # barlines: columns inked from the top line to the bottom line of the lowest part
            # (both staves of a grand staff), a tilted line counted over the columns beside it
            t = int(staves[-2][0] if last[0] == 1 else staves[-1][0])
            b = int(staves[-1][4])
            xa, xb = max(0, int(last[1] - 2 * il)), min(W, int(last[3] + 2 * il))
            band = ink[t:b + 1, xa:xb]
            wide = band.copy()
            for k in (1, 2):
                wide[:, k:] |= band[:, :-k]
                wide[:, :-k] |= band[:, k:]
            col = wide.mean(0)
            nth += 1
            counted = (given or {}).get(nth)
            want = counted or (counts[gi] if gi < len(counts) else None)
            # every column that could be a barline, one a cluster (a double bar is one: its right line)
            cands, last_x = [], 0
            for x in np.where(col >= 0.5)[0]:
                if cands and x - last_x <= 1.6 * il:
                    # one barline (a double bar, a repeat's dots, a stem close by): its fullest column
                    if float(col[x]) >= cands[-1][1]:
                        cands[-1] = (int(x), float(col[x]))
                    last_x = x
                else:
                    cands.append((int(x), float(col[x])))
                    last_x = x
            sure = False
            lines = []
            if cands:
                first = cands[0]
                rest = cands[1:]
                if want is None:
                    lines = [first[0]] + [x for x, s in rest if s >= 0.85]
                else:
                    chosen = []
                    for x, s in sorted(rest, key=lambda c: -c[1]):
                        if len(chosen) == want:
                            break
                        # a sliver (a courtesy key or time after the last barline) is no bar
                        if x - first[0] >= 2.5 * il and all(abs(x - c[0]) >= 2.5 * il for c in chosen):
                            chosen.append((x, s))
                    lines = [first[0]] + sorted(x for x, _ in chosen)
                    # sure: as many as homr counted, each a line right through, the next best clearly less
                    left = [s for x, s in rest if all(x != c[0] for c in chosen) and x - first[0] >= 2.5 * il
                            and all(abs(x - c[0]) >= 2.5 * il for c in chosen)]
                    sure = (len(chosen) == want and min(s for _, s in chosen) >= 0.8
                            and (not left or max(left) < min(s for _, s in chosen) - 0.08))
                lines = [xa + x for x in lines]
            if want and len(lines) - 1 != want:
                # the picture does not show them: the box cut evenly, so the reader has pictures at least
                lines = [int(last[1] + (last[3] - last[1]) * k / want) for k in range(want + 1)]
                sure = False
            if len(lines) < 2:
                # never dropped: the bars after it would be numbered wrongly with nothing said
                lines, sure = [int(last[1]), int(last[3])], False
            found.append({"staves": staves, "curves": curves, "barlines": lines,
                          "sure": bool(sure or (counted and len(lines) - 1 == counted)), "homr_bars": want, "nth": nth})
        out.append(found)
    return out


def bars(out_dir, pages, start=None, end=None, first_bar=1, per_crop=1, scale=1.4, clefs_given=None, book=None, homr=None, counted=None):
    import json
    import os

    if out_dir != "-":
        os.makedirs(out_dir, exist_ok=True)
    found = []
    omr = omr_systems(book) if book else None
    if omr is not None and len(omr) != len(pages):
        sys.exit(f"{book} has {len(omr)} sheets, {len(pages)} pages given")
    seen = homr_systems(homr, pages, counted) if homr else None
    for pi, page in enumerate(pages, 1):
        if seen is not None and seen[pi - 1]:
            page_systems = [{"source": "homr" if o["sure"] else "homr-unsure", "homr_bars": o["homr_bars"],
                             "homr_system": o["nth"],
                             "staves": [[round(s[0]), round(s[4])] for s in o["staves"]],
                             "lines": o["staves"], "curves": o["curves"], "barlines": o["barlines"]}
                            for o in seen[pi - 1]]
        elif omr is not None and omr[pi - 1]:
            page_systems = [{"source": "omr", "staves": [[round(s[0]), round(s[4])] for s in o["staves"]],
                             "lines": o["staves"], "clef_marks": o["clefs"], "curves": o["curves"],
                             "barlines": [o["stacks"][0][0]] + [r for _, r in o["stacks"]]}
                            for o in omr[pi - 1]]
            if clefs_given:
                # a system Audiveris found with fewer staves than the piece has,
                # where the guide's own finder has all of them in the same place
                # (Faure's first page: Audiveris took a system for two staves and
                # one bar), is taken from the guide
                own = None
                for i, ps in enumerate(page_systems):
                    if len(ps["staves"]) >= len(clefs_given):
                        continue
                    own = own if own is not None else systems_of(page)
                    top, bottom = ps["staves"][0][0], ps["staves"][-1][1]
                    for g in own:
                        if (len(g["staves"]) == len(clefs_given) and g["staves"][0][0] <= bottom
                                and g["staves"][-1][1] >= top and len(g["barlines"]) > 1):
                            page_systems[i] = dict(g, source="found")
                            break
        else:
            page_systems = systems_of(page)
        for si, sysm in enumerate(page_systems, 1):
            # room above and below: up to halfway to the next system
            prev = page_systems[si - 2]["staves"][-1][1] if si > 1 else 0
            nxt = page_systems[si]["staves"][0][0] if si < len(page_systems) else 10**9
            sysm["room"] = [(prev + sysm["staves"][0][0]) // 2 if si > 1 else 0,
                            (sysm["staves"][-1][1] + nxt) // 2]
            found.append((pi, si, page, sysm))
    if start is None and end is None and out_dir == "-":
        for pi, si, _, sysm in found:
            print(f"page {pi} system {si}: {len(sysm['staves'])} staves, {len(sysm['barlines']) - 1} bars")
        return []
    def index(ps):
        if ps is None:
            return None
        p, s = (int(v) for v in ps.split(":"))
        for k, (pi, si, _, _) in enumerate(found):
            if (pi, si) == (p, s):
                return k
        sys.exit(f"no system {ps}: the pages hold {[(f[0], f[1]) for f in found]}")
    a = index(start) or 0
    b = index(end)
    chosen = found[a : (b + 1 if b is not None else None)]
    bar = first_bar
    record = []
    for n, (pi, si, page, sysm) in enumerate(chosen, 1):
        lines = sysm["barlines"]
        count = len(lines) - 1
        if count < 1:
            sys.exit(f"page {pi} system {si}: found no bars")
        top = sysm["staves"][0][0]
        bottom = sysm["staves"][-1][1]
        height = bottom - top
        y0 = max(sysm["room"][0], top - int(height * 0.45))
        y1 = min(sysm["room"][1], bottom + int(height * 0.25))
        clefs = clefs_given or "T" * (len(sysm["staves"]) - 1) + "B"
        if len(clefs) > len(sysm["staves"]):
            # a system with fewer staves leaves out the top ones (a song's
            # introduction, the piano alone with no voice staff)
            clefs = clefs[len(clefs) - len(sysm["staves"]):]
        if len(clefs) != len(sysm["staves"]):
            sys.exit(f"page {pi} system {si}: {len(sysm['staves'])} staves, --clefs names {len(clefs)}")
        crops = []
        marks = sysm.get("clef_marks")
        for k in range(0, count, per_crop):
            j = min(k + per_crop, count)
            crop_clefs = clefs
            end_clefs = None
            if marks:
                # each staff's clef in force where the crop starts (Audiveris's,
                # else the one given): the last clef at or before its first bar
                crop_clefs = "".join(
                    ([c for x, c in m if x <= lines[k] + 40] or [c for _, c in m[:1]] or [given])[-1]
                    for m, given in zip(marks, clefs))
                # and in force at its end: a clef printed within the bar
                end_clefs = "".join(
                    ([c for x, c in m if x <= lines[j] - 10] or [start])[-1]
                    for m, start in zip(marks, crop_clefs))
            x0 = max(0, lines[k] - (180 if k == 0 else 25))
            x1 = lines[j] + 25
            first, last = bar + k, bar + j - 1
            name = f"s{n:02d}-b{first:02d}-{last:02d}.png"
            # quiet: the crop's own line of staves
            stdout, sys.stdout = sys.stdout, open(os.devnull, "w")
            try:
                if "curves" in sysm:
                    # each line's height where this crop is, not its mean along the page
                    mid = (lines[k] + lines[j]) / 2
                    local = [np.array([line_at(p, mid) for p in staff]) for staff in sysm["curves"]]
                else:
                    local = [np.array(s) for s in sysm["lines"]] if "lines" in sysm else None
                crop(page, x0, x1, y0, y1, crop_clefs, os.path.join(out_dir, name), scale, local, end_clefs)
                if local is not None:
                    crops_lines = [[round(float(y), 1) for y in s] for s in local]
            finally:
                sys.stdout.close()
                sys.stdout = stdout
            crops.append({"file": name, "bars": [first, last],
                          "x": [int(lines[k]), int(lines[j])], "clefs": crop_clefs,
                          **({"clefs_end": end_clefs} if end_clefs and end_clefs != crop_clefs else {}),
                          **({"lines": crops_lines} if "curves" in sysm else {})})
        record.append({
            "system": n, "page": pi, "on_page": si, "page_file": os.path.abspath(page),
            "source": sysm.get("source", "found"),
            **({"homr_bars": sysm["homr_bars"], "homr_system": sysm["homr_system"]} if "homr_bars" in sysm else {}),
            "staves": len(sysm["staves"]), "clefs": clefs,
            "lines": [[round(float(y), 1) for y in s] for s in
                      (sysm["lines"] if "lines" in sysm else staves_lines(page, sysm["staves"]))],
            "bars": [bar, bar + count - 1], "crops": crops,
        })
        print(f"system {n}: page {pi} system {si}, {len(sysm['staves'])} staves ({clefs}), bars {bar}-{bar + count - 1}")
        bar += count
    with open(os.path.join(out_dir, "systems.json"), "w") as f:
        json.dump(record, f, indent=1)
    print(f"{len(record)} systems, bars {first_bar}-{bar - 1}: {out_dir}/systems.json")
    return record


def layout(paths):
    for src in paths:
        gray = np.array(Image.open(src).convert("L"))
        ink = gray < 128
        print(src)
        for s in staves_of(gray):
            t, b = int(s[0]), int(s[4])
            col = ink[t : b + 1, :].sum(0)
            xs = np.where(col >= (b - t + 1) * 0.97)[0]
            bars = []
            for x in xs:
                if bars and x - bars[-1][-1] <= 6:
                    bars[-1].append(x)
                else:
                    bars.append([x])
            print(f"  staff {t}-{b}: barlines {[int(sum(g) / len(g)) for g in bars]}")


def crop(src, x0, x1, y0, y1, clefs, out, scale=1.0, staves=None, clefs_end=None):
    im = Image.open(src).convert("RGB")
    if staves is None:
        staves = [s for s in staves_of(np.array(im.convert("L"))) if y0 <= s[0] and s[4] <= y1]
    if len(staves) != len(clefs):
        sys.exit(f"found {len(staves)} staves between y {y0} and {y1}, CLEFS names {len(clefs)}")
    gutter = 46
    part = im.crop((x0, y0, x1, y1))
    w, h = part.size
    canvas = Image.new("RGB", (w + 2 * gutter, h), "white")
    canvas.paste(part, (gutter, 0))
    d = ImageDraw.Draw(canvas, "RGBA")
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 12)
    except OSError:
        font = ImageFont.load_default()
    mids = [(staves[i][4] + staves[i + 1][0]) / 2 for i in range(len(staves) - 1)]
    ends = clefs_end or clefs
    for i, (s, c) in enumerate(zip(staves, clefs)):
        c_end = ends[i]
        half = (s[4] - s[0]) / 8
        lo = mids[i] if i < len(mids) else y1
        hi = mids[i - 1] if i > 0 else y0
        for k in range(-12, 22):
            y = s[4] - k * half
            if not (hi <= y <= lo):
                continue
            idx = BOTTOM[c] + k
            name = f"{STEPS[idx % 7]}{idx // 7}"
            idx_end = BOTTOM[c_end] + k
            name_end = f"{STEPS[idx_end % 7]}{idx_end // 7}"
            line = k % 2 == 0
            if line and (k < 0 or k > 8):
                d.line([(gutter, y - y0), (gutter + w, y - y0)], fill=(255, 0, 0, 70), width=1)
            colour = (200, 0, 0) if line else (0, 80, 220)
            dx = 2 if line else 24
            d.text((dx, y - y0 - 7), name, fill=colour, font=font)
            # the right margin names the lines for the clef in force at the
            # bar's end, where a clef changes within it
            d.text((gutter + w + dx, y - y0 - 7), name_end, fill=colour, font=font)
    if scale != 1.0:
        canvas = canvas.resize((int(canvas.width * scale), int(canvas.height * scale)), Image.LANCZOS)
    canvas.save(out)
    print(out, [(round(s[0]), round(s[4])) for s in staves])


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "bars":
        a = sys.argv[2:]
        opts = {}
        for flag in ("--from", "--to", "--first-bar", "--per-crop", "--scale", "--clefs", "--omr", "--homr", "--system-bars"):
            if flag in a:
                i = a.index(flag)
                opts[flag] = a[i + 1]
                del a[i : i + 2]
        bars(a[0], a[1:], opts.get("--from"), opts.get("--to"), int(opts.get("--first-bar", 1)),
             int(opts.get("--per-crop", 1)), float(opts.get("--scale", 1.4)), opts.get("--clefs"),
             opts.get("--omr"), opts.get("--homr"),
             # --system-bars 5=4,7=3: a person's count of a system's bars, by its number among homr's systems
             {int(k): int(v) for k, v in (x.split("=") for x in opts.get("--system-bars", "").split(",") if x)})
    elif len(sys.argv) >= 3 and sys.argv[1] == "layout":
        layout(sys.argv[2:])
    elif len(sys.argv) in (9, 10) and sys.argv[1] == "crop":
        a = sys.argv[2:]
        crop(a[0], *map(int, a[1:5]), a[5], a[6], float(a[7]) if len(a) > 7 else 1.0)
    else:
        sys.exit(__doc__)
