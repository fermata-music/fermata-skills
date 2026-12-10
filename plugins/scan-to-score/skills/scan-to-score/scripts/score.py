#!/usr/bin/env python3
"""The skill's one command: a scan in, MusicXML out, with the few questions
worth asking a person.

  score.py check [--install]
  score.py pages DIR SCAN.pdf | PAGE.png ... [--first N] [--last M]
  score.py read DIR --clefs TTB [--first-bar 1] [--from P:S] [--to P:S] [--only A-B] [--via agents|claude]
  score.py questions DIR
  score.py finish DIR [--answers answers.json]
  score.py review DIR [--wait SECONDS] [--no-browser]
  score.py view DIR [--wait SECONDS] [--no-browser]

DIR is the piece's working folder. `pages` puts the pages there as pictures
and has homr read them; Claude then writes DIR/header.fmn; `read` finds the
bars, has Claude read each system with homr's reading as a draft, compiles
the result to DIR/score.musicxml and writes the questions to
DIR/questions/; `finish` compiles again after the answers are worked in and
counts what the review came to (DIR/review-stats.json).

Everything is kept between runs: a step that stops goes on where it stopped.
"""
import argparse
import datetime
import json
import os
import platform
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
HOME = os.environ.get("TRANSCRIBE_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "scan-to-score")
VENV = os.path.join(HOME, "venv")
HOMR_VERSION = "0.7.1"
MODEL = "claude-fable-5-2"
FERMATA = "https://app.fermatissimo.com/"  # the player; view() hands it the score


# uv (https://github.com/astral-sh/uv, MIT or Apache-2.0): one small program that fetches the
# right Python and installs homr into a folder of its own, so the person needs no Python of a
# particular version. Pinned, and checked against the release's own checksums.
UV_VERSION = "0.11.32"
UV_BUILDS = {
    ("darwin", "arm64"): ("uv-aarch64-apple-darwin.tar.gz", "ed336d0ba49db8ef89b2b41fffa372ce63bd032f22a56f001c265891aec32829"),
    ("darwin", "x86_64"): ("uv-x86_64-apple-darwin.tar.gz", "77f5ca26c0de20e992a3677a174fe1121ee25c36f9b1434a863f75bf077a05eb"),
    ("linux", "x86_64"): ("uv-x86_64-unknown-linux-musl.tar.gz", "1fd052f196108d87e61fc3d98fe06b4ec758c9a1eb1466a6fd1a436fe45885f2"),
    ("linux", "arm64"): ("uv-aarch64-unknown-linux-musl.tar.gz", "d70cdae687feb6aad9a09fe8d686df8c8efaf69a1007fa581379a2025adc10a5"),
    ("windows", "x86_64"): ("uv-x86_64-pc-windows-msvc.zip", "acfde570451cfdb8689fa159a138ee805ba4e241c466432750302c86254b0984"),
}
HOMR_PYTHON = "3.12"


def machine():
    """(system, architecture) in the names the shipped builds use."""
    arch = platform.machine().lower()
    arch = {"amd64": "x86_64", "x64": "x86_64", "aarch64": "arm64"}.get(arch, arch)
    return platform.system().lower(), arch


def find_uv(fetch=False):
    """uv: on the PATH, fetched before, or (fetch) downloaded now into HOME. None if it cannot be had."""
    import hashlib
    import io
    import tarfile
    import urllib.request
    exe = "uv.exe" if os.name == "nt" else "uv"
    mine = os.path.join(HOME, exe)
    if os.path.exists(mine):
        return mine
    if shutil.which("uv"):
        return shutil.which("uv")
    if not fetch or machine() not in UV_BUILDS:
        return None
    name, want = UV_BUILDS[machine()]
    url = f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/{name}"
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
    except OSError as e:
        print(f"could not fetch uv ({e})", file=sys.stderr)
        return None
    if hashlib.sha256(data).hexdigest() != want:
        print("the uv download is not the file its release names: not used", file=sys.stderr)
        return None
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            member = next(m for m in z.namelist() if os.path.basename(m) == exe)
            body = z.read(member)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            member = next(m for m in tar.getmembers() if os.path.basename(m.name) == exe and m.isfile())
            body = tar.extractfile(member).read()
    os.makedirs(HOME, exist_ok=True)
    with open(mine, "wb") as f:
        f.write(body)
    os.chmod(mine, 0o755)
    return mine


def install_homr(say):
    """homr and what the scripts need into VENV: by uv where it can be had (any machine, no Python
    asked of the person), else by this Python's own venv and pip when it is new enough for homr."""
    wanted = [f"homr[cpu]=={HOMR_VERSION}", "pymupdf", "pillow", "numpy"]
    uv = find_uv(fetch=True)
    if uv:
        say(f"installing homr {HOMR_VERSION} with uv into {VENV} (about 550 MB, once) ...")
        subprocess.run([uv, "venv", "--quiet", "--python", HOMR_PYTHON, VENV], check=True)
        subprocess.run([uv, "pip", "install", "--quiet", "--python", venv_bin("python"), *wanted], check=True)
    elif sys.version_info >= (3, 11):
        say(f"installing homr {HOMR_VERSION} with pip into {VENV} (about 550 MB, once) ...")
        subprocess.run([sys.executable, "-m", "venv", VENV], check=True)
        subprocess.run([venv_bin("python"), "-m", "pip", "install", "-q", *wanted], check=True)
    else:
        say("homr could not be installed: uv could not be fetched for this machine, and this Python is older than 3.11")


def venv_bin(name):
    sub = "Scripts" if os.name == "nt" else "bin"
    return os.path.join(VENV, sub, name + (".exe" if os.name == "nt" else ""))


def compiler(build=False):
    """The .fmn compiler: the one shipped for this machine, one built before, or (build) built now
    from copyist's source at the release the skill pins (bin/COPYIST_VERSION), with cargo."""
    exe = ".exe" if os.name == "nt" else ""
    tag = "-".join(machine())
    for path in (os.environ.get("FMN_COMPILER"), os.path.join(SKILL, "bin", f"fmn-{tag}{exe}"), os.path.join(HOME, "fmn" + exe)):
        if path and os.path.exists(path):
            try:
                if os.name != "nt" and not os.access(path, os.X_OK):
                    os.chmod(path, 0o755)  # unpacked without its permissions
                if subprocess.run([path], capture_output=True, timeout=20).returncode == 2:  # its usage line
                    return path
            except OSError:
                pass
    if not build:
        return None
    if not shutil.which("cargo"):
        return None
    with open(os.path.join(SKILL, "bin", "COPYIST_VERSION"), encoding="utf-8") as f:
        version = f.read().strip()
    root = os.path.join(HOME, "fmn-build")
    r = subprocess.run(["cargo", "install", "--locked", "--git", "https://github.com/fermata-music/copyist",
                        "--tag", version, "--root", root, "fmn"], capture_output=True, text=True)
    built = os.path.join(root, "bin", "fmn" + exe)
    if r.returncode != 0 or not os.path.exists(built):
        print(r.stderr[-1500:], file=sys.stderr)
        return None
    shutil.copyfile(built, os.path.join(HOME, "fmn" + exe))
    os.chmod(os.path.join(HOME, "fmn" + exe), 0o755)
    return os.path.join(HOME, "fmn" + exe)


def check(install=False, quiet=False, claude=True):
    """What the skill needs, each found or with the one line that gets it. True when all is there."""
    os.makedirs(HOME, exist_ok=True)
    ok = True
    say = (lambda *a: None) if quiet else print
    homr = venv_bin("homr")
    if not os.path.exists(homr) and install:
        install_homr(say)
    if os.path.exists(homr):
        say(f"ok       homr, the music reader ({homr})")
    else:
        say("MISSING  homr, the open music-reading model: run `score.py check --install` "
            f"(a Python environment of its own under {HOME}, about 550 MB)")
        ok = False
    fmn = compiler(build=install)
    if fmn:
        say(f"ok       the .fmn compiler ({fmn})")
    else:
        say(f"MISSING  the .fmn compiler: no build for this machine ({'-'.join(machine())}) is shipped. Install Rust "
            "(https://rustup.rs), then run `score.py check --install`, which builds it in under a minute")
        ok = False
    if not claude:
        pass
    elif shutil.which("claude"):
        say("ok       the claude command (the reading runs on your own Claude plan)")
    else:
        say("MISSING  the `claude` command (Claude Code): the reading is done by `claude -p` on your own plan")
        ok = False
    return ok


def need(claude=False):
    if not check(quiet=True, claude=claude):
        check(claude=claude)
        sys.exit("\nSomething is missing: see above.")
    # PYTHONUTF8: a Windows console's own encoding cannot print every title or syllable
    env = dict(os.environ, PYTHONUTF8="1", FMN_COMPILER=compiler(), FMN_FORMAT=os.path.join(SKILL, "references", "format.md"),
               HOMR=venv_bin("homr"))
    return venv_bin("python"), env


def run(py, env, script, *args, **kw):
    r = subprocess.run([py, os.path.join(HERE, script), *map(str, args)], env=env, **kw)
    if r.returncode != 0:
        sys.exit(r.returncode)
    return r


def pages(a):
    py, env = need()
    out = os.path.join(a.dir, "pages")
    if os.path.isdir(out) and os.listdir(out):
        if not a.fresh:
            sys.exit(f"{out} already holds pages: another piece needs another folder; --fresh starts this one again "
                     "(its pages, layout and reading are cleared; header.fmn and score.fmn stay)")
        shutil.rmtree(out)
        shutil.rmtree(os.path.join(a.dir, "work"), ignore_errors=True)
    os.makedirs(out, exist_ok=True)
    made = []
    if len([s for s in a.scans if s.lower().endswith(".pdf")]) > 1:
        sys.exit("one PDF at a time: its pages in order are the piece's (--first and --last choose among them)")
    for src in a.scans:
        if src.lower().endswith(".pdf"):
            code = (
                "import sys, fitz\n"
                "doc = fitz.open(sys.argv[1]); first = int(sys.argv[3]); last = int(sys.argv[4]) or len(doc)\n"
                "for n in range(first, min(last, len(doc)) + 1):\n"
                "    doc[n - 1].get_pixmap(dpi=300, colorspace=fitz.csGRAY).save(f'{sys.argv[2]}/raw-{n:03d}.png')\n")
            r = subprocess.run([py, "-c", code, src, out, str(a.first), str(a.last or 0)])
            if r.returncode != 0:
                sys.exit("could not read the PDF")
            made += sorted(os.path.join(out, f) for f in os.listdir(out) if f.startswith("raw-") and os.path.join(out, f) not in made)
        else:
            made.append(src)
    final = []
    for n, src in enumerate(made, 1):
        dst = os.path.join(out, f"p-{n}.png")
        if os.path.basename(src).startswith("raw-") and os.path.dirname(os.path.abspath(src)) == os.path.abspath(out):
            os.replace(src, dst)
        else:
            subprocess.run([py, "-c", "import sys; from PIL import Image; Image.open(sys.argv[1]).convert('L').save(sys.argv[2])",
                            src, dst], check=True)
        final.append(dst)
    print(f"{len(final)} pages in {out}; homr reads them now (about 20 s a page) ...")
    run(py, env, "transcribe-homr.py", "pages", os.path.join(a.dir, "work", "homr"), *final)
    # what homr saw, to write the header from (with a look at the first page)
    code = (
        "import sys, glob, re, xml.etree.ElementTree as ET\n"
        "for f in sorted(glob.glob(sys.argv[1] + '/p-*.musicxml'), key=lambda f: int(re.search(r'p-(\\d+)', f).group(1))):\n"
        "    root = ET.parse(f).getroot(); parts = root.findall('part')\n"
        "    staves = [max([int(s.text) for s in p.iter('staff')] or [1]) for p in parts]\n"
        "    bars = len(parts[0].findall('measure')) if parts else 0\n"
        "    systems = 1 + sum(1 for m in (parts[0].findall('measure')[1:] if parts else []) if m.find('print') is not None)\n"
        "    key = root.findtext('.//key/fifths'); beats = root.findtext('.//time/beats'); bt = root.findtext('.//time/beat-type')\n"
        "    print(f'{__import__(\"os\").path.basename(f)[:-9]}: {len(parts)} part(s) of {staves} staves, {systems} systems, {bars} bars; '\n"
        "          f'homr saw key {key} (fifths) and time {beats}/{bt}')\n")
    subprocess.run([py, "-c", code, os.path.join(a.dir, "work", "homr")])
    print(f"\nNext: look at {final[0]} and write {os.path.join(a.dir, 'header.fmn')} (references/format.md, 'The header'), "
          "then `score.py read`.")


def read(a):
    d = a.dir
    # what the first call was given stands for the calls after it: the session and its subagents
    # run `score.py read DIR` again and again, and it goes on where it stopped
    saved_file = os.path.join(d, "work", "read-args.json")
    saved = json.load(open(saved_file)) if os.path.exists(saved_file) else {}
    for k in ("clefs", "first_bar", "start", "end", "model", "via"):
        if getattr(a, k) is None:
            setattr(a, k, saved.get(k))
    a.first_bar, a.model, a.via = a.first_bar or "1", a.model or MODEL, a.via or "agents"
    if not a.clefs:
        sys.exit("say each staff's clef in a full system, top to bottom: --clefs TTB (voice and piano) or TB (piano alone)")
    py, env = need(claude=a.via == "claude")
    header = os.path.join(d, "header.fmn")
    if not os.path.exists(header):
        sys.exit(f"{header} is not written yet: the title, the parts, the key, the time and the tempo, no bars")
    work = os.path.join(d, "work")
    scans = sorted((os.path.join(d, "pages", f) for f in os.listdir(os.path.join(d, "pages")) if f.startswith("p-")),
                   key=lambda f: int(os.path.basename(f)[2:-4]))
    score = os.path.join(d, "score.fmn")
    again = bool(a.only or a.relayout or a.bars) or saved.get("refresh", False)
    os.makedirs(work, exist_ok=True)
    json.dump({"clefs": a.clefs, "first_bar": a.first_bar, "start": a.start, "end": a.end, "model": a.model,
               "via": a.via, "refresh": again or not os.path.exists(score)}, open(saved_file, "w"))
    if (a.only or a.relayout or a.bars) and os.path.exists(score):
        # a reading again starts from what is read, not from what was corrected
        keep = score + "." + datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".bak"
        shutil.copyfile(score, keep)
        print(f"score.fmn as it was (with every correction made so far) is kept as {keep}: it is replaced by the new reading")
    if not os.path.exists(os.path.join(work, "systems.json")) or a.relayout or a.bars:
        # the bars are cut and numbered anew: what was read by the old numbering goes
        shutil.rmtree(os.path.join(work, "read"), ignore_errors=True)
        shutil.rmtree(os.path.join(work, "ask"), ignore_errors=True)
        for f in os.listdir(work) if os.path.isdir(work) else []:
            if f.endswith(".png") or f == "systems.json":
                os.remove(os.path.join(work, f))
        args = ["bars", work, *scans, "--homr", os.path.join(work, "homr"), "--clefs", a.clefs, "--first-bar", a.first_bar]
        if a.bars:
            args += ["--system-bars", a.bars]
        for flag, v in (("--from", a.start), ("--to", a.end)):
            if v:
                args += [flag, v]
        run(py, env, "transcribe-guide.py", *args)
    systems = json.load(open(os.path.join(work, "systems.json")))
    unsure = [s["system"] for s in systems if s.get("source") == "homr-unsure"]
    if unsure:
        print(f"the barlines of system(s) {unsure} were not all plain in the picture: their bars are asked about")
    run(py, env, "transcribe-homr.py", "run", work, header, os.path.join(d, "homr.musicxml"), "--miscounted", "keep")
    run(py, env, "transcribe-homr.py", "draft", os.path.join(d, "homr.musicxml"), header, os.path.join(d, "homr-draft.fmn"))
    args = [work, header, os.path.join(d, "score.read.fmn"), "--draft", os.path.join(d, "homr-draft.fmn"), "--retries", 2]
    me = f'"{sys.executable}" "{os.path.abspath(__file__)}" read "{os.path.abspath(d)}"'
    if a.via == "agents":
        if a.only:
            # read again: what was kept of those systems goes, and they are asked for afresh
            lo, _, hi = a.only.partition("-")
            for n in range(int(lo), int(hi or lo) + 1):
                for f in (os.path.join(work, "read", f"s{n:02d}.fmn"), os.path.join(work, "ask", f"s{n:02d}.md"),
                          os.path.join(work, "ask", f"s{n:02d}.answer.fmn"), os.path.join(work, "ask", f"s{n:02d}.tries")):
                    if os.path.exists(f):
                        os.remove(f)
        r = subprocess.run([py, os.path.join(HERE, "transcribe-read.py"), *map(str, args), "--via", "agent"],
                           env=env, capture_output=True, text=True)
        out = (r.stdout + r.stderr).strip()
        if r.returncode == 3:
            # the reader's own lines, from its output alone: a warning on stderr is no request
            said = [line for line in r.stdout.splitlines() if line.startswith(("ACCEPTED", "REFUSED", "ASK"))]
            print("\n".join(said))
            last = said[-1] if said else ""
            if not last.startswith(("REFUSED", "ASK")) or (last.startswith("ASK") and ": " not in last):
                sys.exit("the reader stopped without saying what it wants:\n" + out)
            if last.startswith("REFUSED"):
                print(f"\nWrite the bars again as the request now says, then run this again:\n  {me}")
            else:
                ask = last.split(": ", 1)[1]
                print(f"\nNEXT: have a subagent read that system (one subagent a system, each a fresh one, on the most "
                      f"capable model there is). Its whole task:\n\n"
                      f"  Read the file {ask} and do exactly what it says: look at every crop it lists, then write the "
                      f"bars to the file it names. Then run: {me}\n"
                      f"  If the output says REFUSED for your system, read the end of {ask} (the compiler's words), "
                      f"look at those bars again and write the file again, and run the command again. Stop as soon as "
                      f"the output says ACCEPTED for your system, or after three refusals. Do not read any other "
                      f"system. Answer in one line: accepted or not.\n\n"
                      f"When the subagent is done, run this again for the next system:\n  {me}")
            sys.exit(3)
        print(out)
        if r.returncode != 0:
            sys.exit(r.returncode)
    else:
        args += ["--via", "claude", "--model", a.model]
        if a.only:
            args += ["--only", a.only]
        print(f"reading {len(systems)} systems with {a.model}, one request each (a minute or two a system) ...")
        run(py, env, "transcribe-read.py", *args)
    if again or not os.path.exists(score):
        shutil.copyfile(os.path.join(d, "score.read.fmn"), score)
    json.dump(dict(json.load(open(saved_file)), refresh=False), open(saved_file, "w"))
    subprocess.run([env["FMN_COMPILER"], score, "--out", os.path.join(d, "score.musicxml")], check=False)
    questions(a)


def questions(a):
    py, env = need()
    d = a.dir
    run(py, env, "transcribe-questions.py", os.path.join(d, "work"), os.path.join(d, "score.fmn"),
        os.path.join(d, "homr.musicxml"), os.path.join(d, "questions"))


def finish(a):
    py, env = need()
    d = a.dir
    r = subprocess.run([env["FMN_COMPILER"], os.path.join(d, "score.fmn"), "--out", os.path.join(d, "score.musicxml")])
    if r.returncode != 0:
        sys.exit("score.fmn does not compile: mend the bar the compiler names, then finish again")
    # only what `review` showed Claude is mended: something the person asked meanwhile is still owed
    pend = os.path.join(d, "work", "pending.json")
    with pending_lock(d):
        shown = set(read_shown(d))
        if os.path.exists(pend):
            items = json.load(open(pend, encoding="utf-8"))
            done = [p for p in items if not p.get("resolved") and p.get("n") in shown]
            for p in done:
                p["resolved"] = True
            if done:
                with open(pend + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(items, f, ensure_ascii=False, indent=1)
                os.replace(pend + ".tmp", pend)
                print(f"{len(done)} thing(s) the person asked are marked as mended; the page sends Fermata the new score.")
            left = [p for p in items if not p.get("resolved")]
            if left:
                print(f"{len(left)} more thing(s) were asked meanwhile: run `score.py review` to see them.")
    kept = os.path.join(d, "answers.json")
    if not a.answers and os.path.exists(kept):
        a.answers = kept
    if a.answers and not (os.path.exists(kept) and os.path.samefile(a.answers, kept)):
        shutil.copyfile(a.answers, kept)
    stats = review_stats(d)
    with open(os.path.join(d, "review-stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=1)
    print(f"{stats['bars']} bars; {stats['doubted_bars']} doubted ({stats['questions']} questions, "
          f"{stats['answered']} answered); {stats['flagged_bars']} flagged; {stats['corrected_bars']} bars corrected "
          f"since the first reading")


def review_stats(d):
    """What the review came to, as counts and nothing else: how many bars the piece has, how many were
    doubted (had a question), how many questions were answered, how many answers chose something other
    than the reading, and how many bars now differ from the first reading (by any route: an answer, a
    flagged bar, a fix asked for in the chat)."""
    import re
    bars_of = lambda path: {int(m.group(1)): b.strip() for b in re.split(r"(?m)^(?=bar \d)", open(path, encoding="utf-8").read())
                            for m in [re.match(r"bar (\d+)", b)] if m} if os.path.exists(path) else {}
    read, now = bars_of(os.path.join(d, "score.read.fmn")), bars_of(os.path.join(d, "score.fmn"))
    qfile, afile = os.path.join(d, "questions", "questions.json"), os.path.join(d, "answers.json")
    qs = json.load(open(qfile, encoding="utf-8")) if os.path.exists(qfile) else []
    answers = json.load(open(afile, encoding="utf-8")).get("answers", {}) if os.path.exists(afile) else {}
    mine = [answers[q["id"]] for q in qs if q["id"] in answers]
    kinds = {}
    for q in qs:
        kinds[q["kind"]] = kinds.get(q["kind"], 0) + 1
    return {"bars": len(now), "questions": len(qs), "by_kind": kinds,
            "doubted_bars": len({q["bar"] for q in qs}),
            "answered": len(mine), "answers_not_as_read": sum(1 for a in mine if a.get("answer") != "reading"),
            "flagged_bars": len({p["bar"] for p in (json.load(open(os.path.join(d, "work", "pending.json"), encoding="utf-8"))
                                                    if os.path.exists(os.path.join(d, "work", "pending.json")) else [])
                                 if p.get("kind") == "flag"}),
            "corrected_bars": sum(1 for b in now if read.get(b) != now[b])}


def read_shown(d):
    try:
        return json.load(open(os.path.join(d, "work", "shown.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []


class pending_lock:
    """pending.json is written by this program and by the page's server: one at a time
    (a lock file made exclusively; one left by a program that died is taken after 10 s)."""

    def __init__(self, d):
        self.path = os.path.join(d, "work", "pending.lock")

    def __enter__(self):
        import time
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        for _ in range(200):
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > 10:
                        os.remove(self.path)
                except OSError:
                    pass
                time.sleep(0.05)
        return self

    def __exit__(self, *_):
        try:
            os.remove(self.path)
        except OSError:
            pass


def page_state(d):
    try:
        return json.load(open(os.path.join(d, "work", "review.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_page_state(d, **changes):
    s = page_state(d)
    s.update(changes)
    path = os.path.join(d, "work", "review.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(s, f)
    os.replace(path + ".tmp", path)


def page_alive(d):
    """The address of the piece's page if its server (review_server.py) is still up."""
    import urllib.request
    s = page_state(d)
    if not s.get("url"):
        return None
    try:
        with urllib.request.urlopen(s["url"] + "state", timeout=2) as r:
            return s["url"] if r.status == 200 else None
    except OSError:
        return None


def piece_page(a, state):
    """The piece's page in the browser (review_server.py): started if it is not up, left running
    after this command ends. Returns its address."""
    import time
    import webbrowser
    d = os.path.abspath(a.dir)
    url = page_alive(d)
    if not url:
        set_page_state(d, state=state, url=None, pid=None)
        # with the tools' own Python (it draws the scan's pages) where there is one, and the compiler
        py = venv_bin("python") if os.path.exists(venv_bin("python")) else sys.executable
        env = dict(os.environ, PYTHONUTF8="1", FMN_COMPILER=compiler() or "")
        subprocess.Popen([py, os.path.join(HERE, "review_server.py"), d, "--wait", str(max(a.wait, 3600))],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=env)
        for _ in range(300):
            time.sleep(0.1)
            url = page_state(d).get("url")
            if url:
                break
        else:
            sys.exit("the page could not be started")
        opened = False if a.no_browser else webbrowser.open(url)
        print(f"The piece's page: {url}" + ("" if opened else "  (no browser was opened from here: open this address on this machine)"),
              flush=True)
    else:
        print(f"The piece's page is open: {url}", flush=True)
    return url


def owed(d):
    """What the review has asked of Claude and not yet had: answers that could not apply themselves,
    and bars the person flagged."""
    path = os.path.join(d, "work", "pending.json")
    items = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else []
    return [p for p in items if not p.get("resolved")]


def review(a):
    """The review, a step at a time. Opens the piece's page (whose button opens Fermata on the score,
    the questions and the scan) and waits. It returns when the person has asked something of Claude
    (an answer that needs a reader, a bar flagged as wrong), saying what; or when the review is
    finished, saying what it came to. After mending what was asked: `score.py finish`, then this again."""
    import time
    d = os.path.abspath(a.dir)
    if not os.path.exists(os.path.join(d, "score.musicxml")):
        sys.exit("no score yet: `score.py read` first")
    if page_state(d).get("state") == "done" and not page_alive(d):
        if not owed(d) and not a.again:
            # finished, and its page gone: said once more, not begun again (a new page would open a
            # new tab on a person who is done, and a second copy of the piece in their library)
            s = review_stats(d)
            print(f"The review is finished ({s['questions']} questions, {s['answered']} answered; {s['corrected_bars']} "
                  f"bars corrected since the first reading). The score: {os.path.join(d, 'score.musicxml')}\n"
                  f"To review it again: `score.py review --again`.")
            return
        set_page_state(d, state="review")
    piece_page(a, "review")
    n = len(json.load(open(os.path.join(d, "questions", "questions.json"), encoding="utf-8")))
    print(f"{n} question(s). Waiting up to {max(1, round(a.wait / 60))} minute(s) for the person: this returns when "
          f"they ask something of you, or finish.", flush=True)
    end = time.time() + a.wait
    while time.time() < end:
        todo = owed(d)
        if todo:
            print(f"\nThe person asks {len(todo)} thing(s) of you. For each, look at the bar's crops (work/sNN-bBB-*.png, "
                  f"or the picture named), mend that bar in score.fmn, then run `score.py finish` and `score.py review` again:")
            with open(os.path.join(d, "work", "shown.json"), "w", encoding="utf-8") as f:
                json.dump(sorted(set(read_shown(d)) | {p.get("n") for p in todo}), f)
            for p in todo:
                if p["kind"] == "flag":
                    print(f"- FLAG bar {p['bar']}{' ' + p['part'] if p.get('part') else ''}: the person says: {p.get('note') or '(no note: look at the bar)'}")
                else:
                    print(f"- ANSWER bar {p['bar']} {p.get('part', '')}: {p['ask']}\n    they chose: {p['chose']}"
                          f"{' | their note: ' + p['note'] if p.get('note') else ''}\n    which means: {p['means']}"
                          f"{chr(10) + '    picture: ' + p['picture'] if p.get('picture') else ''}")
            return
        if page_state(d).get("state") == "done":
            s = review_stats(d)
            json.dump(s, open(os.path.join(d, "review-stats.json"), "w", encoding="utf-8"), indent=1)
            print(f"\nThe review is finished. {s['bars']} bars; {s['doubted_bars']} doubted ({s['questions']} questions, "
                  f"{s['answered']} answered, {s['answers_not_as_read']} not as read); {s['flagged_bars']} flagged by the "
                  f"person; {s['corrected_bars']} bars corrected since the first reading. "
                  f"The score: {os.path.join(d, 'score.musicxml')}")
            return
        if not page_alive(d):
            print("\nThe piece's page has gone (its server ended). Run `score.py review` again to bring it back.")
            return
        time.sleep(1)
    print("\nNothing was asked and the review is not finished. Run `score.py review` again to go on waiting.")


def view(a):
    """The piece's page, for a score with nothing to review: its button opens Fermata on the score."""
    a.again = True
    review(a)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check")
    p.add_argument("--install", action="store_true")
    p = sub.add_parser("pages")
    p.add_argument("dir")
    p.add_argument("scans", nargs="+")
    p.add_argument("--first", type=int, default=1, help="the PDF's first page of the piece")
    p.add_argument("--last", type=int, help="its last")
    p.add_argument("--fresh", action="store_true", help="clear the folder's pages, layout and reading first")
    p = sub.add_parser("read")
    p.add_argument("dir")
    p.add_argument("--via", choices=["agents", "claude"],
                   help="who reads each system: this session's own subagents, a system a run of this command "
                        "(the default), or one `claude -p` request each from here")
    p.add_argument("--clefs", help="each staff's clef in a full system, top to bottom: T treble, B bass "
                                                  "(voice and piano: TTB; piano alone: TB)")
    p.add_argument("--first-bar", help="the first bar's number (0 for a pickup bar)")
    p.add_argument("--from", dest="start", help="the piece's first system as page:system, to leave out what precedes it")
    p.add_argument("--to", dest="end", help="its last system as page:system")
    p.add_argument("--model", help="for --via claude")
    p.add_argument("--only", help="read these systems again, e.g. 3-5")
    p.add_argument("--relayout", action="store_true", help="find the systems and bars again, and read everything again")
    p.add_argument("--bars", help="a person's count of a system's bars, e.g. 5=4 or 5=4,7=3 (the system's number as "
                                  "`read` prints it and questions.json's `system`): cut again and read again")
    p = sub.add_parser("questions")
    p.add_argument("dir")
    for name in ("review", "view"):
        p = sub.add_parser(name)
        p.add_argument("dir")
        p.add_argument("--wait", type=int, default=1800 if name == "review" else 900,
                       help="seconds to wait for the person (the page itself stays up longer)")
        p.add_argument("--no-browser", action="store_true", help="print the address, open nothing")
        p.add_argument("--again", action="store_true", help="open a finished review's page again")
    p = sub.add_parser("finish")
    p.add_argument("dir")
    p.add_argument("--answers")
    a = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # a title in letters the console lacks must not stop a step
        except (AttributeError, ValueError):
            pass
    if a.cmd == "check":
        sys.exit(0 if check(install=a.install) else 1)
    {"pages": pages, "read": read, "questions": questions, "finish": finish, "view": view, "review": review}[a.cmd](a)


if __name__ == "__main__":
    main()
