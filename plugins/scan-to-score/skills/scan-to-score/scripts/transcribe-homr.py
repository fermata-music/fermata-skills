#!/usr/bin/env python3
"""homr, the open music reader, in the pipeline (docs/omr-model.md, "Phase
0"): a second reading of the notes at no model cost, for the doubt page,
for a draft, and for the bars a paid reader need not read.

  transcribe-homr.py pages OUT_DIR PAGE.png [PAGE.png ...] [--homr BIN]
  transcribe-homr.py run WORK HEADER.fmn OUT.musicxml [--homr BIN] [--miscounted drop|keep]
  transcribe-homr.py draft HOMR.musicxml HEADER.fmn OUT.fmn [--words DRAFT.fmn]
  transcribe-homr.py trust WORK HEADER.fmn HOMR.musicxml OUT.json [--omr BOOK.omr] [--audiveris A.musicxml]

homr (https://github.com/liebharc/homr, AGPL-3.0) is installed beside the
repository like Audiveris, never vendored: `pip install homr` in a venv of
its own, its command at $HOMR or given with --homr. It reads a page in
about 17 s on four CPU cores, notes only, no words.

pages   reads the pages into OUT_DIR (p-N.musicxml, and p-N.txt, the staff
        boxes homr found) before any layout exists: what
        `transcribe-guide.py bars --homr OUT_DIR` finds the systems and
        bars from on a machine without Audiveris. With OUT_DIR the
        WORK/homr of the `run` that follows, no page is read twice.
run     reads every page WORK's systems.json names (what `transcribe-guide.py
        bars` wrote) into WORK/homr/, and folds the pages into one score
        with the header's parts: homr's parts taken by their staves (a
        one-staff part the header's one-staff part, in order), each page's
        bars numbered from the page's first bar in systems.json. That is
        the layout agreed two ways: a page on which homr counts other bars
        than the crops (Audiveris's count) is said, and by default left
        out (--miscounted keep numbers its bars from the page's first all
        the same, as the bench's first trial did). OUT.layout.json keeps
        the counts.
draft   homr's reading as a draft for transcribe-read.py --draft
        (transcribe-xml2fmn.py), with the words of another draft
        (Audiveris's) under the voice where --words gives one, since homr
        reads none.
trust   the bars of homr's reading nothing here speaks against, for a
        reader that reads only the rest: a bar is trusted when its page's
        count agreed, every pitch homr wrote has a notehead at its line or
        space (transcribe-verify.py's check, with --omr Audiveris's heads
        too), every staff has notes or rests filling it, and, with
        --audiveris, where Audiveris has the same onsets in the bar.
        OUT.json: {"trusted": [bars], "why_not": {bar: [reasons]}}. How
        often a trusted bar is right is a thing to measure on the bench
        (transcribe-agree.py), not assumed.
"""
import argparse
import collections
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def pages_of(work):
    """[(page number, png, first bar, last bar)] in order."""
    pages = collections.OrderedDict()
    for s in json.load(open(os.path.join(work, "systems.json"))):
        p = pages.setdefault(s["page"], [s["page_file"], s["bars"][0], s["bars"][1]])
        p[2] = s["bars"][1]
    return [(n, f, a, b) for n, (f, a, b) in pages.items()]


def staves_of(part):
    return max([int(t.text) for t in part.iter("staves")] or [1])


def fold(work, header, page_xml, miscounted="drop"):
    """One score of the header's parts from homr's per-page scores
    ({page: path}); the score's root and the layout's record."""
    x2f = module("transcribe_xml2fmn", "transcribe-xml2fmn.py")
    wanted = x2f.header_parts(header)  # [(id, staves)]
    root = ET.Element("score-partwise", version="4.0")
    plist = ET.SubElement(root, "part-list")
    parts = []
    for k, (pid, _) in enumerate(wanted, 1):
        ET.SubElement(ET.SubElement(plist, "score-part", id=f"P{k}"), "part-name").text = pid
        parts.append(ET.SubElement(root, "part", id=f"P{k}"))
    layout = {"pages": []}
    for n, _png, a, b in pages_of(work):
        want = b - a + 1
        entry = {"page": n, "bars": [a, b], "crops": want, "homr": None, "kept": False}
        layout["pages"].append(entry)
        path = page_xml.get(n)
        if not path or not os.path.exists(path):
            entry["note"] = "homr wrote no score for this page"
            continue
        src = x2f.load(path).findall("part")
        by_staves = collections.defaultdict(list)
        for p in src:
            by_staves[staves_of(p)].append(p)
        taken = collections.Counter()
        chosen = []
        for _, nst in wanted:
            pool = by_staves.get(nst, [])
            chosen.append(pool[taken[nst]] if taken[nst] < len(pool) else None)
            taken[nst] += 1
        counts = [len(p.findall("measure")) if p is not None else 0 for p in chosen]
        entry["homr"] = counts
        if any(p is None for p in chosen):
            entry["note"] = f"homr found parts of {sorted(staves_of(p) for p in src)} staves, the header wants {[s for _, s in wanted]}"
        agreed = all(c == want for c in counts)
        if not agreed:
            entry.setdefault("note", f"homr counts {counts} bars, the crops {want}")
            if miscounted == "drop":
                continue
        entry["kept"] = True
        entry["agreed"] = agreed
        for part, p in zip(parts, chosen):
            ms = p.findall("measure") if p is not None else []
            for k in range(max(len(ms), want)):
                m = ms[k] if k < len(ms) else ET.Element("measure")
                # a bar past the page's count is numbered '<last>+k': an extra bar, never the next page's
                m.set("number", str(a + k) if a + k <= b else f"{b}+{a + k - b}")
                part.append(m)
    return root, layout


def homr_command(given):
    homr = given or os.environ.get("HOMR") or shutil.which("homr")
    if not homr:
        sys.exit("homr is not installed: pip install homr in a venv of its own, and give its command with --homr or $HOMR")
    return homr


def read_page(homr, png, out_dir, n):
    """homr on one page, into OUT_DIR as p-N.png, .musicxml, .txt (its staff boxes) and .log; True if it read."""
    local = os.path.join(out_dir, f"p-{n}.png")
    xml = os.path.join(out_dir, f"p-{n}.musicxml")
    if os.path.exists(xml) and os.path.getmtime(xml) >= os.path.getmtime(png):
        return True
    shutil.copyfile(png, local)
    r = subprocess.run([homr, "--no-title", "--write-staff-positions", local], capture_output=True, text=True)
    with open(os.path.join(out_dir, f"p-{n}.log"), "w") as f:
        f.write(r.stdout + r.stderr)
    if r.returncode != 0 or not os.path.exists(xml):
        print(f"page {n}: homr failed ({(r.stderr or r.stdout).strip()[-200:]})", file=sys.stderr)
        return False
    return True


def pages(a):
    homr = homr_command(a.homr)
    os.makedirs(a.out_dir, exist_ok=True)
    read = sum(read_page(homr, png, a.out_dir, n) for n, png in enumerate(a.pages, 1))
    print(f"{a.out_dir}: homr read {read} of {len(a.pages)} pages")


def run(a):
    homr = homr_command(a.homr)
    header = open(a.header, encoding="utf-8").read()
    out_dir = os.path.join(a.work, "homr")
    os.makedirs(out_dir, exist_ok=True)
    page_xml = {}
    for n, png, _, _ in pages_of(a.work):
        page_xml[n] = os.path.join(out_dir, f"p-{n}.musicxml")
        read_page(homr, png, out_dir, n)
    root, layout = fold(a.work, header, page_xml, a.miscounted)
    ET.ElementTree(root).write(a.out, encoding="utf-8", xml_declaration=True)
    json.dump(layout, open(os.path.splitext(a.out)[0] + ".layout.json", "w"), indent=1)
    for p in layout["pages"]:
        state = "agrees with the crops" if p.get("agreed") else p.get("note", "")
        print(f"page {p['page']} (bars {p['bars'][0]}-{p['bars'][1]}): homr {p['homr']}, crops {p['crops']}; "
              f"{state}{'' if p['kept'] else '; LEFT OUT'}")
    kept = sum(1 for p in layout["pages"] if p["kept"])
    print(f"{a.out}: {kept} of {len(layout['pages'])} pages")


def draft(a):
    reader = module("transcribe_read", "transcribe-read.py")
    tmp = a.out + ".homr.tmp"
    r = subprocess.run([sys.executable, os.path.join(HERE, "transcribe-xml2fmn.py"), a.homr_xml, a.header, tmp],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"no draft: {(r.stderr or r.stdout).strip()[-300:]}")
    text = open(tmp, encoding="utf-8").read()
    os.remove(tmp)
    # an extra bar of a miscounted page ('13+1') is no bar of the piece: left out, not read as bar 13
    text = re.sub(r"(?ms)^bar \d+\+\d+.*?(?=^bar |\Z)", "", text)
    if a.words:
        words = reader.bars_of(open(a.words, encoding="utf-8").read())
        mine = reader.bars_of(text)
        head = text[:text.index(mine[min(mine)])] if mine else text
        out = [head.rstrip()]
        for b in sorted(set(mine) | set(words)):
            bar = mine.get(b) or f"bar {b}"
            theirs = [l for l in words.get(b, "").splitlines() if re.match(r"\s*\S+\s+lyrics\d*:", l)]
            lines = []
            for l in bar.splitlines():
                if re.match(r"\s*\S+\s+lyrics\d*:", l):
                    continue  # homr reads no words
                lines.append(l)
                # the words go under their part's first line
                m = re.match(r"\s*(\S+?):", l)
                if m:
                    for t in [t for t in theirs if t.split()[0] == m.group(1)]:
                        lines.append(t)
                        theirs.remove(t)
            out.append("\n".join(lines + theirs))
        text = "\n\n".join(out) + "\n"
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"{a.out}: {len(reader.bars_of(text))} bars" + (", words from " + a.words if a.words else ""))


def onsets(path):
    """{(bar, part): frozenset of onsets} of a reading's sounding notes."""
    agree = module("transcribe_agree", "transcribe-agree.py")
    notes, _ = agree.ev.read(agree.ev.musicxml_of(path))
    out = collections.defaultdict(set)
    for (bar, pid, _staff), cnt in notes.items():
        for k in cnt:
            if k[-1] != "g":
                out[(bar, pid)].add(k[0])
    return {k: frozenset(v) for k, v in out.items()}


def bar_fill(path):
    """{bar: [reasons]} for bars a staff's notes and rests do not cover from
    start to end, by the time signature in force: a staff with nothing, a
    hole, too much. A pickup is flagged too, which only costs it its trust."""
    from fractions import Fraction
    x2f = module("transcribe_xml2fmn", "transcribe-xml2fmn.py")
    bad = collections.defaultdict(list)
    for part in x2f.load(path).findall("part"):
        divisions, beats, nstaves = 1, None, staves_of(part)
        for m in part.findall("measure"):
            at, spans = Fraction(0), collections.defaultdict(list)
            for el in m:
                if el.tag == "attributes":
                    if el.find("divisions") is not None:
                        divisions = int(el.find("divisions").text)
                    t = el.find("time")
                    if t is not None and t.find("beats") is not None:
                        try:
                            beats = Fraction(int(t.find("beats").text) * 4, int(t.find("beat-type").text))
                        except ValueError:
                            beats = None
                elif el.tag == "note":
                    if el.find("grace") is not None or el.find("chord") is not None:
                        continue
                    d = Fraction(int(el.findtext("duration") or 0), divisions)
                    spans[el.findtext("staff") or "1"].append((at, at + d))
                    at += d
                elif el.tag == "backup":
                    at -= Fraction(int(el.findtext("duration") or 0), divisions)
                elif el.tag == "forward":
                    at += Fraction(int(el.findtext("duration") or 0), divisions)
            number = m.get("number")
            if beats is None:
                bad[number].append(f"{part.get('id')}: no time signature known here")
                continue
            for st in (str(k) for k in range(1, nstaves + 1)):
                reach, hole = Fraction(0), False
                for lo, hi in sorted(spans.get(st, [])):
                    hole = hole or lo > reach
                    reach = max(reach, hi)
                if hole or reach != beats:
                    what = "has a hole" if hole and reach == beats else f"holds {reach} quarters of {beats}"
                    bad[number].append(f"{part.get('id')} staff {st} {what}")
    return bad


def trust(a):
    layout_file = os.path.splitext(a.homr_xml)[0] + ".layout.json"
    why = collections.defaultdict(list)
    bars = []
    for n, _png, lo, hi in pages_of(a.work):
        bars += [str(b) for b in range(lo, hi + 1)]
    if os.path.exists(layout_file):
        for p in json.load(open(layout_file))["pages"]:
            if not p.get("agreed"):
                for b in range(p["bars"][0], p["bars"][1] + 1):
                    why[str(b)].append(f"page {p['page']}: homr's bar count is not the crops'")
    else:
        print(f"no {layout_file}: the pages' bar counts are not checked", file=sys.stderr)
    verify = module("transcribe_verify", "transcribe-verify.py")
    flags, _, _ = verify.check(a.work, a.homr_xml, a.omr)
    for f in flags:
        why[str(f["bar"])].append(f"no notehead at {' '.join(f['missing'])} on staff {f['staff'] + 1}")
    for b, reasons in bar_fill(a.homr_xml).items():
        why[b] += reasons
    mine = onsets(a.homr_xml)
    have = {k[0] for k in mine}
    for b in bars:
        if b not in have:
            why[b].append("homr has no notes here")
    if a.audiveris:
        theirs = onsets(a.audiveris)
        for k in sorted(set(mine) | set(theirs)):
            if mine.get(k, frozenset()) != theirs.get(k, frozenset()):
                why[k[0]].append(f"Audiveris has other onsets in {k[1]}")
    trusted = [b for b in bars if not why.get(b)]
    json.dump({"trusted": trusted, "why_not": {b: why[b] for b in bars if why.get(b)}}, open(a.out, "w"), indent=1)
    print(f"{a.out}: {len(trusted)} of {len(bars)} bars trusted")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pages")
    p.add_argument("out_dir")
    p.add_argument("pages", nargs="+")
    p.add_argument("--homr")
    p = sub.add_parser("run")
    p.add_argument("work")
    p.add_argument("header")
    p.add_argument("out")
    p.add_argument("--homr")
    p.add_argument("--miscounted", choices=["drop", "keep"], default="drop")
    p = sub.add_parser("draft")
    p.add_argument("homr_xml")
    p.add_argument("header")
    p.add_argument("out")
    p.add_argument("--words")
    p = sub.add_parser("trust")
    p.add_argument("work")
    p.add_argument("header")
    p.add_argument("homr_xml")
    p.add_argument("out")
    p.add_argument("--omr")
    p.add_argument("--audiveris")
    a = ap.parse_args()
    {"pages": pages, "run": run, "draft": draft, "trust": trust}[a.cmd](a)


if __name__ == "__main__":
    main()
