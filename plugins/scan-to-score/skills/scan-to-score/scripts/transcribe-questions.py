#!/usr/bin/env python3
"""The few questions worth a person's minute, from a reading and a second
reader that works otherwise (docs/scan-import.md, "The questions").

  transcribe-questions.py WORK READING.fmn HOMR.musicxml OUT_DIR
                          [--checked SCORE.musicxml] [--max N]

WORK is what `transcribe-guide.py bars` wrote (systems.json: where every bar
is on the pages), READING.fmn the reading to be checked, HOMR.musicxml
homr's reading with the same bar numbers (transcribe-homr.py run). No model
is asked. A question is about one thing in the print, never "is this bar
right": it shows the bar cut from the scan with the place marked and offers
the answers the two readers gave. OUT_DIR gets questions.json, a picture a
question (qNN.png) and index.html, a page to answer them on, whose "Save
answers" button downloads answers.json.

What is asked, each kind measured on the fair set (docs/omr-model.md):

  key         homr read another key signature than the reading's header on
              some system: one question for the piece. homr's notes are then
              taken in the reading's key before anything else is compared,
              or every note the key touches would be a question (a natural
              homr truly read where its own key had a flat is lost by this).
  bars        a system whose barlines were not plain in the picture (the
              layout's `homr-unsure`): its count, which the numbering of
              every later bar hangs on.
  accidental  a notehead both readers have, with another accidental:
              "is there a natural in front of this note?"
  when        a notehead both readers have on the same line, at different
              moments of the bar: which notes it stands in line with.
  note        one or two noteheads of a bar that only one reader has.
              (Where the readers differ by more, homr has lost the bar and
              says nothing: no question.)
  grace       a small note only one reader has, or one written at a bar's
              very start or end, where the barline it belongs before or
              after is the question.

--checked is for measuring: a score known to be right, against which the
reading's wrong bars are counted as asked about or missed.
"""
import argparse
import collections
import html
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from fractions import Fraction

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SHARPS = "FCGDAEB"
STEPS = "CDEFGAB"
BOTTOM = {"G2": 30, "F4": 18, "C1": 28, "C3": 24, "C4": 22}  # the bottom line's diatonic index, C0 = 0
SIGN = {-2: "double flat", -1: "flat", 0: "natural", 1: "sharp", 2: "double sharp"}
RED, BLUE = (220, 30, 30), (30, 90, 220)


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def key_alter(fifths, step):
    if fifths > 0:
        return 1 if step in SHARPS[:fifths] else 0
    if fifths < 0:
        return -1 if step in SHARPS[::-1][:-fifths] else 0
    return 0


def key_words(fifths):
    return "no sharps or flats" if fifths == 0 else f"{abs(fifths)} {'sharp' if fifths > 0 else 'flat'}{'s' if abs(fifths) > 1 else ''}"


def attributes(root):
    """Per (bar, part): the key in force; per (bar, part, staff): the clef at the bar's start."""
    keys, clefs = {}, {}
    for part in root.iter("part"):
        pid, fifths, now = part.get("id"), 0, {}
        for m in part.iter("measure"):
            started = False
            for el in m:
                if el.tag == "attributes":
                    k = el.find("key/fifths")
                    if k is not None and not started:
                        fifths = int(k.text)
                    for c in el.findall("clef"):
                        if not started:
                            now[c.get("number", "1")] = (c.findtext("sign") or "G") + (c.findtext("line") or "2")
                elif el.tag in ("note", "backup", "forward"):
                    started = True
            keys[(m.get("number"), pid)] = fifths
            for st, v in now.items():
                clefs[(m.get("number"), pid, st)] = v
    return keys, clefs


def notes_of(root):
    """{(bar, part): [(onset, step, alter, octave, length or "g", staff)]}, and each bar's length as sounded."""
    out = collections.defaultdict(list)
    ends = collections.defaultdict(Fraction)
    for part in root.iter("part"):
        pid, divisions = part.get("id"), 1
        for m in part.iter("measure"):
            bar, pos, last = m.get("number"), Fraction(0), Fraction(0)
            for el in m:
                if el.tag == "attributes" and el.find("divisions") is not None:
                    divisions = int(el.findtext("divisions"))
                elif el.tag == "backup":
                    pos -= Fraction(int(el.findtext("duration")), divisions)
                elif el.tag == "forward":
                    pos += Fraction(int(el.findtext("duration")), divisions)
                elif el.tag == "note":
                    grace, chord = el.find("grace") is not None, el.find("chord") is not None
                    dur = Fraction(int(el.findtext("duration", "0")), divisions)
                    onset = last if chord else pos
                    p = el.find("pitch")
                    if p is not None:
                        out[(bar, pid)].append((onset, p.findtext("step"), int(p.findtext("alter", "0")),
                                                int(p.findtext("octave")), "g" if grace else dur,
                                                el.findtext("staff", "1")))
                    if not chord:
                        last = pos
                        if not grace:
                            pos += dur
                    ends[(bar, pid)] = max(ends[(bar, pid)], pos)
    return out, ends


def beat(onset):
    """Where in the bar, in quarters from its start, as a person says it."""
    q = onset + 1
    whole, part = q.numerator // q.denominator, q - q.numerator // q.denominator
    return f"quarter {whole}" if part == 0 else f"quarter {whole} and {part}"


def name(step, alter, octave):
    return f"{step}{'♭' * -alter if alter < 0 else '♯' * alter}{octave}"


def where_on_staff(step, octave, clef):
    """The line or space a pitch sits on, as seen: 'the 2nd line from the bottom'."""
    k = STEPS.index(step) + 7 * octave - BOTTOM.get(clef, 30)
    nth = lambda n: f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'}"
    if 0 <= k <= 8:
        return f"the {nth(k // 2 + 1)} {'line' if k % 2 == 0 else 'space'} from the bottom"
    if k < 0:
        return "just below the staff" if k == -1 else f"{nth((-k) // 2)} ledger line below the staff" if k % 2 == 0 \
            else f"under the {nth((-k) // 2)} ledger line below the staff"
    return "just above the staff" if k == 9 else f"{nth((k - 8) // 2)} ledger line above the staff" if k % 2 == 0 \
        else f"over the {nth((k - 8) // 2)} ledger line above the staff"


def swapped(notes, gone, come):
    """A bar's notes with some taken away and some put in: the target of an answer."""
    out = list(notes)
    for g in gone:
        out.remove(g)
    return out + list(come)


PITCH = re.compile(r"(?<![A-Za-z\\:\"])([a-g])(ss|ff|s|f|n)?(\d)(?!\d)")
ALTER = {"ss": 2, "s": 1, "": 0, "n": 0, "f": -1, "ff": -2}
SPELL = {2: "ss", 1: "s", 0: "", -1: "f", -2: "ff"}


def spell(step, alter, octave):
    return f"{step.lower()}{SPELL[alter]}{octave}"


def same_notes(got, want):
    """Whether a bar's notes are the target's; a target note of length None takes any length."""
    got = collections.Counter(got)
    loose = []
    for w in want:
        if w[4] is None:
            loose.append(w)
        elif got[w] > 0:
            got[w] -= 1
        else:
            return False
    for w in loose:
        hit = next((g for g, c in got.items() if c > 0 and g[:4] == w[:4]), None)
        if hit is None:
            return False
        got[hit] -= 1
    return not any(got.values())


def music_lines(bar_text, name):
    """(index, line) of the part's lines of music in a bar: `P.1:`, `P.1/2:`, `V:`, never its words."""
    out = []
    for i, line in enumerate(bar_text.splitlines()):
        if re.match(rf"\s*{re.escape(name)}(\.\d+)?(/\d+)?:", line):
            out.append((i, line))
    return out


def tokens(line):
    """The pitches written on a line, each (start, end, step, alter, octave, chord span or None); words in quotes are skipped."""
    head = line.index(":") + 1
    quoted = [m.span() for m in re.finditer(r'"[^"]*"', line)]
    chords = [m.span() for m in re.finditer(r"<[^<>]*>", line)]
    out = []
    for m in PITCH.finditer(line, head):
        if any(a <= m.start() < b for a, b in quoted):
            continue
        chord = next(((a, b) for a, b in chords if a < m.start() < b), None)
        out.append((m.start(), m.end(), m.group(1).upper(), ALTER[m.group(2) or ""], int(m.group(3)), chord))
    return out


def edits(bar_text, name, op):
    """Every way one step of a change can be written into the bar: the bar's text after each."""
    lines = bar_text.splitlines()
    out = []
    for i, line in music_lines(bar_text, name):
        put = lambda new: out.append("\n".join(lines[:i] + [new] + lines[i + 1:]))
        toks = tokens(line)
        if op[0] in ("respell", "remove"):
            for s, e, step, alter, octave, chord in toks:
                if (step, alter, octave) != op[1]:
                    continue
                if op[0] == "respell":
                    put(line[:s] + spell(*op[2]) + line[e:])
                elif chord:
                    inside = line[chord[0] + 1:chord[1] - 1]
                    rest = (line[chord[0] + 1:s] + re.sub(r"^[!?]?~?\s*", "", line[e:chord[1] - 1])).strip()
                    whole = f"<{rest}>" if len(tokens("x:" + rest)) > 1 else rest
                    put(line[:chord[0]] + whole + line[chord[1]:])
                else:
                    tail = re.match(r"[!?]?(/[\d.]+)?", line[e:])
                    after = line[e + tail.end():]
                    put(line[:s] + "r" + (tail.group(1) or "") + after)
                    put(line[:s] + "r" + (tail.group(1) or "") + re.sub(r"^[~()]+", "", after))
        elif op[0] == "add":
            seen = set()
            for s, e, step, alter, octave, chord in toks:
                if chord and chord not in seen:
                    seen.add(chord)
                    put(line[:chord[1] - 1] + " " + spell(*op[1]) + line[chord[1] - 1:])
                elif not chord:
                    mark = re.match(r"[!?]?", line[e:]).end()
                    put(line[:s] + "<" + line[s:e + mark] + " " + spell(*op[1]) + ">" + line[e + mark:])
    return out


def find_patch(bar_text, name, have, want, notes_after, budget=80):
    """The bar rewritten so that the part's notes in it become `want` (from `have`), or None: each
    way of writing the change is compiled and kept only if the notes that come out are the target's.
    `notes_after(bar_text)` compiles the score with this bar and gives the part's notes in it, or None."""
    have_c, steps = collections.Counter(have), []
    gone = list((collections.Counter(have) - collections.Counter(w for w in want if w[4] is not None)).elements())
    come = [w for w in want if w[4] is None] + \
        list((collections.Counter(w for w in want if w[4] is not None) - have_c).elements())
    for g in list(gone):
        # the same notehead with another sign, or another pitch at the same moment: the token respelled
        twin = next((c for c in come if c[0] == g[0] and (c[4] in (None, g[4]))), None)
        if twin:
            steps.append(("respell", (g[1], g[2], g[3]), (twin[1], twin[2], twin[3])))
            gone.remove(g)
            come.remove(twin)
    steps += [("remove", (g[1], g[2], g[3])) for g in gone] + [("add", (c[1], c[2], c[3])) for c in come]
    if not steps or len(steps) > 6:
        return None
    spent = [0]

    def walk(text, left):
        if not left:
            spent[0] += 1
            got = notes_after(text)
            return text if got is not None and same_notes(got, want) else None
        for cand in edits(text, name, left[0]):
            if spent[0] >= budget:
                return None
            found = walk(cand, left[1:])
            if found:
                return found
        return None

    return walk(bar_text, steps)


class Pages:
    def __init__(self):
        self.open = {}

    def get(self, path):
        if path not in self.open:
            self.open[path] = Image.open(path).convert("RGB")
        return self.open[path]


def picture(pages, system, bars, marks, out, context=0):
    """The bars [first, last] of a system cut from its page, a band drawn at each mark
    (staff index, diatonic index above that staff's bottom line, colour)."""
    crops = [c for c in system["crops"] if c["bars"][1] >= bars[0] and c["bars"][0] <= bars[1]]
    if not crops:
        return None
    page = pages.get(system["page_file"])
    lines = system["lines"]
    space = (lines[0][4] - lines[0][0]) / 4
    x0 = max(0, int(min(c["x"][0] for c in crops) - (6 + context) * space))
    x1 = min(page.width, int(max(c["x"][1] for c in crops) + (2 + context) * space))
    y0 = max(0, int(lines[0][0] - 7 * space))
    y1 = min(page.height, int(lines[-1][4] + 6 * space))
    img = page.crop((x0, y0, x1, y1)).convert("RGBA")
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    for staff, k, colour in marks:
        if staff >= len(lines):
            continue
        half = (lines[staff][4] - lines[staff][0]) / 8
        y = lines[staff][4] - k * half - y0
        d.rectangle([0, y - half * 0.9, img.width, y + half * 0.9], fill=colour + (46,))
        for x in (0, img.width - 3 * space):
            d.polygon([(x, y - space), (x + 2.5 * space, y), (x, y + space)] if x == 0 else
                      [(x + 3 * space, y - space), (x + 0.5 * space, y), (x + 3 * space, y + space)], fill=colour + (255,))
    img = Image.alpha_composite(img, over).convert("RGB")
    scale = min(2.0, 1500 / img.width)
    img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    img.save(out)
    return os.path.basename(out)


def questions(work, reading_xml, homr_xml, header, reader):
    systems = json.load(open(os.path.join(work, "systems.json")))
    r_root, h_root = ET.fromstring(reading_xml), ET.fromstring(homr_xml)
    keys, clefs = attributes(r_root)
    h_keys, _ = attributes(h_root)
    mine, ends = notes_of(r_root)
    theirs, _ = notes_of(h_root)
    system_of = {}
    for s in systems:
        for b in range(s["bars"][0], s["bars"][1] + 1):
            system_of[str(b)] = s
    names = reader.staff_names(header, 99)
    parts = []
    for n in names:
        if n.split(".")[0] not in parts:
            parts.append(n.split(".")[0])

    def staff_index(system, pid, staff):
        """Which of the system's printed staves a part's staff is, or None."""
        shown = names[max(0, len(names) - system["staves"]):]
        want = [n for n in names if f"P{parts.index(n.split('.')[0]) + 1}" == pid]
        if not want:
            return None
        target = want[min(int(staff), len(want)) - 1]
        return shown.index(target) if target in shown else None

    def mark(bar, pid, staff, step, octave, colour):
        s = system_of.get(bar)
        i = staff_index(s, pid, staff) if s else None
        if i is None:
            return None
        clef = clefs.get((bar, pid, staff), "G2")
        return (i, STEPS.index(step) + 7 * octave - BOTTOM.get(clef, 30), colour)

    def part_name(pid, staff):
        want = [n for n in names if f"P{parts.index(n.split('.')[0]) + 1}" == pid]
        if len(want) > 1:
            return "the piano's " + ("upper staff" if staff == "1" else "lower staff")
        return "the voice's staff" if len(parts) > 1 and pid == "P1" else "the staff"

    out = []
    # the key, once for the piece
    off = sorted({(b, pid) for (b, pid), f in h_keys.items() if (b, pid) in keys and keys[(b, pid)] != f},
                 key=lambda k: (int(k[0]) if k[0].isdigit() else 0, k[1]))
    if off:
        b, pid = off[0]
        first = systems[0]["bars"][0]
        out.append({"kind": "key", "bar": str(first), "bars": [first, first], "marks": [],
                    "ask": "How many sharps or flats does the key signature have, at the start of each staff?",
                    "why": f"The reading has {key_words(keys[(b, pid)])}; the second reader saw {key_words(h_keys[(b, pid)])} "
                           f"from bar {b} (and in {len({k[0] for k in off})} bars in all).",
                    "options": [{"key": "reading", "label": key_words(keys[(b, pid)]), "means": "nothing changes"},
                                {"key": "other", "label": key_words(h_keys[(b, pid)]),
                                 "means": f"the header's key is wrong: set it to {key_words(h_keys[(b, pid)])} and reread every "
                                          "note the key touches (ask to read the piece again with the new header)"},
                                {"key": "else", "label": "something else, or it changes during the piece",
                                 "means": "ask the person what the key is and where it changes"}]})
    # the layout's own doubts
    for s in systems:
        if s.get("source") == "homr-unsure":
            seen = s["bars"][1] - s["bars"][0] + 1
            out.append({"kind": "bars", "bar": str(s["bars"][0]), "bars": s["bars"], "marks": [],
                        "ask": f"How many bars does this system hold? Count the spaces between barlines on the lowest "
                               f"part's staves, from the line that opens the system to the one that closes it; a double "
                               f"bar is one line.",
                        "why": f"The second reader counted {seen}, but the barlines were not all plain in the picture, "
                               f"so the bars may be cut in the wrong places.",
                        "options": [{"key": "reading", "label": str(seen), "means": "nothing changes"},
                                    {"key": "else", "label": "another number (say which)",
                                     "means": f"the bars from {s['bars'][0]} on are numbered wrongly: tell the person the piece has "
                                              f"to be read again, and if they agree run `score.py read DIR --clefs ... --bars "
                                              f"{s.get('homr_system', s['system'])}=N` with their count N"}]})
    for key in sorted(set(mine) | set(theirs), key=lambda k: (int(k[0]) if k[0].isdigit() else 0, k[1])):
        bar, pid = key
        if bar not in system_of:
            continue
        f, hf = keys.get(key, 0), h_keys.get(key, 0)
        a = mine.get(key, [])
        # homr's notes in the reading's key: a note it gave the alteration of its own key had no sign in front
        b = [(o, st, key_alter(f, st) if al == key_alter(hf, st) else al, oc, d, sf) for o, st, al, oc, d, sf in theirs.get(key, [])]
        ag = [n for n in a if n[4] == "g"]
        bg = [n for n in b if n[4] == "g"]
        a_at = {(n[0], n[1], n[3]): n for n in a if n[4] != "g"}
        b_at = {(n[0], n[1], n[3]): n for n in b if n[4] != "g"}
        only_a, only_b = sorted(set(a_at) - set(b_at)), sorted(set(b_at) - set(a_at))
        moved = (len(only_a) == 1 and len(only_b) == 1 and only_a[0][1:] == only_b[0][1:])
        if key in theirs and moved:
            # the same notehead, at two moments: a question of what it stands in line with
            n, other = a_at[only_a[0]], b_at[only_b[0]]
            m = mark(bar, pid, n[5], n[1], n[3], RED)
            place = f"{where_on_staff(n[1], n[3], clefs.get((bar, pid, n[5]), 'G2'))} of {part_name(pid, n[5])}"
            base = [x[:5] for x in a]
            out.append({"kind": "when", "bar": bar, "part": pid, "bars": [int(bar), int(bar)], "marks": [m] if m else [],
                        "_targets": {"other": swapped(base, [n[:5]], [(other[0],) + n[1:4] + (None,)])},
                        "ask": f"Bar {bar}: the notehead on the red band ({name(n[1], n[2], n[3])}, {place}). Where in the bar is it "
                               f"printed: at {beat(n[0])}, or at {beat(other[0])}? Look at which notes it stands directly "
                               f"above or below; notes in line are played together.",
                        "why": "The two readers have this note at different moments.",
                        "options": [{"key": "reading", "label": f"at {beat(n[0])}", "means": "nothing changes"},
                                    {"key": "other", "label": f"at {beat(other[0])}",
                                     "means": f"move {name(n[1], n[2], n[3])} from {beat(n[0])} to {beat(other[0])} "
                                              f"(into the chord there if there is one), keeping the voice's line filling the bar"},
                                    {"key": "else", "label": "somewhere else, or there are two", "means": "look at the bar again with the person's note"}]})
        elif key in theirs and 1 <= len(only_a) + len(only_b) <= 2:
            marks, said = [], []
            for k, colour, who in [(k, RED, a_at) for k in only_a] + [(k, BLUE, b_at) for k in only_b]:
                n = who[k]
                m = mark(bar, pid, n[5], n[1], n[3], colour)
                if m:
                    marks.append(m)
                said.append(f"{'red' if colour == RED else 'blue'}: {name(n[1], n[2], n[3])} at {beat(n[0])}, "
                            f"{where_on_staff(n[1], n[3], clefs.get((bar, pid, n[5]), 'G2'))} of {part_name(pid, n[5])}")
            opts = []
            if only_a and only_b:
                opts = [{"key": "reading", "label": "only on the red band", "means": "nothing changes"},
                        {"key": "other", "label": "only on the blue band",
                         "means": "replace the red note(s) by the blue one(s) in this bar: " + "; ".join(said)},
                        {"key": "both", "label": "on both", "means": "add the blue note(s) to the bar: " + "; ".join(said)},
                        {"key": "else", "label": "neither, or something else", "means": "look at the bar again with the person's note"}]
            elif only_a:
                opts = [{"key": "reading", "label": "yes, there is a notehead on the red band there", "means": "nothing changes"},
                        {"key": "other", "label": "no", "means": "take the red note(s) out of the bar (keep the bar's length whole): " + "; ".join(said)},
                        {"key": "else", "label": "something else", "means": "look at the bar again with the person's note"}]
            else:
                opts = [{"key": "other", "label": "yes, there is a notehead on the blue band there",
                         "means": "add the blue note(s) to the bar: " + "; ".join(said)},
                        {"key": "reading", "label": "no", "means": "nothing changes"},
                        {"key": "else", "label": "something else", "means": "look at the bar again with the person's note"}]
            base = [x[:5] for x in a]
            gone = [a_at[k][:5] for k in only_a]
            come = [b_at[k][:4] + (None,) for k in only_b]
            targets = ({"other": swapped(base, gone, come), "both": swapped(base, [], come)} if only_a and only_b
                       else {"other": swapped(base, gone, [])} if only_a else {"other": swapped(base, [], come)})
            out.append({"kind": "note", "bar": bar, "part": pid, "bars": [int(bar), int(bar)], "marks": marks, "_targets": targets,
                        "ask": f"Bar {bar}: is a notehead printed on the marked band"
                               f"{'s' if len(marks) > 1 else ''}? " + "; ".join(said) + ".",
                        "why": "The two readers have different noteheads here.", "options": opts})
        elif key in theirs and not only_a and not only_b:
            groups = collections.OrderedDict()
            for k in sorted(a_at):
                if a_at[k][2] != b_at[k][2]:
                    groups.setdefault((k[1], k[2], a_at[k][2], b_at[k][2], a_at[k][5]), []).append(k[0])
            for (step, octave, alt_a, alt_b, staff), onsets in groups.items():
                m = mark(bar, pid, staff, step, octave, RED)
                # the sign one reader saw and the other did not: the one that departs from the key
                sign = alt_a if alt_a != key_alter(f, step) else alt_b
                reading_sees = alt_a != key_alter(f, step)
                place = f"{where_on_staff(step, octave, clefs.get((bar, pid, staff), 'G2'))} of {part_name(pid, staff)}"
                base = [x[:5] for x in a]
                gone = [a_at[(o, step, octave)][:5] for o in onsets]
                to = key_alter(f, step) if reading_sees else alt_b
                come = [(g[0], step, to, octave, g[4]) for g in gone]
                out.append({"kind": "accidental", "bar": bar, "part": pid, "bars": [int(bar), int(bar)], "marks": [m] if m else [],
                            "_targets": {"other": swapped(base, gone, come)},
                            "ask": f"Bar {bar}: is there a {SIGN.get(sign, 'accidental')} sign in front of a notehead on the red band "
                                   f"({place}; the first is at {beat(onsets[0])})? A sign earlier in the same bar on the same line counts.",
                            "why": f"The reading has {name(step, alt_a, octave)}, the second reader {name(step, alt_b, octave)}; "
                                   f"the key signature alone makes it {name(step, key_alter(f, step), octave)}.",
                            "options": [{"key": "reading" if reading_sees else "other", "label": f"yes, a {SIGN.get(sign, 'sign')}",
                                         "means": "nothing changes" if reading_sees else
                                         f"write {name(step, alt_b, octave)} for {name(step, alt_a, octave)} at {', '.join(beat(o) for o in onsets)}"},
                                        {"key": "other" if reading_sees else "reading", "label": "no sign",
                                         # no sign at all is the key's own pitch, whatever the second reader had
                                         "means": f"write {name(step, key_alter(f, step), octave)} for {name(step, alt_a, octave)} at "
                                                  f"{', '.join(beat(o) for o in onsets)}" if reading_sees else "nothing changes"},
                                        {"key": "else", "label": "another sign", "means": "write the pitch with the sign the person names"}]})
        # small notes: one reader's only, or at the bar's edge
        edge = [n for n in ag if n[0] == 0 or (ends.get(key) and n[0] >= ends[key])]
        differ = key in theirs and sorted(n[1:4] for n in ag) != sorted(n[1:4] for n in bg) and len(only_a) + len(only_b) <= 2
        if edge or differ:
            marks = [m for m in (mark(bar, pid, n[5], n[1], n[3], RED) for n in ag) if m] + \
                    [m for m in (mark(bar, pid, n[5], n[1], n[3], BLUE) for n in bg if n[1:4] not in [x[1:4] for x in ag]) if m]
            has = ", ".join(f"{name(n[1], n[2], n[3])} {'at the start of' if n[0] == 0 else 'at the end of' if n in edge else 'within'} bar {bar}"
                            for n in ag) or "none"
            b2 = [int(bar) - (1 if any(n[0] == 0 for n in edge) and str(int(bar) - 1) in system_of
                              and system_of[str(int(bar) - 1)] is system_of[bar] else 0),
                  int(bar) + (1 if any(n[0] != 0 for n in edge) and str(int(bar) + 1) in system_of
                              and system_of[str(int(bar) + 1)] is system_of[bar] else 0)]
            out.append({"kind": "grace", "bar": bar, "part": pid, "bars": b2, "marks": marks,
                        "ask": f"Bar {bar}: the small (grace) notes. The reading has: {has}. Is each printed, on that pitch, "
                               f"and on that side of the barline?",
                        "why": ("The second reader has other small notes here. " if differ else "") +
                               ("A small note at a bar's edge may belong to the bar on the barline's other side." if edge else ""),
                        "options": [{"key": "reading", "label": "yes, as the reading has them", "means": "nothing changes"},
                                    {"key": "barline", "label": "it is on the other side of the barline",
                                     "means": "move the grace note to the end of the bar before, or the start of the bar after, as printed"},
                                    {"key": "else", "label": "something else (say what)", "means": "write the grace notes as the person describes"}]})
    return out, systems, system_of


PAGE = """<!doctype html><meta charset="utf-8"><title>Questions</title>
<style>body{font:16px/1.45 system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#111;background:#fff}
section{border-top:1px solid #ccc;padding:18px 0}img{max-width:100%%;border:1px solid #ddd}
label{display:block;margin:4px 0;padding:6px 8px;border-radius:6px;cursor:pointer}label:hover{background:#f2f2f2}
.why{color:#555;font-size:14px}input[type=text]{width:60%%;font:inherit;padding:4px}
button{font:inherit;padding:10px 18px;margin:18px 0}h1{font-size:22px}</style>
<h1>%(title)s: %(n)d questions</h1>
<p>Each question is about one thing in the print. Look at the picture (the scan itself; a red or blue band marks the line or
space asked about) and choose. Skip what you cannot tell. When done, press <b>Save answers</b> and give the file to Claude.</p>
%(body)s
<button onclick="save()">Save answers</button> <span id="left"></span>
<script>
const Q=%(json)s, K="answers:"+%(key)s;
let A={};try{A=JSON.parse(localStorage.getItem(K)||"{}")}catch(e){}
for(const [id,a] of Object.entries(A)){const r=document.querySelector(`input[name="${id}"][value="${a.answer}"]`);if(r)r.checked=true;
 const t=document.querySelector(`input[data-note="${id}"]`);if(t)t.value=a.note||""}
function keep(){A={};for(const q of Q){const r=document.querySelector(`input[name="${q.id}"]:checked`),t=document.querySelector(`input[data-note="${q.id}"]`);
 if(r)A[q.id]={answer:r.value,note:t.value};else if(t.value)A[q.id]={answer:"else",note:t.value}}try{localStorage.setItem(K,JSON.stringify(A))}catch(e){}
 document.getElementById("left").textContent=(Q.length-Object.keys(A).length)+" unanswered"}
document.addEventListener("change",keep);document.addEventListener("input",keep);keep();
function save(){keep();const b=new Blob([JSON.stringify({answers:A},null,1)],{type:"application/json"});
 const a=document.createElement("a");a.href=URL.createObjectURL(b);a.download="answers.json";a.click()}
</script>"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work")
    ap.add_argument("reading")
    ap.add_argument("homr")
    ap.add_argument("out")
    ap.add_argument("--checked", help="a score known to be right: count the reading's wrong bars asked about")
    ap.add_argument("--max", type=int, default=40, help="at most this many questions (the key and the layout first)")
    a = ap.parse_args()
    reader = module("transcribe_read", "transcribe-read.py")
    text = open(a.reading, encoding="utf-8").read()
    with tempfile.TemporaryDirectory() as d:
        xml = os.path.join(d, "r.musicxml")
        r = subprocess.run(reader.compiler() + ["transcribe", a.reading, "--out", xml], capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(f"{a.reading} does not compile: {(r.stderr or r.stdout).strip()[-600:]}")
        reading_xml = open(xml, encoding="utf-8").read()
    strip = lambda t: t.split("?>", 1)[-1] if t.startswith("<?xml") else t
    homr_xml = strip(open(a.homr, encoding="utf-8").read())
    reading_xml = strip(reading_xml)
    qs, systems, system_of = questions(a.work, reading_xml, homr_xml, text, reader)
    order = {"key": 0, "bars": 1}
    qs.sort(key=lambda q: (order.get(q["kind"], 2), int(q["bar"]) if q["bar"].isdigit() else 0))
    dropped = max(0, len(qs) - a.max)
    qs = qs[:a.max]
    # each option that changes the notes gets the bar already rewritten, where a rewriting compiles to
    # exactly the notes the option means: an answer then applies itself, with no model in between
    part_names = []
    for n in reader.staff_names(text, 99):
        if n.split(".")[0] not in part_names:
            part_names.append(n.split(".")[0])
    bars_text = reader.bars_of(text)
    made = wanted = 0
    with tempfile.TemporaryDirectory() as d:
        def notes_in(bar, pid):
            def after(new_bar):
                src, out = os.path.join(d, "t.fmn"), os.path.join(d, "t.musicxml")
                with open(src, "w", encoding="utf-8") as f:
                    f.write(text.replace(bars_text[int(bar)], new_bar, 1))
                if subprocess.run(reader.compiler() + ["transcribe", src, "--out", out], capture_output=True).returncode != 0:
                    return None
                got, _ = notes_of(ET.fromstring(strip(open(out, encoding="utf-8").read())))
                return [x[:5] for x in got.get((bar, pid), [])]
            return after
        for q in qs:
            targets = q.pop("_targets", {})
            if not q["bar"].isdigit() or int(q["bar"]) not in bars_text:
                continue
            name = part_names[int(q["part"][1:]) - 1] if q.get("part") else None
            have = [x[:5] for x in notes_of(ET.fromstring(reading_xml))[0].get((q["bar"], q.get("part")), [])]
            for o in q["options"]:
                if o["key"] in targets and name:
                    wanted += 1
                    fixed = find_patch(bars_text[int(q["bar"])], name, have, targets[o["key"]], notes_in(q["bar"], q["part"]))
                    if fixed:
                        made += 1
                        o["patch"] = {"bar": int(q["bar"]), "fmn": fixed}
    os.makedirs(a.out, exist_ok=True)
    pages = Pages()
    body = []
    import hashlib
    for i, q in enumerate(qs, 1):
        # an id that stays the question's own when the list is made again after an edit: an
        # answer kept from before is never read as the answer to another question
        q["id"] = f"{q['kind']}-{q['bar']}-{q.get('part', 'all')}-" + hashlib.sha1(q["ask"].encode()).hexdigest()[:6]
        s = system_of.get(q["bar"]) or systems[0]
        q["system"] = s["system"]
        marks = q.pop("marks")
        q["bands"] = [{"y": round(s["lines"][i][4] - k * (s["lines"][i][4] - s["lines"][i][0]) / 8, 1),
                       "half": round((s["lines"][i][4] - s["lines"][i][0]) / 8, 1),
                       "colour": "red" if colour == RED else "blue"}
                      for i, k, colour in marks if i < len(s["lines"])]
        q["image"] = picture(pages, s, q.pop("bars"), marks, os.path.join(a.out, q["id"] + ".png"),
                             context=4 if q["kind"] == "key" else 0)
        opts = "".join(f'<label><input type="radio" name="{q["id"]}" value="{o["key"]}"> {html.escape(o["label"])}</label>'
                       for o in q["options"])
        body.append(f'<section><p><b>{i}.</b> {html.escape(q["ask"])}</p><img src="{q["image"]}" alt="">'
                    f'{opts}<p><input type="text" data-note="{q["id"]}" placeholder="a note, if the answer needs one"></p>'
                    f'<p class="why">{html.escape(q["why"])}</p></section>')
    with open(os.path.join(a.out, "questions.json"), "w", encoding="utf-8") as f:
        json.dump(qs, f, ensure_ascii=False, indent=1)
    title = next((l.split(":", 1)[1].strip() for l in text.splitlines() if l.startswith("title:")), "The transcription")
    with open(os.path.join(a.out, "index.html"), "w", encoding="utf-8") as f:
        f.write(PAGE % {"title": html.escape(title), "n": len(qs), "body": "\n".join(body),
                        "json": json.dumps([{"id": q["id"]} for q in qs]), "key": json.dumps(os.path.abspath(a.out))})
    kinds = collections.Counter(q["kind"] for q in qs)
    print(f"{made} of {wanted} answers that change the notes apply themselves")
    print(f"{len(qs)} questions ({', '.join(f'{n} {k}' for k, n in kinds.items()) or 'none'})"
          f"{f'; {dropped} more left out by --max' if dropped else ''}: {os.path.join(a.out, 'index.html')}")
    if a.checked:
        ev = module("transcribe_eval", "transcribe-eval.py")
        merge = lambda notes: {k: sum((c for kk, c in notes.items() if kk[:2] == k), collections.Counter())
                               for k in {kk[:2] for kk in notes}}
        mine = merge(ev.read(reading_xml)[0])
        true = merge(ev.read(ev.musicxml_of(a.checked))[0])
        wrong = sorted({k for k in set(mine) | set(true) if mine.get(k) != true.get(k)})
        asked = {(q["bar"], q.get("part")) for q in qs}
        near = {(str(int(b) + d), p) for b, p in asked if b.isdigit() for d in (-1, 0, 1)}
        hit = [k for k in wrong if k in asked or (k in near and any(q["kind"] == "grace" for q in qs if q.get("part") == k[1]
                                                                    and abs(int(q["bar"]) - int(k[0])) <= 1))]
        # generous: a question anywhere in a wrong bar of a part counts, whether or not it is about the wrong note
        mended = []
        for k in wrong:
            for q in qs:
                if (q["bar"], q.get("part")) != k:
                    continue
                for o in q["options"]:
                    if "patch" not in o:
                        continue
                    with tempfile.TemporaryDirectory() as d:
                        src, out = os.path.join(d, "t.fmn"), os.path.join(d, "t.musicxml")
                        open(src, "w", encoding="utf-8").write(text.replace(reader.bars_of(text)[int(q["bar"])], o["patch"]["fmn"], 1))
                        if subprocess.run(reader.compiler() + ["transcribe", src, "--out", out], capture_output=True).returncode == 0:
                            if merge(ev.read(open(out, encoding="utf-8").read())[0]).get(k) == true.get(k):
                                mended.append(k)
        print(f"checked: an answer that applies itself makes {len(set(mended))} of the {len(wrong)} wrong bars right: {sorted(set(mended))}")
        print(f"checked: {len(wrong)} wrong bars of a part {wrong}; a question in {len(hit)} of them; missed {[k for k in wrong if k not in hit]}")


if __name__ == "__main__":
    main()
