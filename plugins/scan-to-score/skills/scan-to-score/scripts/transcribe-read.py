#!/usr/bin/env python3
"""The reading step of a hand transcription, done by the Claude API one system
at a time (docs/transcribing.md, "Reading by the API").

  transcribe-read.py WORK_DIR HEADER.fmn OUT.fmn [--model M] [--effort E]
                     [--retries N] [--only A-B] [--dry-run] [--draft D.fmn]
                     [--via api|claude|batch]

WORK_DIR is what `transcribe-guide.py bars` wrote: systems.json and each
system's crops, the staves' lines and spaces named. HEADER.fmn is the
transcription's head, written by hand: metadata, parts, key, time, clefs and
tempo, no bars. For each system the script sends one request holding only the
format's reference, the header, the bar before the system (for ties, slurs and
words running on) and that system's crops, so every request is a few thousand
tokens however long the piece; the format's reference is cached across the
systems. Each answer is compiled with the skill's `fmn` straight away;
an answer the compiler refuses goes back with the compiler's words, up to
--retries times (default 1); a tie an earlier system left open onto a
note this one does not start with is taken away from the earlier bar. Each
accepted system is kept in WORK_DIR/read/,
so a run that stops resumes where it stopped (--only re-reads a span of
systems). The cost of every call, from its usage, goes to
WORK_DIR/read/usage.jsonl and a total is printed.

Two routes to the model (--via): `api`, the Messages API through the SDK,
with ANTHROPIC_API_KEY in the environment; or `claude`, one `claude -p` per
request on whatever account Claude Code is signed in with, run from an empty
directory with no tools, no MCP servers, no settings, no skills and this
script's own system prompt, so a request holds only what is sent (a test
crop: 1.9k tokens in). The default is `api` where the key is set, else
`claude`. --dry-run sends nothing and prints what each request would hold.

A fourth, `--via agent`, asks no model itself: for a session that reads
with its own subagents (the transcription skill in Claude Code). Each run
takes one step. With no answer waiting it writes the next system's request
to WORK/ask/sNN.md (the instructions, the format, the system's question and
its crops' paths, and where to write the answer) and exits with status 3
after a line `ASK system N ...`; with the answer written
(WORK/ask/sNN.answer.fmn) it compiles it and says `ACCEPTED system N`, then
goes on to the next system's request, or says `REFUSED system N ...` with
the compiler's words added to the request (--retries times, then as any
refused system). The subagent and the session run the same command.

A third route, `--via batch`, is the Message Batches API at half price for
a piece nobody waits on: every system not yet kept goes in one batch (the
answers within the hour as a rule, a day at most), each told the bar
before it and the key as the --draft has them, since the systems before it
are read at the same time; the answers are then compiled in order, and one
the compiler refuses, or one told a key the bars before it turned out to
change, is asked again in the next batch (--retries of them) with the true
bar before it. Answers are kept, so a run that stops resumes, and a system
waiting on an earlier one's second round is not paid for twice. Its
rounds are tested with replayed answers; against the live endpoint it is
untried (2026-11-24: no API key where it was written).

Needs `pip install anthropic==2.6.0`.
"""
import argparse
import base64
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)

# $ per million tokens: input, output, cache read, cache write (5 min).
# From the claude-api reference of 2026-11-03; check the pricing page when they change.
PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 0.20, 10.00),
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
}

# errors that are only errors once the piece is whole: something left open
# at the end of the bars read so far
OPEN_AT_END = ("never lands", "never ends", "is never closed")

INSTRUCTIONS = """You transcribe printed music into Fermata's text format (.fmn) from scans.

You are given one system of a public-domain score as crops of one or two bars. Each crop names every line and space of each staff in its margins (red: lines, blue: spaces): read every notehead's pitch against those names, not by counting lines. The names follow the clef found in force where the crop starts, and can be wrong: a clef printed on a staff (at the system's start, or a small one changing it within or just before the bar) overrides them, and that staff is read by the printed clef, its change written in the bar (`\\clef:bass`). The format's reference follows.

Rules:
- Write only the bars asked for, each starting `bar N`, the first with ` system` after its number. No header, no parts, no comments about the work.
- Pitches are absolute: write the accidental the key signature or an earlier accidental in the bar gives each note (in B flat major a B is `bf4` unless a natural is printed or in force).
- Every voice line must fill its bar exactly. Count the beats before you answer.
- A staff with two voices (stems up and down at once) gets two lines, `P.1:` and `P.1/2:`; use `s` for time one voice leaves empty.
- Write the words exactly as printed under the voice, every verse in the part's language (its `lang=` in the header): the first verse as `V lyrics:`, the second as `V lyrics2:`, and so on, top to bottom, each line one token per sung note; a line in another language (a translation printed under the original) is left out. In each line: `sa-` continues a word, `_` holds the syllable before over this note, `*` is a note without a syllable. A note reached by a tie takes no token. Two syllables on one note joined by an elision mark are `sa_è`.
- Keep slurs, ties, staccato dots, accents, fermatas, trills, grace notes (`g:` before the note, with its own duration), dynamics (`\\p`, `\\fp`, hairpins `\\<` `\\>` closed by `\\!`) and printed words such as instrument cues (`^"Fl."`) or `rit.`.
- A slur or tie that continues from the bar before is closed on its note here with `)`.
- Answer with the bars in one ```fmn block and nothing after it.
"""


def format_reference():
    """The format's reference (copyist's spec, pinned with the compiler: references/format.md), so the
    prompt and the documentation are one text. FMN_FORMAT names another copy."""
    text = open(os.environ.get("FMN_FORMAT") or os.path.join(SKILL, "references", "format.md"), encoding="utf-8").read()
    start = text.index("## The format")
    return text[start:]


def compiler():
    """The .fmn compiler: FMN_COMPILER, else the one score.py finds (the skill's pinned `fmn`)."""
    if os.environ.get("FMN_COMPILER"):
        return [os.environ["FMN_COMPILER"]]
    spec = importlib.util.spec_from_file_location("scan_to_score", os.path.join(HERE, "score.py"))
    score = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(score)
    found = score.compiler()
    if not found:
        sys.exit("no .fmn compiler: run `score.py check --install`, or set FMN_COMPILER")
    return [found]


def compile_text(text):
    """Compile .fmn text; the compiler's error or None."""
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "t.fmn")
        with open(src, "w", encoding="utf-8") as f:
            f.write(text)
        r = subprocess.run(compiler() + ["transcribe", src, "--out", os.path.join(d, "t.musicxml")],
                           capture_output=True, text=True)
        if r.returncode == 0:
            return None
        err = (r.stderr or r.stdout).strip().splitlines()
        err = "\n".join(l for l in err if not l.startswith("warning:"))[-1500:]
        # the piece is not whole yet: its last bar so far is no short last bar
        return err.replace("; a short last bar says `short`", "")


def fmn_block(answer):
    m = re.search(r"```(?:fmn)?\n(.*?)```", answer, re.S)
    body = m.group(1) if m else answer
    lines = body.strip().splitlines()
    for i, l in enumerate(lines):
        if l.strip().startswith("bar "):
            return "\n".join(lines[i:]).strip() + "\n"
    return body.strip() + "\n"


def bars_of(text):
    """The bar blocks of .fmn text by bar number."""
    out = {}
    for block in re.split(r"\n(?=bar \d+)", text):
        m = re.match(r"bar (\d+)", block)
        if m:
            out[int(m.group(1))] = block.strip()
    return out


def last_bar(text):
    i = text.rfind("\nbar ")
    return text[i + 1 :] if i >= 0 else ""


def staff_names(header, staves):
    """Which declared staff each printed staff is, top to bottom: the parts in
    order, each part's staves; a system with fewer staves than the parts have
    leaves out the top ones (a voice not printed while it rests)."""
    names = []
    for line in header.splitlines():
        m = re.match(r"\s*part\s+(\S+)\s+\"[^\"]*\"(.*)", line)
        if not m:
            continue
        pid, opts = m.group(1), m.group(2)
        n = 2 if "piano" in opts.split() else 1
        sm = re.search(r"staves=(\d+)", opts)
        if sm:
            n = int(sm.group(1))
        names += [pid] if n == 1 else [f"{pid}.{k}" for k in range(1, n + 1)]
    return names[len(names) - staves :]


CLEF_NAME = {"T": "treble", "B": "bass", "S": "soprano", "A": "alto", "N": "tenor"}


def key_words(fifths):
    """A key signature in words, with the notes it alters: what the reader
    must apply to every note the signature covers."""
    if fifths == 0:
        return "no sharps or flats"
    order = "FCGDAEB" if fifths > 0 else "BEADGCF"
    sign = "♯" if fifths > 0 else "♭"
    notes = order[:abs(fifths)]
    return (f"{abs(fifths)} {'sharp' if fifths > 0 else 'flat'}{'s' if abs(fifths) > 1 else ''} "
            f"({' '.join(n + sign for n in notes)}): every {', '.join(notes)} is "
            f"{'sharp' if fifths > 0 else 'flat'} unless an accidental in the bar says otherwise")


def key_at(header, text, bar):
    """The key signature in force at a bar: the header's, or the last `key`
    statement of a bar already transcribed before it."""
    m = re.search(r"^key\s+(-?\d+)", header, re.M)
    fifths = int(m.group(1)) if m else 0
    for b, block in bars_of(text).items():
        if b < bar:
            for k in re.findall(r"^key\s+(-?\d+)", block, re.M):
                fifths = int(k)
    return fifths


def same_voice(name):
    """A voice as the compiler says it (`P.2/1`, `V/1`) and as a line heads it (`P.2`, `V`), made one."""
    part, _, n = name.partition("/")
    return part, n or "1"


def voice_of_line(source, error):
    """The voice whose line the compiler's `line N` points at, or None: where
    the refusal names no voice, the note it stopped at says which voice's tie
    is the open one."""
    m = re.search(r"\bline (\d+)", error or "")
    lines = source.split("\n")
    if not m or not 0 < int(m.group(1)) <= len(lines):
        return None
    head = re.match(r"\s*(\S+?):", lines[int(m.group(1)) - 1])
    return head.group(1) if head and "lyrics" not in head.group(1) else None


MARKS = r"(?:[()\[\]]|-(?:[a-z]+|[.>_^']))*"  # what may stand between a note's duration and its tie


def untie(text, bar, pitch, voice=None):
    """The text with the tie on `pitch` left open in bar `bar` taken away, or
    None where there is none: a tie an earlier system left open onto a note
    the next bar does not start with. The open tie is on the pitch's last
    note in its voice's line (an earlier one is tied within the bar); `voice`
    (`P.1/2`) names the line when the compiler said it, else the first line
    whose last such note is tied. A tie on a whole chord (`<e2 g2>/4~`)
    becomes ties on its other notes."""
    m = re.search(rf"(?ms)^bar {bar}\b.*?(?=^bar |\Z)", text)
    if not m:
        return None
    lines = m.group(0).split("\n")
    p = re.escape(pitch)
    note = re.compile(rf"(?<![a-z0-9:<]){p}(?![0-9a-z])(?:/[0-9]+\.*)?{MARKS}(~?)")
    chord = re.compile(rf"<([^<>]*)>((?:/[0-9]+\.*)?{MARKS})(~?)")
    member = re.compile(rf"(?<![a-z0-9:]){p}(?![0-9a-z])(~?)")
    for k, line in enumerate(lines):
        head = re.match(r"\s*(\S+?):", line)
        if not head or "lyrics" in line.split(":")[0] or (voice and same_voice(head.group(1)) != same_voice(voice)):
            continue
        last = None  # (where it starts, how to write the line without its tie), of the pitch's last note
        inside = [(c.start(), c.end()) for c in chord.finditer(line)]
        for n in note.finditer(line):
            if any(lo <= n.start() < hi for lo, hi in inside):
                continue  # a chord's note: read with its chord below
            cut = line[:n.start(1)] + line[n.end(1):] if n.group(1) else None
            last = max(last or (-1, None), (n.start(), cut), key=lambda x: x[0])
        for c in chord.finditer(line):
            inner = member.search(c.group(1))
            if not inner:
                continue
            cut = None
            if c.group(3):  # the whole chord tied: the tie stays on its other notes
                rest = " ".join(t if re.fullmatch(rf"{p}~?", t) else t.rstrip("~") + "~" for t in c.group(1).split())
                rest = re.sub(rf"(?<![a-z0-9:]){p}~", pitch, rest)
                cut = line[:c.start()] + f"<{rest}>{c.group(2)}" + line[c.end():]
            elif inner.group(1):
                at = c.start(1) + inner.start(1)
                cut = line[:at] + line[at + 1:]
            last = max(last or (-1, None), (c.start(), cut), key=lambda x: x[0])
        if last and last[1] is not None:
            lines[k] = last[1]
            return text[:m.start()] + "\n".join(lines) + text[m.end():]
    return None


def cost(model, usage):
    i, o, r, w = PRICES.get(model, PRICES["claude-opus-5-5"])
    g = lambda k: usage.get(k) or 0
    return (g("input_tokens") * i + g("output_tokens") * o
            + g("cache_read_input_tokens") * r + g("cache_creation_input_tokens") * w) / 1e6


def checked(text, bars):
    """Compile the piece so far; the compiler's refusal, or None. Something
    left open at its end is no refusal while the piece goes on, but only when
    it was opened in `bars` (the system just read): one opened earlier and
    never closed is that earlier system's fault, reported as soon as seen."""
    error = compile_text(text)
    if error and bars and any(k in error for k in OPEN_AT_END):
        m = re.search(r"from bar (\d+)", error)
        if m and bars[0] <= int(m.group(1)) <= bars[1]:
            return None
    return error


def ask_claude_cli(model, effort, system, messages):
    """One request through `claude -p`: the answer's text, its usage, its
    cost as the CLI counts it, and how it stopped."""
    with tempfile.TemporaryDirectory() as d:
        line = json.dumps({"type": "user", "message": messages[-1]}) + "\n"
        r = subprocess.run(
            # by its full path: on Windows `claude` is a .cmd, which is not found by its bare name
            [shutil.which("claude") or "claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
             "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
             "--no-session-persistence", "--system-prompt", system, "--model", model, "--effort", effort],
            input=line, capture_output=True, text=True, cwd=d, timeout=1800)
    result = None
    for l in r.stdout.splitlines():
        try:
            ev = json.loads(l)
        except ValueError:
            continue
        if ev.get("type") == "result":
            result = ev
    if result is None or result.get("is_error"):
        sys.exit(f"claude -p failed: {(result or {}).get('result') or r.stderr.strip()[-800:]}")
    return (result.get("result") or "", result.get("usage") or {}, float(result.get("total_cost_usd") or 0.0),
            result.get("stop_reason") or result.get("subtype"))


def ask_api(client, model, effort, system, messages):
    """One request through the SDK, streamed so a long thought is not cut
    off: the answer's text, its usage, its cost at the price of the model
    that answered, how it stopped, and the content to send back."""
    with client.beta.messages.stream(
        model=model,
        max_tokens=64000,
        system=system,
        messages=messages,
        output_config={"effort": effort},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        r = stream.get_final_message()
    usage = r.usage.model_dump() if hasattr(r.usage, "model_dump") else dict(r.usage)
    answer = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    stop = r.stop_reason
    if stop == "refusal":
        sys.exit(f"the model declined ({r.stop_details})")
    return answer, usage, cost(r.model, usage), stop, r.content


def read_in_batches(a, systems, header, draft, system_text, system_prompt, read_dir, request_for, log, only):
    """The systems not yet kept, read through the Message Batches API at
    half price: every one in a first batch, each told the bar before it and
    the key in force as the draft has them (the systems before it are read
    at the same time); then in order, each answer compiled with what is
    kept before it. One the compiler refuses is asked again in the next
    batch with the true bar before it, the answer and the refusal, and with
    it every later answer that was told another key than the readings now
    at hand give. Answers are kept (sNN.batch.json, with the model and
    effort that gave them), and a batch still out is written down
    (batch.pending.json) and waited for again by a run that was stopped,
    so nothing is paid for twice. Returns the cost. What is left without a
    kept reading after the rounds has its .error written (and its
    .refused.fmn where there was an answer), as in the other modes. (An
    earlier system's tie that nothing continues is not taken away here, as
    the one-by-one modes do: it is a refusal.)"""
    client = None
    if not a.replay:
        import anthropic
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request
        client = anthropic.Anthropic()
    by_n = {s["system"]: s for s in systems}
    path = lambda n, ext: os.path.join(read_dir, f"s{n:02d}.{ext}")
    pending_file = os.path.join(read_dir, "batch.pending.json")
    if only:
        for n in only:
            for ext in ("fmn", "batch.json", "error", "refused.fmn"):
                if os.path.exists(path(n, ext)):
                    os.remove(path(n, ext))

    def cached(n):
        if not os.path.exists(path(n, "batch.json")):
            return None
        got = json.load(open(path(n, "batch.json"), encoding="utf-8"))
        # another model's or effort's answer is not this run's
        return got if (got.get("model"), got.get("effort")) == (a.model, a.effort) else None

    def fail(n, bars_text, error):
        if bars_text is not None:
            with open(path(n, "refused.fmn"), "w", encoding="utf-8") as f:
                f.write(bars_text)
        with open(path(n, "error"), "w", encoding="utf-8") as f:
            f.write(error)

    def draft_of(s):
        return "".join("\n" + draft[b] for b in range(s["bars"][0], s["bars"][1] + 1) if b in draft)

    def take(answers, told, round_):
        cost_ = 0.0
        for n, (answer, usage, c, stop) in answers.items():
            cost_ += c
            log({"system": n, "attempt": round_, "via": "replay" if a.replay else "batch", "model": a.model,
                 "cost": c, "stop": stop, "usage": usage})
            with open(path(n, "batch.json"), "w", encoding="utf-8") as f:
                json.dump({"bars": fmn_block(answer), "key": told.get(str(n)), "stop": stop,
                           "model": a.model, "effort": a.effort}, f, ensure_ascii=False)
            if os.path.exists(path(n, "error")):
                os.remove(path(n, "error"))
        return cost_

    def collect(batch_id, told, round_):
        while True:
            state = client.messages.batches.retrieve(batch_id)
            if state.processing_status == "ended":
                break
            time.sleep(a.poll)
        answers = {}
        for result in client.messages.batches.results(batch_id):
            n = int(result.custom_id[1:])
            if result.result.type != "succeeded":
                print(f"system {n}: the batch gave no answer ({result.result.type})", flush=True)
                fail(n, None, f"the batch gave no answer ({result.result.type})")
                continue
            msg = result.result.message
            if msg.stop_reason == "refusal":
                print(f"system {n}: the model declined ({msg.stop_details})", flush=True)
                fail(n, None, f"the model declined ({msg.stop_details})")
                continue
            usage = msg.usage.model_dump() if hasattr(msg.usage, "model_dump") else dict(msg.usage)
            answer = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            priced = msg.model if msg.model in PRICES else a.model
            answers[n] = (answer, usage, 0.5 * cost(priced, usage), msg.stop_reason)
        c = take(answers, told, round_)
        os.remove(pending_file)
        return c

    total = 0.0
    if client is not None and os.path.exists(pending_file):
        # a run that was stopped while its batch was out: that batch's answers, not a second batch
        was = json.load(open(pending_file))
        print(f"waiting for batch {was['id']} of an earlier run", flush=True)
        total += collect(was["id"], was["told"], was.get("round", 0))
    refused = {}  # n -> (bars text or None, why) to send back
    for round_ in range(a.retries + 2):
        # walk in order: take what is kept and what the answers at hand give
        text, ask_now = header, []
        prov = None  # once a system is not kept: the true text, then the readings at hand, else the draft
        for s in systems:
            n, (first, last) = s["system"], s["bars"]
            last_system = n == systems[-1]["system"]
            if os.path.exists(path(n, "fmn")) and not os.path.exists(path(n, "error")):
                kept = open(path(n, "fmn"), encoding="utf-8").read()
                if prov is None:
                    text += "\n" + kept
                else:
                    prov += "\n" + kept
                continue
            got = cached(n)
            if got is None:
                ask_now.append(n)
                prov = (text if prov is None else prov) + draft_of(s)
                continue
            bars_text = got["bars"]
            if prov is not None:
                # not its turn to be compiled; but a key it was not told is known already
                now_key = key_at(header, prov, first)
                if got.get("key") is not None and got["key"] != now_key:
                    refused[n] = (bars_text, f"the key signature in force at bar {first} is {key_words(now_key)}, "
                                             f"not {key_words(got['key'])} as you were told")
                    ask_now.append(n)
                prov += "\n" + bars_text
                continue
            true_key = key_at(header, text, first)
            if got.get("stop") == "max_tokens":
                error = "the answer was cut off at the token limit before it ended"
            elif got.get("key") is not None and got["key"] != true_key:
                error = (f"the key signature in force at bar {first} is {key_words(true_key)}, not "
                         f"{key_words(got['key'])} as you were told: the bars before it changed it")
            else:
                error = checked(text + "\n" + bars_text, None if last_system else (first, last))
            print(f"system {n} (bars {first}-{last}): "
                  f"{'ok' if not error else 'refused: ' + error.splitlines()[-1]}", flush=True)
            if error:
                refused[n] = (bars_text, error)
                ask_now.append(n)
                fail(n, bars_text, error)
                prov = text + "\n" + bars_text
                continue
            with open(path(n, "fmn"), "w", encoding="utf-8") as f:
                f.write(bars_text)
            for stale in ("error", "refused.fmn"):
                if os.path.exists(path(n, stale)):
                    os.remove(path(n, stale))
            text += "\n" + bars_text
        if not ask_now:
            break
        if round_ == a.retries + 1:
            for n in ask_now:
                if not os.path.exists(path(n, "error")):
                    fail(n, refused.get(n, (None, ""))[0], refused.get(n, (None, "not read: the rounds ran out"))[1])
            break
        # each is told what stands before it now: the kept text, then the readings at hand, else the draft
        requests, told = [], {}
        context = text
        for s in systems:
            n, (first, last) = s["system"], s["bars"]
            if os.path.exists(path(n, "fmn")) and not os.path.exists(path(n, "error")) and context is text:
                continue
            if n in ask_now:
                ask, content, _names, fifths = request_for(s, context, provisional=context is not text)
                if n in refused and refused[n][0] is not None:
                    bars_text, error = refused[n]
                    content = content + [{"type": "text", "text":
                        f"An earlier reading of these bars was:\n```fmn\n{bars_text}```\nIt was refused:\n{error}\n"
                        f"Look at those bars again in the crops and write bars {first} to {last} again, whole."}]
                told[str(n)] = fifths
                requests.append((n, content))
            got = cached(n)
            here = (open(path(n, "fmn"), encoding="utf-8").read() if os.path.exists(path(n, "fmn"))
                    and not os.path.exists(path(n, "error")) else got["bars"] if got else draft_of(s).lstrip("\n"))
            context = context + "\n" + here  # a new string: no longer the kept text alone
        if a.replay:
            answers = {}
            for n, _ in requests:
                f = os.path.join(a.replay, f"s{n:02d}.r{round_}.txt")
                f = f if os.path.exists(f) else os.path.join(a.replay, f"s{n:02d}.txt")
                answers[n] = (open(f, encoding="utf-8").read(), {}, 0.0, "end_turn")
            total += take(answers, told, round_)
        else:
            batch = client.messages.batches.create(requests=[
                Request(custom_id=f"s{n:02d}", params=MessageCreateParamsNonStreaming(
                    model=a.model, max_tokens=64000, system=system_prompt,
                    messages=[{"role": "user", "content": content}],
                    output_config={"effort": a.effort}))
                for n, content in requests])
            with open(pending_file, "w") as f:
                json.dump({"id": batch.id, "told": told, "round": round_}, f)
            print(f"round {round_ + 1}: batch {batch.id}, {len(requests)} systems", flush=True)
            total += collect(batch.id, told, round_)
        refused = {}
    return total


def image_block(path):
    data = base64.standard_b64encode(open(path, "rb").read()).decode("ascii")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work")
    ap.add_argument("header")
    ap.add_argument("out")
    ap.add_argument("--model", default="claude-fable-5-2",
                    help="the reader; Fable 5.2 at high effort is the best measured (docs/transcribing.md)")
    ap.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--only", help="read these systems again, e.g. 3-5")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--replay", help="answers from DIR/sNN.txt in place of the model (tests)")
    ap.add_argument("--draft", help="a draft of the bars (.fmn, e.g. transcribe-xml2fmn.py of Audiveris's reading) "
                                    "for the model to check and correct rather than write from scratch")
    ap.add_argument("--via", choices=["api", "claude", "batch", "agent"],
                    default="api" if os.environ.get("ANTHROPIC_API_KEY") else "claude",
                    help="batch: every system in one Message Batch at half price, the answers within the hour "
                         "(up to a day); needs ANTHROPIC_API_KEY")
    ap.add_argument("--poll", type=int, default=60, help="seconds between looks at a batch")
    a = ap.parse_args()

    systems = json.load(open(os.path.join(a.work, "systems.json")))
    header = open(a.header, encoding="utf-8").read().rstrip() + "\n"
    read_dir = os.path.join(a.work, "read")
    os.makedirs(read_dir, exist_ok=True)
    only = None
    if a.only:
        lo, _, hi = a.only.partition("-")
        only = range(int(lo), int(hi or lo) + 1)
    draft = bars_of(open(a.draft, encoding="utf-8").read()) if a.draft else {}
    system_text = INSTRUCTIONS + "\n\n" + format_reference()
    system_prompt = [{"type": "text", "text": system_text, "cache_control": {"type": "ephemeral"}}]
    client = None
    if not a.dry_run and not a.replay and a.via == "api":
        import anthropic
        client = anthropic.Anthropic()

    def log(entry):
        with open(os.path.join(read_dir, "usage.jsonl"), "a") as f:
            f.write(json.dumps(entry) + "\n")

    def request_for(s, text, provisional=False):
        """The question for one system: its text, its content with the
        crops, the staves' names and the key told. `provisional`: the
        systems before are not read yet (a batch), and `text` is the header
        with the draft's bars, said to be a draft's."""
        first, last = s["bars"]
        before = last_bar(text) or "(none: this is the first system)"
        how = "as transcribed"
        if provisional:
            # only the bar that is really the one before: a draft with gaps has others last
            prev = bars_of(text).get(first - 1)
            how = ("as an unchecked reading has it (the bars before are being read at the same time)"
                   if prev else "not read yet")
            before = prev or "(not known)"
        names = staff_names(header, s["staves"])
        ask = (f"The transcription's header:\n```fmn\n{header}```\n\n"
               f"The bar before this system, {how}:\n```fmn\n{before}```\n\n"
               f"This system holds bars {first} to {last} on {s['staves']} staves, top to bottom: "
               f"{', '.join(names)}. Write bars {first} to {last}; bar {first} starts with `bar {first} system`.")
        fifths = key_at(header, text, first)
        ask += f"\n\nThe key signature in force at bar {first}: {key_words(fifths)}."
        if draft:
            seen = []
            for b in range(first, last + 1):
                for k in re.findall(r"^key\s+(-?\d+)", draft.get(b, ""), re.M):
                    seen.append(f"bar {b} to {key_words(int(k)).split(':')[0]}")
            if seen:
                ask += (" The draft below reads a key change at " + "; ".join(seen) + ": check it on the page "
                        "(a new key signature after a double barline or at a system's start), and where it is "
                        "there write it as `key N major` (or minor) at the head of that bar.")
        if draft:
            drafted = "\n\n".join(draft[b] for b in range(first, last + 1) if b in draft)
            ask += ("\n\nAn optical music recognition program read these bars as below. It is often wrong: "
                    "pitches a line or space out, accidentals missed, notes or whole beats missing, two voices "
                    "mixed, words misread or joined, a translation's line among the verses, and it has no "
                    "slurs, dynamics or marks. Check every note and word of it against the crops: keep what "
                    "is right, correct what is wrong, fill in what is missing.\n```fmn\n" + drafted + "\n```")
        content = [{"type": "text", "text": ask}]
        for c in s["crops"]:
            b0, b1 = c["bars"]
            label = f"Bars {b0}–{b1}:" if b1 != b0 else f"Bar {b0}:"
            if c.get("clefs") and len(c["clefs"]) == len(names):
                where = ", ".join(f"{n} {CLEF_NAME.get(k, k)}" for n, k in zip(names, c["clefs"]))
                label = label[:-1] + f" (lines named for the clefs {where}"
                if c.get("clefs_end"):
                    ends = ", ".join(f"{n} {CLEF_NAME.get(k, k)}" for n, k, k0 in zip(names, c["clefs_end"], c["clefs"]) if k != k0)
                    label += f"; a clef changes within the bar, and the right margin names the lines for {ends}"
                label += "):"
            content.append({"type": "text", "text": label})
            content.append(image_block(os.path.join(a.work, c["file"])))
        return ask, content, names, fifths

    if a.via == "batch" and not a.dry_run:
        total_batch = read_in_batches(a, systems, header, draft, system_text, system_prompt, read_dir,
                                      request_for, log, only)
    else:
        total_batch = 0.0

    total = total_batch
    text = header
    for s in systems:
        n = s["system"]
        first, last = s["bars"]
        keep = os.path.join(read_dir, f"s{n:02d}.fmn")
        error_file = os.path.join(read_dir, f"s{n:02d}.error")
        refused_file = os.path.join(read_dir, f"s{n:02d}.refused.fmn")
        last_system = n == systems[-1]["system"]

        again = only and n in only and a.via != "batch"  # a batch read them again already
        if os.path.exists(keep) and not os.path.exists(error_file) and not again:
            kept = open(keep, encoding="utf-8").read()
            error = checked(text + "\n" + kept, None if last_system else (first, last))
            if error:
                sys.exit(f"system {n} as kept in {keep} does not compile with what comes before it:\n{error}\n"
                         f"correct it, or read it again with --only {n}")
            text += "\n" + kept
            continue

        if a.via == "batch" and not a.dry_run:
            why = open(error_file, encoding="utf-8").read().strip() if os.path.exists(error_file) else "not read"
            sys.exit(f"system {n} has no kept reading after the batches: {why.splitlines()[-1] if why else why}\n"
                     f"Its last answer, if any, is in {refused_file}. Correct it, save it as {keep} and delete "
                     f"{error_file} to take it; or run again with --only {n} to have it read afresh "
                     f"(a plain rerun takes the kept answer again). ${total:.2f} this run.")
        ask, content, names, fifths = request_for(s, text)
        if a.dry_run:
            print(f"system {n}: bars {first}-{last}, {len(s['crops'])} crops, staves {names}, "
                  f"~{(len(system_text) + len(ask)) // 4} text tokens")
            continue

        tries = 0
        if a.via == "agent":
            # the reading is another agent's (a subagent of the session that runs this): the request
            # is left as a file for it, its answer taken from the file it writes, a system a run
            ask_dir = os.path.join(a.work, "ask")
            os.makedirs(ask_dir, exist_ok=True)
            ask_file = os.path.join(ask_dir, f"s{n:02d}.md")
            answer_file = os.path.join(ask_dir, f"s{n:02d}.answer.fmn")
            tries_file = os.path.join(ask_dir, f"s{n:02d}.tries")
            tries = int(open(tries_file).read()) if os.path.exists(tries_file) else 0
            if not os.path.exists(answer_file):
                if not os.path.exists(ask_file):
                    crops = []
                    for block, nxt in zip(content[1:], content[2:]):
                        if block.get("type") == "text":
                            c = s["crops"][len(crops)]
                            crops.append(f"- {block['text']} `{os.path.abspath(os.path.join(a.work, c['file']))}`")
                    with open(ask_file, "w", encoding="utf-8") as f:
                        f.write(f"# Read system {n} of {len(systems)}: bars {first} to {last}\n\n{system_text}\n\n"
                                f"# This system\n\n{ask}\n\n## The crops\n\nLook at every one of these pictures "
                                f"(the Read tool shows a picture) before you write anything:\n\n" + "\n".join(crops) +
                                f"\n\n## How to answer\n\nWrite the bars, and nothing else, to this file:\n\n"
                                f"`{os.path.abspath(answer_file)}`\n")
                print(f"ASK system {n} of {len(systems)} (bars {first}-{last}): {os.path.abspath(ask_file)}", flush=True)
                sys.exit(3)
        messages = [{"role": "user", "content": content}]
        bars_text, error = "", "not read"
        for attempt in ([tries] if a.via == "agent" else range(a.retries + 1)):
            if a.via == "agent":
                answer = open(answer_file, encoding="utf-8").read()
                usage, c, stop, sent_back = {}, 0.0, "end_turn", None
            elif a.replay:
                answer = open(os.path.join(a.replay, f"s{n:02d}.txt"), encoding="utf-8").read()
                usage, c, stop, sent_back = {}, 0.0, "end_turn", None
            elif a.via == "claude":
                answer, usage, c, stop = ask_claude_cli(a.model, a.effort, system_text, messages)
                sent_back = None
            else:
                answer, usage, c, stop, sent_back = ask_api(client, a.model, a.effort, system_prompt, messages)
            total += c
            log({"system": n, "attempt": attempt, "via": "replay" if a.replay else a.via, "model": a.model,
                 "cost": c, "stop": stop, "usage": usage})
            bars_text = fmn_block(answer)
            if stop == "max_tokens":
                error = "the answer was cut off at the token limit before it ended"
            else:
                error = checked(text + "\n" + bars_text, None if last_system else (first, last))
            tie = (re.search(r"the tie from bar (-?\d+) wants (\S+) next", error or "")
                   or re.search(r"a tie on (?P<p>\S+) in (?P<v>\S+) from bar (?P<b>-?\d+) never lands", error or ""))
            tie_voice = None
            if tie and tie.re.groupindex:
                tie_bar, tie_pitch, tie_voice = int(tie.group("b")), tie.group("p"), tie.group("v")
            elif tie:
                tie_bar, tie_pitch = int(tie.group(1)), tie.group(2)
                tie_voice = voice_of_line(text + "\n" + bars_text, error)
            # only once the model has had its retries: its own misreading of this
            # system's first note gives the same refusal, and that tie is right
            if tie and tie_bar < first and attempt == a.retries:
                # an earlier system tied a note onward that this one does not
                # start with: that tie is the earlier reading's error; take it away
                untied = untie(text, tie_bar, tie_pitch, tie_voice)
                gone = [(tie_bar, tie_pitch, tie_voice)]
                again_error = None
                for _ in range(6):  # a chord tied on leaves a tie for each of its notes
                    if untied is None:
                        break
                    again_error = checked(untied + "\n" + bars_text, None if last_system else (first, last))
                    more = (re.search(r"the tie from bar (-?\d+) wants (\S+) next", again_error or "")
                            or re.search(r"a tie on (?P<p>\S+) in (?P<v>\S+) from bar (?P<b>-?\d+) never lands", again_error or ""))
                    if not more:
                        break
                    b2, p2, v2 = ((int(more.group("b")), more.group("p"), more.group("v")) if more.re.groupindex
                                  else (int(more.group(1)), more.group(2),
                                        voice_of_line(untied + "\n" + bars_text, again_error)))
                    if b2 >= first:
                        break
                    gone.append((b2, p2, v2))  # the same pitch again is another voice's tie: untie finds the next
                    untied = untie(untied, b2, p2, v2)
                if untied is not None:
                    if not again_error:
                        text = untied
                        for k in sorted(os.listdir(read_dir)):
                            path = os.path.join(read_dir, k)
                            if re.fullmatch(r"s\d+\.fmn", k):
                                old = fixed = open(path, encoding="utf-8").read()
                                for gb, gp, gv in gone:
                                    fixed = untie(fixed, gb, gp, gv) or fixed
                                if fixed != old:
                                    open(path, "w", encoding="utf-8").write(fixed)
                        print(f"system {n}: took away the tie{'s' if len(gone) > 1 else ''} on "
                              f"{', '.join(f'{gp} in bar {gb}' for gb, gp, _ in gone)}, which nothing here continues", flush=True)
                        error = None
            print(f"system {n} (bars {first}-{last}) attempt {attempt + 1}: ${c:.3f}, "
                  f"{'ok' if not error else 'refused: ' + error.splitlines()[-1]}", flush=True)
            if not error or a.replay:
                break
            again = (f"The compiler refused it:\n{error}\n"
                     f"Look at those bars again in the crops and write bars {first} to {last} again, whole.")
            if a.via == "agent":
                if tries >= a.retries:
                    break
                # asked again: the refusal goes into the request, the answer's file is cleared
                with open(ask_file, "a", encoding="utf-8") as f:
                    f.write(f"\n## Refused (attempt {tries + 1})\n\nAn earlier reading of these bars was:\n"
                            f"```fmn\n{bars_text}```\n{again}\n")
                os.remove(answer_file)
                with open(tries_file, "w") as f:
                    f.write(str(tries + 1))
                print(f"REFUSED system {n}: the compiler's words are at the end of {os.path.abspath(ask_file)}; "
                      f"write the bars again", flush=True)
                sys.exit(3)
            if sent_back is not None:
                messages = messages + [{"role": "assistant", "content": sent_back},
                                       {"role": "user", "content": again}]
            else:
                # one fresh message: the crops again, the answer and the refusal
                messages = [{"role": "user", "content": content + [{"type": "text", "text":
                    f"An earlier reading of these bars was:\n```fmn\n{bars_text}```\n" + again}]}]

        if error:
            with open(refused_file, "w", encoding="utf-8") as f:
                f.write(bars_text)
            with open(error_file, "w") as f:
                f.write(error)
            if a.via == "agent":
                # the last refusal: said like the others, and the answer and the count go, so
                # that running again asks for this system afresh and not for this answer again
                for f in (answer_file, tries_file):
                    if os.path.exists(f):
                        os.remove(f)
                print(f"REFUSED system {n}: for the last time", flush=True)
            print(f"system {n}: refused; its reading is in {refused_file}, the refusal in {error_file}. "
                  f"Correct the reading, save it as {keep} and delete the .error to take it, "
                  f"or run again to read it afresh. ${total:.2f} this run.")
            sys.exit(1)
        with open(keep, "w", encoding="utf-8") as f:
            f.write(bars_text)
        if a.via == "agent":
            print(f"ACCEPTED system {n}", flush=True)
            for done in (answer_file, tries_file):
                if os.path.exists(done):
                    os.remove(done)
        for stale in (error_file, refused_file):
            if os.path.exists(stale):
                os.remove(stale)
        text += "\n" + bars_text

    if a.dry_run:
        return
    error = compile_text(text)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(text)
    if error:
        sys.exit(f"{a.out} does not compile:\n{error}")
    print(f"{a.out}: compiles; ${total:.2f} this run (every call's usage: {read_dir}/usage.jsonl)")


if __name__ == "__main__":
    main()
