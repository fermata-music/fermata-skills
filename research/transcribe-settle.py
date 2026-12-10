#!/usr/bin/env python3
"""Settle the bars two readings disagree on, by the model
(Fermata's docs/transcribing.md, "Reading by the API").

  transcribe-settle.py WORK FIRST.fmn SECOND.fmn OUT.fmn [--via claude|api]
                       [--model M] [--effort E] [--retries N] [--dry-run]

FIRST is the reading to keep (with its words and marks), SECOND another
reading of the same bars: a second model reading, or Audiveris's through
transcribe-xml2fmn.py (with --compare its MusicXML, since a draft need not
compile). The bars whose notes differ (as transcribe-eval.py
compares them) are put to the model a system at a time: those bars'
crops from WORK (transcribe-guide.py bars), both readings of each, and
the bar before. Its answer replaces FIRST's bars, compiled at once; an
answer the compiler refuses goes back once with the compiler's words,
and FIRST's bars stay where it is still refused. Usage and cost go to
WORK/settle/usage.jsonl.
"""
import argparse
import collections
import importlib.util
import json
import os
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
evaluator = module("transcribe_eval", "transcribe-eval.py")

SETTLE = """Two readings of the same printed bars disagree. For each bar asked, look at its crop (every line and space of each staff is named in the margins: read each notehead's pitch against those names) and write the bar as printed: take whichever reading is right in each place, or correct both. The first reading's words, slurs, dynamics and marks are usually right; the second may have none. Write every staff line of each bar, and only the bars asked, each starting `bar N` as given, in one ```fmn block."""


def disagreeing(first_path, second_path):
    """The bars whose notes (onset, pitch, length, ties) differ between the
    two readings. Which voice a note is in, rests and spaces are not compared."""
    n1, _ = evaluator.read(evaluator.musicxml_of(first_path), ties=True)
    n2, _ = evaluator.read(evaluator.musicxml_of(second_path), ties=True)
    bars = set()
    for k in set(n1) | set(n2):
        if n1.get(k, collections.Counter()) != n2.get(k, collections.Counter()):
            try:
                bars.add(int(k[0]))
            except ValueError:
                print(f"bar {k[0]!r} disagrees but has no number to find its system by; left as it is")
    return bars


def line_names(block):
    return {l.split(":", 1)[0].strip() for l in block.splitlines()[1:] if ":" in l and not l.strip().startswith("#")}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work")
    ap.add_argument("first")
    ap.add_argument("second")
    ap.add_argument("out")
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--compare", help="the second reading's MusicXML to find the disagreements by "
                                      "(Audiveris's own, where its .fmn draft does not compile)")
    ap.add_argument("--via", choices=["api", "claude"],
                    default="api" if os.environ.get("ANTHROPIC_API_KEY") else "claude")
    a = ap.parse_args()

    systems = json.load(open(os.path.join(a.work, "systems.json")))
    first_text = open(a.first, encoding="utf-8").read()
    second_bars = reader.bars_of(open(a.second, encoding="utf-8").read())
    head = first_text[: first_text.index("\nbar ") + 1]
    bars = reader.bars_of(first_text)
    flagged = disagreeing(a.first, a.compare or a.second)
    print(f"{len(flagged)} bars disagree: {sorted(flagged)}")
    log_dir = os.path.join(a.work, "settle")
    os.makedirs(log_dir, exist_ok=True)
    system_text = reader.INSTRUCTIONS + "\n\n" + SETTLE + "\n\n" + reader.format_reference()
    system_prompt = [{"type": "text", "text": system_text, "cache_control": {"type": "ephemeral"}}]
    client = None
    if not a.dry_run and a.via == "api":
        import anthropic
        client = anthropic.Anthropic()

    def assemble():
        return head + "\n" + "\n\n".join(bars[b] for b in sorted(bars)) + "\n"

    total = 0.0
    for s in systems:
        first, last = s["bars"]
        asked = [b for b in range(first, last + 1) if b in flagged]
        if not asked:
            continue
        before = bars.get(asked[0] - 1, "(none)")
        ask = (f"The transcription's header:\n```fmn\n{head}```\n\nThe bar before bar {asked[0]}:\n```fmn\n{before}\n```\n\n"
               f"Bars to settle: {', '.join(map(str, asked))}. The staves, top to bottom: "
               f"{', '.join(reader.staff_names(head, s['staves']))}.")
        content = [{"type": "text", "text": ask}]
        for b in asked:
            crop = next((c for c in s["crops"] if c["bars"][0] <= b <= c["bars"][1]), None)
            content.append({"type": "text", "text": f"Bar {b}. First reading:\n```fmn\n{bars.get(b, '')}\n```\n"
                                                    f"Second reading:\n```fmn\n{second_bars.get(b, '(none)')}\n```\nThe crop:"})
            if crop:
                content.append(reader.image_block(os.path.join(a.work, crop["file"])))
        if a.dry_run:
            print(f"system {s['system']}: bars {asked}")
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
            got = reader.bars_of(reader.fmn_block(answer))
            error = None
            for b in asked:
                if b not in got:
                    continue
                lines = got[b].splitlines()
                # the system breaks stay where the first reading has them
                head_line = f"bar {b}" + (" system" if (kept[b] or "").split("\n", 1)[0].endswith(" system") else "")
                block = "\n".join([head_line] + lines[1:])
                if kept[b] is not None:
                    lost = line_names(kept[b]) - line_names(block)
                    if lost:
                        error = f"bar {b} leaves out the line(s) {', '.join(sorted(lost))}: write every line of the bar"
                bars[b] = block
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
            print(f"system {s['system']}: kept the first reading's bars {asked}")
    if a.dry_run:
        return
    text = assemble()
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(text)
    error = reader.compile_text(text)
    if error:
        sys.exit(f"{a.out} does not compile:\n{error}")
    print(f"{a.out}: compiles; ${total:.2f} this run ({log_dir}/usage.jsonl)")


if __name__ == "__main__":
    main()
