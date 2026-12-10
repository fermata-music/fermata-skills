#!/usr/bin/env python3
"""How far readings that agree can be trusted, measured against a checked
key (Fermata's docs/transcribing.md, "Towards a reading to trust").

  transcribe-agree.py KEY READING [READING ...] [--compare JSON] [--heard] [--what notes|words]
                      [--json OUT]

Each READING (.fmn or .musicxml) and the KEY are cut into units, a bar of
a part: its notes (onset, pitch, length, staff; --heard leaves the staff
out, a piano note counting in either hand) and its words. For every set of
the readings it prints on how many units they all agree and how many of
those agreements are right by the key, and the same by whole bars (every
part). --compare takes transcribe-compare.py's verdicts on the FIRST
reading: how many of its bars the comparison passes, and how many of the
passed and of the faulted bars are right. Several songs: run it per song
with --json and add the counts (the counts are in the JSON).
"""
import argparse
import collections
import importlib.util
import itertools
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
# the skill's own scripts, which these measure (research/ is not shipped with the plugin)
PIPELINE = os.path.join(os.path.dirname(HERE), "plugins", "scan-to-score", "skills", "scan-to-score", "scripts")


def at(file):
    """A script of the pipeline's, else one of research/'s."""
    return os.path.join(PIPELINE if os.path.exists(os.path.join(PIPELINE, file)) else HERE, file)
spec = importlib.util.spec_from_file_location("transcribe_eval", at("transcribe-eval.py"))
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


def units(path, heard, what="all"):
    """{(bar, part): a hashable of its notes and words}"""
    notes, words = ev.read(ev.musicxml_of(path))
    out = collections.defaultdict(lambda: [collections.Counter(), []])
    for (bar, pid, staff), cnt in notes.items():
        for k, n in cnt.items():
            out[(bar, pid)][0][k if heard else k + (staff,)] += n
    for pid, ws in words.items():
        for bar, onset, text in ws:
            out[(bar, pid)][1].append((onset, text))
    return {k: (frozenset(v[0].items()) if what != "words" else frozenset(),
                tuple(sorted(v[1])) if what != "notes" else ()) for k, v in out.items()}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("key")
    ap.add_argument("readings", nargs="+")
    ap.add_argument("--compare")
    ap.add_argument("--heard", action="store_true")
    ap.add_argument("--what", choices=["all", "notes", "words"], default="all",
                    help="compare the notes alone or the words alone (a key that modernises the print's spelling)")
    ap.add_argument("--json")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    key = units(a.key, a.heard, a.what)
    reads = [units(r, a.heard, a.what) for r in a.readings]
    empty = (frozenset(), ())
    all_units = sorted(set(key) | {k for r in reads for k in r}, key=lambda k: (ev.bar_key(k[0]), k[1]))
    bars = sorted({k[0] for k in all_units}, key=ev.bar_key)
    by_bar = collections.defaultdict(list)
    for k in all_units:
        by_bar[k[0]].append(k)
    result = {"units": len(all_units), "bars": len(bars), "sets": {}}
    say = (lambda *x: None) if a.quiet else print
    say(f"{len(all_units)} units (a bar of a part), {len(bars)} bars")
    for n in range(1, len(reads) + 1):
        for combo in itertools.combinations(range(len(reads)), n):
            agree = [k for k in all_units if len({reads[i].get(k, empty) for i in combo}) == 1]
            right = [k for k in agree if reads[combo[0]].get(k, empty) == key.get(k, empty)]
            bar_agree = [b for b in bars if all(k in set(agree) for k in by_bar[b])]
            bar_right = [b for b in bar_agree if all(k in set(right) for k in by_bar[b])]
            name = "+".join(str(i + 1) for i in combo)
            result["sets"][name] = {"agree": len(agree), "right": len(right),
                                    "bars_agree": len(bar_agree), "bars_right": len(bar_right)}
            pct = lambda x, y: f"{100 * x / y:.1f}%" if y else "-"
            say(f"readings {name:8s} agree on {len(agree):4d} units ({pct(len(agree), len(all_units))}), "
                f"{pct(len(right), len(agree))} of them right; "
                f"on {len(bar_agree):3d} whole bars, {pct(len(bar_right), len(bar_agree))} right")
    if a.compare:
        verdict = json.load(open(a.compare))
        first = reads[0]
        ok = lambda b: all(first.get(k, empty) == key.get(k, empty) for k in by_bar[b])
        passed = [b for b in bars if verdict.get(b, {}).get("same")]
        # a bar with no verdict, or one the comparison could not judge, is neither
        faulted = [b for b in bars if b in verdict and not verdict[b].get("same") and not verdict[b].get("unchecked")]
        agreed = [b for b in bars if all(len({r.get(k, empty) for r in reads}) == 1 for k in by_bar[b])]
        both = [b for b in passed if b in set(agreed)]
        c = {"passed": len(passed), "passed_right": sum(map(ok, passed)),
             "faulted": len(faulted), "faulted_right": sum(map(ok, faulted)),
             "passed_and_agreed": len(both), "passed_and_agreed_right": sum(map(ok, both))}
        result["compare"] = c
        say(f"the comparison passes {c['passed']} bars of the first reading, {c['passed_right']} of them right; "
            f"faults {c['faulted']}, {c['faulted_right']} of them right all the same; "
            f"passed and all readings agreeing: {c['passed_and_agreed']}, {c['passed_and_agreed_right']} right")
    if a.json:
        json.dump(result, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
