#!/usr/bin/env python3
"""MusicXML to .fmn bars (docs/transcribing.md, "Audiveris, the free reader"):
an optical music recognition program's reading as a draft in the format.

  transcribe-xml2fmn.py IN.musicxml|.mxl HEADER.fmn OUT.fmn

The parts of IN are taken to be HEADER's parts in order (Audiveris names
them P1, P2, ...), each staff of a part its `ID.N` line, the voices on a
staff in the order of their numbers `/1`, `/2`. Notes, chords, rests,
whole-bar rests, time with nothing (`<forward>`), key and clef changes (at
the bar's head), ties, tuplets and grace
notes are written, and every verse's words of a one-staff part's
first voice as its `lyrics:`, `lyrics2:`, ... lines (a note with none is `*`, or `_` where
the word before runs on over it); slurs, marks
and dynamics are not (Audiveris reads few of them, and the reader adds
them). A bar the program read
wrongly is written as it read it: the draft is a hint for the reader,
not a transcription, and need not compile.
"""
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from fractions import Fraction

TYPES = {"whole": 1, "half": 2, "quarter": 4, "eighth": 8, "16th": 16, "32nd": 32, "64th": 64}


def load(path):
    if path.endswith(".mxl"):
        z = zipfile.ZipFile(path)
        name = next(n for n in z.namelist() if not n.startswith("META") and n.endswith((".xml", ".musicxml")))
        text = z.read(name).decode("utf-8")
    else:
        text = open(path, encoding="utf-8").read()
    text = re.sub(r"<!DOCTYPE[^>]*>", "", text)
    text = re.sub(r"<\?xml[^>]*\?>", "", text)
    return ET.fromstring(text)


def header_parts(header):
    parts = []
    for line in header.splitlines():
        m = re.match(r"\s*part\s+(\S+)\s+\"[^\"]*\"(.*)", line)
        if m:
            opts = m.group(2).split()
            n = 2 if "piano" in opts else 1
            for o in opts:
                if o.startswith("staves="):
                    n = int(o.split("=")[1])
            parts.append((m.group(1), n))
    return parts


def pitch_name(p):
    step = p.findtext("step").lower()
    alter = int(float(p.findtext("alter", "0")))
    acc = {-2: "ff", -1: "f", 0: "", 1: "s", 2: "ss"}.get(alter, "")
    return f"{step}{acc}{p.findtext('octave')}"


PLAIN = sorted(((Fraction(4, b) * (2 - Fraction(1, 2 ** k)), f"/{b}" + "." * k)
                for b in (1, 2, 4, 8, 16, 32, 64) for k in range(3)), reverse=True)


def spell(q):
    """A length in quarters as plain note values: one where one fits, else
    the fewest that add up to it (largest first)."""
    for v, tok in PLAIN:
        if v == q:
            return [tok]
    out = []
    for v, tok in PLAIN:
        while q >= v and "." not in tok:
            out.append(tok)
            q -= v
    return out or ["/64"]


def duration_token(note, divisions):
    """The note's written value: its type and dots, else its length (a
    tuplet's note scaled back to the value it is written as)."""
    t = note.findtext("type")
    dots = len(note.findall("dot"))
    if t in TYPES:
        return f"/{TYPES[t]}" + "." * dots
    d = note.findtext("duration")
    if d is None:
        return "/8"
    q = Fraction(int(d), divisions)
    tm = note.find("time-modification")
    if tm is not None:
        q = q * Fraction(int(tm.findtext("actual-notes")), int(tm.findtext("normal-notes")))
    return spell(q)[0]


def lyric_token(note, running, key, verse="1"):
    """The note's syllable of the verse as a lyrics token: `sa-` where the
    word goes on, `*` where it has none, `_` where none but the word
    before runs on over it."""
    ly = next((l for l in note.findall("lyric") if l.get("number", "1") == verse), None)
    if ly is None:
        return "_" if running.get(key) else "*"
    txt = "_".join((t.text or "").strip() for t in ly.findall("text")).replace(" ", "")
    if not txt:
        return "_" if running.get(key) else "*"
    goes_on = ly.findtext("syllabic") in ("begin", "middle")
    running[key] = goes_on or ly.find("extend") is not None
    return txt + ("-" if goes_on else "")



def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    root = load(sys.argv[1])
    header = open(sys.argv[2], encoding="utf-8").read()
    parts = header_parts(header)
    xml_parts = root.findall("part")
    if len(xml_parts) != len(parts):
        sys.exit(f"{len(xml_parts)} parts in the MusicXML, {len(parts)} in the header")
    # a pickup (the first bar implicit) is bar 0, as the format numbers it
    first = xml_parts[0].find("measure")
    pickup = first is not None and first.get("implicit") == "yes"
    offset = -int(first.get("number")) if pickup and first.get("number", "").isdigit() else 0

    def number(m):
        n = m.get("number", "")
        return str(int(n) + offset) if n.lstrip("-").isdigit() else n

    bars = {}  # number -> {line name: tokens}
    changes = {}  # number -> statements at the bar's head: key and clef changes
    order = []
    for (pid, nstaves), xp in zip(parts, xml_parts):
        divisions = 1
        # every verse the part has, each written as its own lyrics line
        part_verses = sorted({l.get("number", "1") for l in xp.iter("lyric")}, key=int) or ["1"]
        running = {}  # (staff, voice, verse) -> the word before runs on (hyphen or extender)
        key_now = None  # the key in force, so a key repeated at a system's start is no change
        for m in xp.findall("measure"):
            num = number(m)
            if num not in bars:
                bars[num] = {}
                order.append(num)
            voices = {}  # (staff, voice) -> tokens
            words = {}  # (staff, voice, verse) -> one token per note (None: tied over, not sung)
            tuplet = {}  # (staff, voice) -> notes still to come in the open tuplet
            last_note = {}  # voice -> (staff, voice) of its last note, for chord notes on another staff
            for el in m:
                if el.tag == "attributes" and el.find("divisions") is not None:
                    divisions = int(el.findtext("divisions"))
                if el.tag == "attributes" and m is xp.find("measure") and el.find("key/fifths") is not None:
                    key_now = f"key {int(el.findtext('key/fifths'))} {el.findtext('key/mode') or 'major'}"
                if el.tag == "attributes" and m is not xp.find("measure"):
                    # a key or clef change: a statement at the bar's head
                    # (where in the bar it falls is the reader's to see)
                    k = el.find("key")
                    # the key as the first part has it: a lower part's misread key is no change
                    if k is not None and k.findtext("fifths") is not None and xp is xml_parts[0]:
                        line = f"key {int(k.findtext('fifths'))} {k.findtext('mode') or 'major'}"
                        if line != key_now and line not in changes.setdefault(num, []):
                            changes[num].append(line)
                        key_now = line
                    for c in el.findall("clef"):
                        name = {("G", "2"): "treble", ("F", "4"): "bass", ("C", "1"): "soprano",
                                ("C", "3"): "alto", ("C", "4"): "tenor"}.get((c.findtext("sign"), c.findtext("line")))
                        if name == "treble" and c.findtext("clef-octave-change") == "-1":
                            name = "treble8"
                        if name:
                            # one clef a staff a bar: the last one in it
                            target = f"clef {pid}.{c.get('number', '1')} "
                            lst = changes.setdefault(num, [])
                            lst[:] = [s for s in lst if not s.startswith(target)] + [target + name]
                if el.tag == "forward":
                    voice = el.findtext("voice", "1")
                    staff = el.findtext("staff") or last_note.get(voice, ("1", voice))[0]
                    q = Fraction(int(el.findtext("duration")), divisions)
                    voices.setdefault((staff, voice), []).extend("s" + t for t in spell(q))
                if el.tag != "note":
                    continue
                staff = el.findtext("staff", "1")
                voice = el.findtext("voice", "1")
                pitch = el.find("pitch")
                tie = any(t.get("type") == "start" for t in el.findall("tie"))
                grace = el.find("grace") is not None
                if el.find("chord") is not None:
                    # into the chord before, wherever its first note stands
                    key = last_note.get(voice, (staff, voice))
                    toks = voices.get(key, [])
                    # a chord is sung when any note of it is not tied over
                    # (the compiler's rule), and its word may sit on any note
                    for v in part_verses:
                        w = words.get(key + (v,))
                        if w and pitch is not None and not grace:
                            if w[-1] is None and not any(t.get("type") == "stop" for t in el.findall("tie")):
                                w[-1] = lyric_token(el, running, key + (v,), v)
                            elif w[-1] == "*" and any(l.get("number", "1") == v for l in el.findall("lyric")):
                                w[-1] = lyric_token(el, running, key + (v,), v)
                    if toks and pitch is not None:
                        m2 = re.match(r"^(g:)?(<[^>]*>|[a-g][sfn]*\d+~?)(/.*)$", toks[-1])
                        if m2:
                            head = m2.group(2).strip("<>")
                            add = pitch_name(pitch) + ("~" if tie else "")
                            toks[-1] = f"{m2.group(1) or ''}<{head} {add}>{m2.group(3)}"
                    continue
                key = (staff, voice)
                toks = voices.setdefault(key, [])
                if el.find("rest") is not None:
                    for v in part_verses:
                        running.pop(key + (v,), None)  # a rest ends the word
                    tok = "R" if el.find("rest").get("measure") == "yes" else "r" + duration_token(el, divisions)
                elif pitch is not None:
                    tok = ("g:" if grace else "") + pitch_name(pitch) + ("~" if tie else "") + duration_token(el, divisions)
                else:
                    continue
                last_note[voice] = key
                if pitch is not None and not grace:
                    tied_over = any(t.get("type") == "stop" for t in el.findall("tie"))
                    for v in part_verses:
                        words.setdefault(key + (v,), []).append(
                            None if tied_over else lyric_token(el, running, key + (v,), v))
                tm = el.find("time-modification")
                if grace:
                    toks.append(tok)  # a grace note neither opens nor closes a tuplet
                    continue
                if tm is not None:
                    actual = int(tm.findtext("actual-notes"))
                    if tuplet.get(key, 0) <= 0:
                        toks.append(f"{actual}:{tm.findtext('normal-notes')}{{")
                        tuplet[key] = actual
                    toks.append(tok)
                    tuplet[key] -= 1
                    if tuplet[key] == 0:
                        toks.append("}")
                    continue
                if tuplet.get(key, 0) > 0:
                    toks.append("}")
                    tuplet[key] = 0
                toks.append(tok)
            for key, left in tuplet.items():
                if left > 0:
                    voices[key].append("}")
            # name the lines: a part's staves in order, the voices on each by
            # number; a part declared with one staff takes every voice of
            # every staff as its voices
            by_staff = {}
            for (staff, voice) in voices:
                by_staff.setdefault(staff if nstaves > 1 else "1", []).append((staff, voice))
            for staff, keys in by_staff.items():
                k = 0
                for key in sorted(keys, key=lambda kv: (int(kv[0]), int(kv[1]))):
                    toks = voices[key]
                    has_notes = any(t[:1] in "abcdefgR<" or t.startswith("g:") for t in toks)
                    if k > 0 and not has_notes:
                        continue  # a further voice of rests only
                    k += 1
                    name = pid if nstaves == 1 else f"{pid}.{staff}"
                    if k > 1:
                        name += f"/{k}"
                    bars[num][name] = toks
                    for v in part_verses:
                        sung = [w for w in words.get(key + (v,), []) if w is not None]
                        if nstaves == 1 and k == 1 and any(w not in ("_", "*") for w in sung):
                            bars[num][name + " lyrics" + ("" if v == "1" else v)] = sung
    out = [header.rstrip(), ""]
    for num in order:
        out.append(f"bar {num}" + (" pickup" if pickup and num == order[0] else ""))
        out.extend(changes.get(num, []))
        for name in sorted(bars[num], key=lambda n: (n.split(".")[0].split()[0] != parts[0][0], n)):
            out.append(f"{name}: {' '.join(bars[num][name])}")
        out.append("")
    open(sys.argv[3], "w", encoding="utf-8").write("\n".join(out))
    print(f"{sys.argv[3]}: {len(order)} bars")


if __name__ == "__main__":
    main()
