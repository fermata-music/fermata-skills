#!/usr/bin/env python3
"""How far a transcription is from a checked one (docs/transcribing.md,
"Reading by the API"): the eval for a reader, a model or an effort.

  transcribe-eval.py CHECKED.fmn|.musicxml CANDIDATE.fmn|.musicxml [--bars] [--json OUT]
                      [--skip BAR:PART,...] [--respell BAR:OLD=NEW,...]

Both are compiled (an .fmn through the skill's `fmn`) and read as
notes: per bar and staff, every sounding note as (onset, pitch, duration) in
quarter notes, chords as their notes, rests left out; and per part the
sung syllables as (bar, onset, text), an apostrophe one character whatever
its typography. It prints the share of notes the
candidate has right (recall against the checked), the share of its notes
that are right (precision), the notes with the right place but the wrong
pitch, the bars whose every staff is right, and the syllables right; with
--bars, every bar that differs and how. Spelling is compared as written
(an E sharp is not an F). Marks (slurs, dynamics, words) are not scored.
"Sounds" is a third count of the notes, by pitch and onset alone, a
double-stemmed note once; like the others it is the share of the checked
score's that the candidate has, so notes too many do not lower it.

--skip BAR:PART,... leaves units (a bar of a part, its notes and its
words) out of both sides, where the checked score is known not to be the
print; --respell BAR:OLD=NEW,... spells a word of the checked score as the
print does. One that matches nothing is said on stderr.
"""
import argparse
import collections
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))


def musicxml_of(path):
    if path.endswith(".musicxml") or path.endswith(".xml"):
        return open(path, encoding="utf-8").read()
    spec = importlib.util.spec_from_file_location("transcribe_read", os.path.join(HERE, "transcribe-read.py"))
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    cmd = reader.compiler()
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "x.musicxml")
        r = subprocess.run(cmd + ["transcribe", os.path.abspath(path), "--out", out],
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(f"{path} does not compile:\n{r.stderr.strip()}")
        return open(out, encoding="utf-8").read()


def bar_key(b):
    """Bars in order: by number where the number is one (a pickup's 0
    first), else as written after them."""
    try:
        return (0, int(b), "")
    except ValueError:
        return (1, 0, b)


def read(xml, ties=False):
    """notes[(bar, part, staff)] = Counter of (onset, step, alter, octave, dur);
    words[part] = list of (bar, onset, text)"""
    root = ET.fromstring(xml.split("?>", 1)[-1] if xml.startswith("<?xml") else xml)
    notes = collections.defaultdict(collections.Counter)
    words = collections.defaultdict(list)
    for part in root.iter("part"):
        pid = part.get("id")
        divisions = 1
        for measure in part.iter("measure"):
            bar = measure.get("number")
            pos = Fraction(0)
            last_onset = Fraction(0)
            for el in measure:
                if el.tag == "attributes":
                    d = el.find("divisions")
                    if d is not None:
                        divisions = int(d.text)
                elif el.tag == "backup":
                    pos -= Fraction(int(el.find("duration").text), divisions)
                elif el.tag == "forward":
                    pos += Fraction(int(el.find("duration").text), divisions)
                elif el.tag == "note":
                    grace = el.find("grace") is not None
                    chord = el.find("chord") is not None
                    dur_el = el.find("duration")
                    dur = Fraction(int(dur_el.text), divisions) if dur_el is not None else Fraction(0)
                    onset = last_onset if chord else pos
                    if grace and not chord:
                        last_onset = pos
                    staff = el.findtext("staff", "1")
                    pitch = el.find("pitch")
                    if pitch is not None:
                        key = (str(onset), pitch.findtext("step"), int(pitch.findtext("alter", "0")),
                               int(pitch.findtext("octave")), "g" if grace else str(dur))
                        if ties:
                            key += (tuple(sorted(t.get("type") for t in el.findall("tie"))),)
                        notes[(bar, pid, staff)][key] += 1
                    for ly in el.findall("lyric"):
                        # an apostrophe is one whatever its typography (’ ʼ ')
                        text = "‿".join(t.text or "" for t in ly.findall("text")).replace("\u2019", "'").replace("\u02bc", "'")
                        if text:
                            words[pid].append((bar, str(onset), text))
                    if not chord and not grace:
                        last_onset = pos
                        pos += dur
    return notes, words


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("checked")
    ap.add_argument("candidate")
    ap.add_argument("--bars", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--skip", default="", help="BAR:PART,... units left out of both sides: where the checked "
                                               "score is known not to be the print, or the print reads two ways")
    ap.add_argument("--respell", default="", help="BAR:OLD=NEW,... a word of the checked score as the print "
                                                  "spells it (a key that modernises: 10:mut=muth)")
    a = ap.parse_args()
    n_ref, w_ref = read(musicxml_of(a.checked))
    n_can, w_can = read(musicxml_of(a.candidate))
    skip = {tuple(s.split(":")) for s in a.skip.split(",") if s}
    known = {(k[0], k[1]) for k in n_ref} | {(x[0], pid) for pid in w_ref for x in w_ref[pid]}
    for unit in sorted(skip - known):
        # a typo, or a key renumbered: the old scoring would come back unnoticed
        print(f"--skip {':'.join(unit)}: the checked score has no such bar of a part", file=sys.stderr)
    for n in (n_ref, n_can):
        for k in [k for k in n if (k[0], k[1]) in skip]:
            del n[k]
    for w in (w_ref, w_can):
        for pid in w:
            w[pid] = [x for x in w[pid] if (x[0], pid) not in skip]
    strip = lambda t: "".join(ch for ch in t.lower() if ch.isalpha())
    respell = {}
    for s in a.respell.split(","):
        if s:
            bar, pair = s.split(":", 1)
            old, new = pair.split("=", 1)
            respell[(bar, strip(old))] = new
    used = set()

    def respelt(b, t):
        # the letters alone are respelt, in every part and verse of the bar; the capital and the
        # punctuation around them stay
        m = re.search(r"[^\W\d_]+", t)
        if not m or strip(t) != strip(m.group()) or (b, strip(t)) not in respell:
            return t
        used.add((b, strip(m.group())))
        new = respell[(b, strip(m.group()))]
        if m.group()[0].isupper():
            new = new[0].upper() + new[1:]
        return t[:m.start()] + new + t[m.end():]

    for pid in w_ref:
        w_ref[pid] = [(b, on, respelt(b, t)) for b, on, t in w_ref[pid]]
    for bar, old in sorted(set(respell) - used):
        print(f"--respell {bar}:{old}: the checked score has no such word in that bar", file=sys.stderr)

    keys = sorted(set(n_ref) | set(n_can), key=lambda k: (bar_key(k[0]), k[1], k[2]))
    ref_total = sum(sum(c.values()) for c in n_ref.values())
    can_total = sum(sum(c.values()) for c in n_can.values())
    right = 0
    wrong_pitch = 0
    bad_bars = collections.defaultdict(list)
    for k in keys:
        r, c = n_ref.get(k, collections.Counter()), n_can.get(k, collections.Counter())
        common = r & c
        right += sum(common.values())
        missing, extra = r - common, c - common
        # a note in the right place and of the right length, spelt otherwise
        by_place = collections.Counter((m[0], m[4]) for m in missing.elements())
        for e in extra.elements():
            if by_place[(e[0], e[4])] > 0:
                by_place[(e[0], e[4])] -= 1
                wrong_pitch += 1
        if missing or extra:
            def show(cnt):
                return " ".join(f"{s}{'#' * al if al > 0 else 'b' * -al}{o}@{on}/{d}" for (on, s, al, o, d) in sorted(cnt.elements()))
            bad_bars[k[0]].append(f"{k[1]} staff {k[2]}: missing {show(missing) or '-'}; extra {show(extra) or '-'}")
    bars_all = {k[0] for k in keys}

    # as heard: a part's notes in the bar, whichever of its staves holds them
    # (a piano note the key writes for the other hand is the same sound)
    def by_part(n):
        out = collections.defaultdict(collections.Counter)
        for (bar, pid, _staff), cnt in n.items():
            out[(bar, pid)] += cnt
        return out
    p_ref, p_can = by_part(n_ref), by_part(n_can)
    right_heard = sum(sum((p_ref[k] & p_can.get(k, collections.Counter())).values()) for k in p_ref)
    # by pitch and onset alone: a note sounding at its moment, however long it is written and however
    # many stems it has (a double-stemmed note is one sound; editions and readers write it once or twice)
    sound = lambda cnt: {(on, s, al, o) for (on, s, al, o, d) in cnt if d != "g"}
    sounds_ref = sum(len(sound(c)) for c in p_ref.values())
    sounds_right = sum(len(sound(p_ref[k]) & sound(p_can.get(k, collections.Counter()))) for k in p_ref)

    def letters(t):
        return "".join(ch for ch in t.lower() if ch.isalpha() or ch == "‿")

    w_letters = 0
    for pid in w_ref:
        cand = collections.Counter((b, on, letters(t)) for b, on, t in w_can.get(pid, []))
        for b, on, t in w_ref[pid]:
            if cand[(b, on, letters(t))] > 0:
                cand[(b, on, letters(t))] -= 1
                w_letters += 1
    w_right = 0
    w_total = sum(len(v) for v in w_ref.values())
    for pid in sorted(set(w_ref) | set(w_can)):
        cand = collections.Counter(w_can.get(pid, []))
        for item in w_ref.get(pid, []):
            if cand[item] > 0:
                cand[item] -= 1
                w_right += 1
            else:
                bad_bars[item[0]].append(f"{pid} words: '{item[2]}' at {item[1]} missing")
        for item in cand.elements():
            bad_bars[item[0]].append(f"{pid} words: '{item[2]}' at {item[1]} extra")
        bars_all |= {item[0] for item in w_ref.get(pid, [])} | {item[0] for item in w_can.get(pid, [])}

    result = {
        "notes_checked": ref_total,
        "notes_candidate": can_total,
        "recall": right / ref_total if ref_total else 1.0,
        "recall_heard": right_heard / ref_total if ref_total else 1.0,
        "precision": right / can_total if can_total else 1.0,
        "sounds": sounds_ref,
        "sounds_right": sounds_right,
        "wrong_pitch": wrong_pitch,
        "bars": len(bars_all),
        "syllables_candidate": sum(len(v) for v in w_can.values()),
        "bars_right": len(bars_all) - len(bad_bars),
        "syllables": w_total,
        "syllables_right": w_right,
        "syllables_letters_right": w_letters,
    }
    print(f"notes: {right} of {ref_total} right ({100 * result['recall']:.1f}%), "
          f"{can_total - right} of the candidate's {can_total} wrong ({100 * (1 - result['precision']):.1f}%), "
          f"{wrong_pitch} in the right place with the wrong pitch; "
          f"{right_heard} ({100 * result['recall_heard']:.1f}%) as heard, whichever staff of the part")
    print(f"sounds (pitch and onset alone, a doubled stem once): {sounds_right} of {sounds_ref} "
          f"({100 * sounds_right / max(1, sounds_ref):.1f}%)")
    print(f"bars: {result['bars_right']} of {result['bars']} right in every staff and every word")
    print(f"syllables: {w_right} of {w_total} right ({w_letters} by their letters alone)")
    if a.bars:
        for b in sorted(bad_bars, key=bar_key):
            for line in bad_bars[b]:
                print(f"  bar {b}: {line}")
    if a.json:
        result["bad_bars"] = bad_bars
        with open(a.json, "w") as f:
            json.dump(result, f, indent=1)


if __name__ == "__main__":
    main()
