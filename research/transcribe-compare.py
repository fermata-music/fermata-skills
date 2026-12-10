#!/usr/bin/env python3
"""Check a reading by engraving it: each bar of the reading engraved and
set beside the scan's crop of that bar, the model asked only what differs
(Fermata's docs/transcribing.md, "Engrave and compare").

  transcribe-compare.py WORK HEADER.fmn READING.fmn OUT.json
                        [--via claude|api] [--model M] [--effort E]
                        [--only A-B] [--dry-run]

WORK is what `transcribe-guide.py bars` wrote. Every bar of READING is cut
out as a small MusicXML score of its own (the clefs, key and time in force
written at its head), engraved on one system by Verovio
(transcribe-engrave-bars.mjs) into WORK/compare/, and put to the model a
system a request: for each bar the scan's crop, then the engraving. The
model reads nothing afresh; it says for each bar whether the two pictures
hold the same music (pitches, accidentals as they sound, lengths, rests,
ties, grace notes, the staff a note is on, the words and the notes they
are under) and lists what differs. OUT.json holds per bar `same` and
`differences`; a bar with differences is one to read again or to show a
person. Usage and cost go to WORK/compare/usage.jsonl.
"""
import argparse
import copy
import importlib.util
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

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


reader = module("transcribe_read", "transcribe-read.py")
ev = module("transcribe_eval", "transcribe-eval.py")

COMPARE = """You compare two pictures of the same bar of a song for voice and piano. The first is the bar as printed in an old edition (a crop of the scan; the names of its lines and spaces are written in its margins). The second is an engraving of a transcription of that bar, made by a program. Decide whether the transcription holds the same music as the print, and list every difference.

What counts as a difference:
- a note at another pitch (another line or space, another octave), a note missing, a note too many, a chord with other notes;
- an accidental that changes what sounds: a sharp, flat or natural the print has and the engraving lacks, or the other way round;
- another length: a dotted note against a plain one, a quarter against an eighth, a triplet against plain notes, a rest missing, too many or of another length;
- a tie the print has and the engraving lacks, or the other way round (a tie joins two notes of the same pitch; a slur between different pitches does not count);
- a grace note missing or too many, or at another pitch;
- a note on the other staff of the piano than in the print;
- a word or syllable that differs in its letters, is missing, is too many, or stands under another note; a verse missing.

What does not count, and is not to be reported:
- the engraving begins with its clefs, key signature and time signature; the print shows them only at the start of a line. (The clef itself does count: the print's margins name each line and space for the clef in force there, and a staff the engraving sets in another clef than those names say, its notes at the same heights, is a difference of every note on it.) The key signature in force is told to you with each bar: a note the print leaves plain because the signature alters it is engraved plain too, with the signature at the head of the bar;
- an accidental repeated or left out where it changes nothing that sounds (a courtesy accidental, a repeated accidental inside the bar);
- layout, spacing, beaming, stem directions, which voice a note is written in on its staff, the direction of rests, slurs, dynamics, hairpins, articulation, fingering, pedal marks, tempo and expression words, bar numbers;
- a tie arriving from the bar before or leaving for the next, which the engraving of one bar may not draw;
- a translation printed under the words in another language (often in italics), which the transcription leaves out on purpose;
- hyphens and extension lines between syllables, capital letters, punctuation, and the typography of an apostrophe.

Work staff by staff, top to bottom, note by note from the left, counting lines and spaces; do not judge by the overall look. Answer with one ```json block and nothing after it: a list with one object per bar asked, in order, each {"bar": N, "same": true or false, "differences": ["staff or words: what the print has, what the engraving has", ...]}. `same` is true only with an empty list. Report only what you can see clearly in the print; a mark you cannot make out is not a difference."""


def cut_bars(xml, out_dir):
    """Write out_dir/bNNN.musicxml for every measure number of the score:
    that measure of every part, the attributes in force at its head."""
    root = ET.fromstring(xml.split("?>", 1)[-1] if xml.startswith("<?xml") else re.sub(r"<!DOCTYPE[^>]*>", "", xml))
    os.makedirs(out_dir, exist_ok=True)
    for old in os.listdir(out_dir):
        # an earlier reading's bars: a bar that will not engrave now must not show its old picture
        if re.fullmatch(r"b.*\.(png|musicxml)", old):
            os.remove(os.path.join(out_dir, old))
    part_list = root.find("part-list")
    bars = {}  # number -> list of (part id, measure element)
    order = []
    for part in root.findall("part"):
        state = {"divisions": None, "key": None, "time": None, "staves": None, "clef": {}}
        for m in part.findall("measure"):
            m = copy.deepcopy(m)
            kids = [k for k in m if k.tag != "print"]
            # the bar's own opening attributes join what is in force
            if kids and kids[0].tag == "attributes":
                take(state, kids[0])
                kids = kids[1:]
            head = ET.Element("attributes")
            for tag in ("divisions", "key", "time", "staves"):
                if state[tag] is not None:
                    head.append(copy.deepcopy(state[tag]))
            for n in sorted(state["clef"]):
                head.append(copy.deepcopy(state["clef"][n]))
            new = ET.Element("measure", {k: v for k, v in m.attrib.items() if k in ("number", "implicit")})
            new.append(head)
            for k in kids:
                if k.tag == "direction":
                    continue  # tempo words, dynamics: not compared
                if k.tag == "attributes":
                    take(state, k)
                new.append(k)
            if m.get("number") not in bars:
                bars[m.get("number")] = []
                order.append(m.get("number"))
            bars[m.get("number")].append((part.get("id"), new))
    files = {}
    for number in order:
        score = ET.Element("score-partwise", {"version": "4.0"})
        score.append(copy.deepcopy(part_list))
        for pid, measure in bars[number]:
            p = ET.SubElement(score, "part", {"id": pid})
            p.append(measure)
        name = f"b{int(number):03d}.musicxml" if number.isdigit() else f"b{number}.musicxml"
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(score, encoding="unicode"))
        files[number] = os.path.join(out_dir, name[:-9] + ".png")
    return files


def take(state, attributes):
    for tag in ("divisions", "key", "time", "staves"):
        el = attributes.find(tag)
        if el is not None:
            state[tag] = el
    for c in attributes.findall("clef"):
        state["clef"][c.get("number", "1")] = c


def answers(text):
    m = re.findall(r"```(?:json)?\n(.*?)```", text, re.S)
    try:
        got = json.loads(m[-1] if m else text)
    except ValueError:
        return None
    if isinstance(got, dict):
        got = [got]
    if not isinstance(got, list):
        return None
    out = {}
    for item in got:
        if isinstance(item, dict) and "bar" in item:
            diffs = [str(d) for d in item.get("differences") or []]
            out[str(item["bar"])] = {"same": item.get("same") is True and not diffs, "differences": diffs}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work")
    ap.add_argument("header")
    ap.add_argument("reading")
    ap.add_argument("out")
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--only", help="these systems only, e.g. 3-5")
    ap.add_argument("--dry-run", action="store_true", help="engrave, send nothing")
    ap.add_argument("--via", choices=["api", "claude"],
                    default="api" if os.environ.get("ANTHROPIC_API_KEY") else "claude")
    a = ap.parse_args()

    header = open(a.header, encoding="utf-8").read()
    text = open(a.reading, encoding="utf-8").read()
    out_dir = os.path.join(a.work, "compare")
    files = cut_bars(ev.musicxml_of(a.reading), out_dir)
    r = subprocess.run(["node", at("transcribe-engrave-bars.mjs"), out_dir],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"engraving failed: {r.stderr.strip()[-400:]}")
    print(r.stdout.strip())
    systems = json.load(open(os.path.join(a.work, "systems.json")))
    only = [int(x) for x in a.only.split("-")] if a.only else [1, 10 ** 6]
    lo, hi = only[0], only[-1]
    result = json.load(open(a.out)) if os.path.exists(a.out) and a.only else {}
    system_prompt = [{"type": "text", "text": COMPARE, "cache_control": {"type": "ephemeral"}}]
    client = None
    if not a.dry_run and a.via == "api":
        import anthropic
        client = anthropic.Anthropic()
    total = 0.0
    for s in systems:
        if not lo <= s["system"] <= hi:
            continue
        names = reader.staff_names(header, s["staves"])
        first = s["bars"][0]
        content = [{"type": "text", "text":
                    f"Bars {s['bars'][0]} to {s['bars'][1]}. The staves of the print, top to bottom: {', '.join(names)}. "
                    f"The key signature in force is told with each bar."}]
        asked = []
        for crop in s["crops"]:
            for b in range(crop["bars"][0], crop["bars"][1] + 1):
                if crop["bars"][0] != crop["bars"][1]:
                    # a crop of several bars does not say which of them is meant
                    result[str(b)] = {"same": False, "unchecked": True,
                                      "differences": ["not compared: its crop holds several bars"]}
                    continue
                png = files.get(str(b))
                if not png or not os.path.exists(png):
                    result[str(b)] = {"same": False, "unchecked": True,
                                      "differences": ["not compared: the reading has no such bar, or it would not engrave"]}
                    continue
                asked.append(b)
                # the key with the bar's own change in (key_at counts the bars before)
                content.append({"type": "text", "text": f"Bar {b} (key signature in force: "
                                                        f"{reader.key_words(reader.key_at(header, text, b + 1))}), the print:"})
                content.append(reader.image_block(os.path.join(a.work, crop["file"])))
                content.append({"type": "text", "text": f"Bar {b}, the transcription engraved:"})
                content.append(reader.image_block(png))
        if a.dry_run or not asked:
            continue
        messages = [{"role": "user", "content": content}]
        got = None
        spent = 0.0
        for attempt in range(2):
            if a.via == "claude":
                answer, usage, c, stop = reader.ask_claude_cli(a.model, a.effort, COMPARE, messages)
            else:
                answer, usage, c, stop, _ = reader.ask_api(client, a.model, a.effort, system_prompt, messages)
            total += c
            spent += c
            with open(os.path.join(out_dir, "usage.jsonl"), "a") as f:
                f.write(json.dumps({"system": s["system"], "bars": asked, "cost": c, "stop": stop, "usage": usage}) + "\n")
            now = answers(answer)
            if now is not None and (got is None or len(now) >= len(got)):
                got = now
            if got is not None and all(str(b) in got for b in asked):
                break
        for b in asked:
            # a bar with no answer is not vouched for
            result[str(b)] = (got or {}).get(str(b)) or {"same": False, "unchecked": True,
                                                             "differences": ["not compared: no answer for this bar"]}
        faulted = [b for b in asked if not result[str(b)]["same"]]
        print(f"system {s['system']} bars {asked[0]}-{asked[-1]}: ${spent:.3f}, differs: {faulted or 'none'}", flush=True)
        json.dump(result, open(a.out, "w"), indent=1, ensure_ascii=False)
    if a.dry_run:
        return
    json.dump(result, open(a.out, "w"), indent=1, ensure_ascii=False)
    n = sum(1 for v in result.values() if not v["same"])
    print(f"{a.out}: {n} of {len(result)} bars differ; ${total:.2f} this run")


if __name__ == "__main__":
    main()
