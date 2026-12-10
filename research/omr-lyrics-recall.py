#!/usr/bin/env python3
"""How many of a score's sung words an optical reading found, whatever
notes it put them on (Fermata's docs/transcribing.md, "Audiveris, the free reader").

  omr-lyrics-recall.py CHECKED.musicxml|.mxl CANDIDATE.musicxml|.mxl|.txt ...

Each verse of CHECKED (per part and lyric number) is its syllables in
order, cut into letter runs ("co-sa" two, "s'io" two); a CANDIDATE
MusicXML is the same, and the verse counts the longest common
subsequence with whichever of the candidate's verses matches it best. A
candidate text file (an OCR engine's output in reading order) is one
sequence matched against each checked verse. So a word read right counts
wherever the reader put it, which `transcribe-eval.py` does not: this is
the text recognition alone, the share an OCR engine or setting brings.
"""
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from fractions import Fraction


def load(path):
    if path.endswith(".mxl"):
        z = zipfile.ZipFile(path)
        name = next(n for n in z.namelist() if not n.startswith("META") and n.endswith((".xml", ".musicxml")))
        text = z.read(name).decode("utf-8")
    else:
        text = open(path, encoding="utf-8").read()
    text = re.sub(r"<!DOCTYPE[^>]*>", "", text)
    return re.sub(r"<\?xml[^>]*\?>", "", text)


def tokens(text):
    return re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", text.lower()))


def verses(path):
    """(part, lyric number) -> the verse's letter runs in bar and onset order."""
    root = ET.fromstring(load(path))
    found = defaultdict(list)
    for part in root.iter("part"):
        divisions = 1
        for order, measure in enumerate(part.iter("measure")):
            pos = Fraction(0)
            for el in measure:
                if el.tag == "attributes" and el.find("divisions") is not None:
                    divisions = int(el.findtext("divisions"))
                elif el.tag == "backup":
                    pos -= Fraction(int(el.findtext("duration")), divisions)
                elif el.tag == "forward":
                    pos += Fraction(int(el.findtext("duration")), divisions)
                elif el.tag == "note":
                    for ly in el.findall("lyric"):
                        text = " ".join(t.text or "" for t in ly.findall("text"))
                        found[(part.get("id"), ly.get("number", "1"))].append((order, pos, tokens(text)))
                    if el.find("chord") is None and el.find("grace") is None and el.find("duration") is not None:
                        pos += Fraction(int(el.findtext("duration")), divisions)
    return {k: [t for _, _, ts in sorted(v, key=lambda x: (x[0], x[1])) for t in ts] for k, v in found.items()}


def lcs(a, b):
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    return prev[-1]


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    checked = verses(sys.argv[1])
    total = sum(len(v) for v in checked.values())
    for path in sys.argv[2:]:
        if path.endswith((".xml", ".musicxml", ".mxl")):
            cand = list(verses(path).values())
        else:
            cand = [tokens(open(path, encoding="utf-8").read())]
        got = sum(max([lcs(v, c) for c in cand] or [0]) for v in checked.values())
        print(f"{got} of {total} syllables ({100 * got / total:.1f}%), "
              f"{len(checked)} verse(s) checked against {len(cand)}: {path}")


if __name__ == "__main__":
    main()
