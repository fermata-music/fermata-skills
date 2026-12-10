#!/usr/bin/env python3
"""Read again, by the model, the bars where a reading's pitches have no
notehead on the page (Fermata's docs/transcribing.md, "Checking a reading against the
page").

  transcribe-recheck.py WORK HEADER.fmn READING.fmn OUT.fmn --omr BOOK.omr
                        [--via claude|api] [--model M] [--effort E]
                        [--retries N] [--dry-run]
  transcribe-recheck.py WORK HEADER.fmn READING.fmn OUT.fmn --compare VERDICTS.json

transcribe-verify.py finds the bars and staves where a note of READING has
no notehead at its line or space (the noteheads Audiveris found, BOOK being
the project the crops of WORK were cut from). Those bars are put to the
model a system at a time: each bar's crop, the reading of it, and the
evidence (on which staff, the notes written where the page has no head, and
the lines and spaces it has heads on). The model writes those bars again;
its answer replaces READING's bars where it compiles with the rest, and
READING's bars stay where it is still refused. The program misses some
heads (on ledger lines, in chords), so the model is told to keep a note it
sees on the page. With --compare the bars are those transcribe-compare.py
faulted (the reading engraved and set beside the scan), and the evidence is
the differences it listed. Usage and cost go to WORK/recheck/usage.jsonl.
"""
import argparse
import importlib.util
import json
import os
import re
import sys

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
verify = module("transcribe_verify", "transcribe-verify.py")

RECHECK = """A reading of these bars was checked against the page by a program that finds the noteheads and their lines and spaces. In each bar asked, some notes were written at a line or space where the program found no notehead. For each bar: look at its crop again (every line and space of each staff is named in its margins), find each note named, and write the bar again as printed. A note read a line or a space off is the usual cause: correct it. The program misses some noteheads (on ledger lines, inside chords, in a clef it misread), so a note you clearly see where it was written stays. Change nothing else that is right: words, rhythm, slurs and marks as they were unless they too are wrong. Write every staff line of each bar, and only the bars asked, each starting `bar N` as given, in one ```fmn block."""


COMPARED = """A reading of these bars was engraved and compared with the print, bar by bar, by another reader, who listed what differs in each bar asked. For each bar: look at its crop again (every line and space of each staff is named in its margins), check each difference listed against the print, and write the bar again as printed. The other reader is usually right about a difference but may be wrong, and describes it loosely: the print decides. Change nothing else that is right. Write every staff line of each bar, and only the bars asked, each starting `bar N` as given, in one ```fmn block."""


def heads_of(block):
    """What starts each line of a bar after its `bar` line: `V`, `V lyrics`,
    `P.1/2`, `key`, `tempo` ... (a comment is no line)."""
    out = set()
    for line in block.splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        out.add(line.split(":", 1)[0].strip() if ":" in line.split()[0] or ":" in line else line.split()[0])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work")
    ap.add_argument("header")
    ap.add_argument("reading")
    ap.add_argument("out")
    ap.add_argument("--omr")
    ap.add_argument("--compare", help="transcribe-compare.py's verdicts on READING: read again the bars it faulted")
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--via", choices=["api", "claude"],
                    default="api" if os.environ.get("ANTHROPIC_API_KEY") else "claude")
    a = ap.parse_args()

    header = open(a.header, encoding="utf-8").read()
    text = open(a.reading, encoding="utf-8").read()
    head = text[: text.index("\nbar ") + 1]
    bars = reader.bars_of(text)
    if a.compare:
        verdicts = json.load(open(a.compare))
        systems = json.load(open(os.path.join(a.work, "systems.json")))
        faulted = [(s, b) for s in systems for b in range(s["bars"][0], s["bars"][1] + 1)
                   if str(b) in verdicts and not verdicts[str(b)]["same"]]
        absent = [b for _, b in faulted if b not in bars]
        if absent:
            print(f"bars {absent} are faulted but not in the reading: read those systems first (transcribe-read.py --only)")
        # a bar the comparison could not judge has no difference to show: it is read again as printed
        flags = [{"bar": str(b), "system": s["system"],
                  "differences": [] if verdicts[str(b)].get("unchecked") else verdicts[str(b)]["differences"]}
                 for s, b in faulted if b in bars]
    elif a.omr:
        flags, _, systems = verify.check(a.work, a.reading, a.omr)
    else:
        sys.exit("give --omr BOOK (the notehead check) or --compare VERDICTS.json")
    by_system = {}
    for f in flags:
        by_system.setdefault(f["system"], []).append(f)
    print(f"{len({f['bar'] for f in flags})} bars flagged in {len(by_system)} systems")
    log_dir = os.path.join(a.work, "recheck")
    os.makedirs(log_dir, exist_ok=True)
    system_text = reader.INSTRUCTIONS + "\n\n" + (COMPARED if a.compare else RECHECK) + "\n\n" + reader.format_reference()
    system_prompt = [{"type": "text", "text": system_text, "cache_control": {"type": "ephemeral"}}]
    client = None
    if not a.dry_run and a.via == "api":
        import anthropic
        client = anthropic.Anthropic()

    def assemble():
        return head + "\n" + "\n\n".join(bars[b] for b in sorted(bars)) + "\n"

    total = 0.0
    for s in systems:
        sf = by_system.get(s["system"])
        if not sf:
            continue
        asked = sorted({int(f["bar"]) for f in sf})
        names = reader.staff_names(header, s["staves"])
        before = bars.get(asked[0] - 1, "(none)")
        ask = (f"The transcription's header:\n```fmn\n{header}```\n\nThe bar before bar {asked[0]}:\n```fmn\n{before}\n```\n\n"
               f"Bars to read again: {', '.join(map(str, asked))}. The staves, top to bottom: {', '.join(names)}. "
               f"The key signature in force at bar {asked[0]}: "
               f"{reader.key_words(reader.key_at(header, text, asked[0]))}.")
        content = [{"type": "text", "text": ask}]
        for b in asked:
            evidence = []
            for f in sf:
                if int(f["bar"]) == b and "differences" in f:
                    evidence.append("the differences listed: " + " | ".join(f["differences"]) if f["differences"]
                                    else "it could not be compared, no difference is listed: read it again as printed")
                elif int(f["bar"]) == b:
                    staff = names[f["staff"]] if f["staff"] < len(names) else f"staff {f['staff'] + 1}"
                    evidence.append(f"on {staff}, written with no notehead at its line or space: "
                                    f"{' '.join(f['missing'])}; the program found noteheads at the lines and "
                                    f"spaces named {' '.join(f['heads']) or '(none)'}")
            crop = next((c for c in s["crops"] if c["bars"][0] <= b <= c["bars"][1]), None)
            content.append({"type": "text", "text": f"Bar {b}, as read:\n```fmn\n{bars.get(b, '')}\n```\n"
                                                    f"The check: " + "; ".join(evidence) + ".\nThe crop:"})
            if crop:
                content.append(reader.image_block(os.path.join(a.work, crop["file"])))
        if a.dry_run:
            print(f"system {s['system']}: bars {asked}")
            for item in content:
                if item["type"] == "text":
                    print("  " + item["text"].splitlines()[0][:150] if item["text"].startswith("Bar ") else "", end="")
                    if item["text"].startswith("Bar "):
                        print("\n    " + item["text"].split("The check: ")[1].splitlines()[0][:220])
            continue
        messages = [{"role": "user", "content": content}]
        kept = {b: bars.get(b) for b in asked}
        for attempt in range(a.retries + 1):
            if a.via == "claude":
                answer, usage, c, stop = reader.ask_claude_cli(a.model, a.effort, system_text, messages)
                sent_back = None
            else:
                answer, usage, c, stop, sent_back = reader.ask_api(client, a.model, a.effort, system_prompt, messages)
            total += c
            with open(os.path.join(log_dir, "usage.jsonl"), "a") as f:
                f.write(json.dumps({"system": s["system"], "bars": asked, "attempt": attempt, "cost": c,
                                    "stop": stop, "usage": usage}) + "\n")
            # every fenced block of the answer: a bar a block is an answer too
            blocks = re.findall(r"```(?:fmn)?\n(.*?)```", answer, re.S)
            got = {}
            for block in blocks or [reader.fmn_block(answer)]:
                got.update(reader.bars_of(block))
            error = None
            if stop == "max_tokens":
                error = "the answer was cut off at the token limit before it ended"
            unanswered = [b for b in asked if b not in got]
            if unanswered and not error:
                print(f"system {s['system']}: bars {unanswered} not in the answer; kept as read", flush=True)
            for b in asked:
                if b not in got or error:
                    continue
                lines = got[b].splitlines()
                old = kept[b] or f"bar {b}"
                # every line the reading had: a line left out of the answer
                # would rest that staff or lose its words without a word
                lost = heads_of(old) - heads_of(got[b])
                if lost:
                    error = f"bar {b} leaves out the line(s) {', '.join(sorted(lost))}: write every line of the bar"
                    continue
                # the bar's head line as the reading has it (system, pickup, short, page)
                bars[b] = "\n".join([old.split("\n", 1)[0]] + lines[1:])
            error = error or reader.compile_text(assemble())
            print(f"system {s['system']} bars {asked} attempt {attempt + 1}: ${c:.3f}, "
                  f"{'ok' if not error else 'refused: ' + error.splitlines()[-1][:150]}", flush=True)
            if not error:
                break
            for b, block in kept.items():
                if block is None:
                    bars.pop(b, None)
                else:
                    bars[b] = block
            again = f"The compiler refused it:\n{error}\nWrite bars {', '.join(map(str, asked))} again, whole."
            if sent_back is not None:
                messages = messages + [{"role": "assistant", "content": sent_back}, {"role": "user", "content": again}]
            else:
                messages = [{"role": "user", "content": content + [{"type": "text", "text":
                            f"An earlier answer was:\n```fmn\n{reader.fmn_block(answer)}```\n" + again}]}]
        else:
            print(f"system {s['system']}: kept the reading's bars {asked}")
    if a.dry_run:
        return
    out = assemble()
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(out)
    error = reader.compile_text(out)
    if error:
        sys.exit(f"{a.out} does not compile:\n{error}")
    print(f"{a.out}: compiles; ${total:.2f} this run ({log_dir}/usage.jsonl)")


if __name__ == "__main__":
    main()
