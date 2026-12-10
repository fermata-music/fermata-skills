#!/usr/bin/env python3
"""Fold an OMR reading's parts back into the header's (Fermata's docs/transcribing.md,
"Audiveris, the free reader").

  transcribe-omr-merge.py IN.musicxml HEADER.fmn OUT.musicxml

With its OCR on, Audiveris takes the labels printed before each system
("Ch.", "Cherubino") for parts of their own and splits one singer into
several parts, each holding the bars of its systems. This writes the
reading again with the header's parts: each part of HEADER with one staff
takes, bar by bar, the bar of the first one-staff part of IN that has a
note or a word in it (else the first one-staff part's, its rests), the
parts of IN with more staves going to the header's parts of as many staves,
in order. With more than one one-staff part in the header (a duet) the
one-staff parts of IN are shared out in order instead, as nothing else
tells them apart.
"""
import copy
import re
import sys
import xml.etree.ElementTree as ET


def staves_of(part):
    for st in part.iter("staves"):
        return int(st.text)
    return 1


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    text = open(sys.argv[1], encoding="utf-8").read()
    text = re.sub(r"<!DOCTYPE[^>]*>", "", text)
    text = re.sub(r"<\?xml[^>]*\?>", "", text)
    root = ET.fromstring(text)
    header = open(sys.argv[2], encoding="utf-8").read()
    wanted = []
    for line in header.splitlines():
        m = re.match(r"\s*part\s+(\S+)\s+\"([^\"]*)\"(.*)", line)
        if m:
            opts = m.group(3).split()
            n = 2 if "piano" in opts else 1
            for o in opts:
                if o.startswith("staves="):
                    n = int(o.split("=")[1])
            wanted.append((m.group(2), n))

    parts = root.findall("part")
    names = {sp.get("id"): sp for sp in root.iter("score-part")}
    singles = [p for p in parts if staves_of(p) == 1]
    multis = [p for p in parts if staves_of(p) > 1]
    one_staff_wanted = sum(1 for _, n in wanted if n == 1)

    def has_music(measure):
        return any(n.find("pitch") is not None for n in measure.iter("note")) or measure.find(".//lyric") is not None

    def music_bars(part):
        return sum(1 for m in part.findall("measure") if has_music(m))

    def folded(group):
        """One part of the bars of a group of one-staff parts."""
        # the part with music in the most bars leads: its empty bars are the
        # rests kept, and its staff is the one printed
        group = sorted(group, key=music_bars, reverse=True)
        counts = {len(g.findall("measure")) for g in group}
        if len(counts) > 1:
            print(f"warning: the parts folded have {sorted(counts)} bars; bars are paired by their place")
        out = ET.Element("part")
        for k in range(len(group[0].findall("measure"))):
            cands = [g.findall("measure")[k] for g in group if k < len(g.findall("measure"))]
            with_music = [c for c in cands if has_music(c)]
            if len(with_music) > 1:
                print(f"warning: bar {cands[0].get('number')}: {len(with_music)} parts have music; "
                      f"kept the first, the others dropped (a duet or a cue staff?)")
            pick = copy.deepcopy(with_music[0] if with_music else cands[0])
            for sd in pick.iter("staff-details"):
                sd.attrib.pop("print-object", None)
            out.append(pick)
        # the first bar's attributes (clef, key, time, divisions) from wherever they are
        first = out.find("measure")
        if first is not None and first.find("attributes") is None:
            for g in group:
                attrs = g.find("measure/attributes")
                if attrs is not None:
                    first.insert(0, copy.deepcopy(attrs))
                    break
        return out

    new_parts = []
    singles_left = list(singles)
    for name, n in wanted:
        if n == 1:
            if one_staff_wanted == 1:
                group, singles_left = singles_left, []
                if len(group) > 1:
                    print(f"{len(group)} one-staff parts folded into {name!r}")
            else:
                group, singles_left = singles_left[:1], singles_left[1:]
            if not group:
                sys.exit(f"no one-staff part left for {name!r}")
            new_parts.append((name, folded(group)))
        else:
            if not multis:
                sys.exit(f"no part of {n} staves for {name!r}")
            new_parts.append((name, copy.deepcopy(multis.pop(0))))

    plist = root.find("part-list")
    for sp in list(plist):
        plist.remove(sp)
    for p in parts:
        root.remove(p)
    for k, (name, part) in enumerate(new_parts, 1):
        pid = f"P{k}"
        sp = ET.SubElement(plist, "score-part", id=pid)
        ET.SubElement(sp, "part-name").text = name
        # the sound by the header's kind of part: a voice of one staff, a
        # keyboard of more (the reader guesses a program from the name, and
        # a role such as "Cherubino" names none)
        voice = staves_of(part) == 1
        si = ET.SubElement(sp, "score-instrument", id=f"{pid}-I1")
        ET.SubElement(si, "instrument-name").text = name
        ET.SubElement(si, "instrument-sound").text = "voice.vocals" if voice else "keyboard.piano"
        mi = ET.SubElement(sp, "midi-instrument", id=f"{pid}-I1")
        ET.SubElement(mi, "midi-program").text = "54" if voice else "1"
        part.set("id", pid)
        root.append(part)
    if singles_left or multis:
        print(f"warning: {len(singles_left) + len(multis)} part(s) of the reading match no part of the header and are dropped")
    ET.ElementTree(root).write(sys.argv[3], encoding="utf-8", xml_declaration=True)
    print(f"{sys.argv[3]}: {len(parts)} parts folded into {len(new_parts)}")


if __name__ == "__main__":
    main()
