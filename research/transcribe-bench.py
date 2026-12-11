#!/usr/bin/env python3
"""The bench: the transcription pipeline measured on many songs at once
(research/README.md).

  transcribe-bench.py prepare [--only NAME,...]
  transcribe-bench.py audiveris [--only NAME,...]
  transcribe-bench.py crops [--only NAME,...]
  transcribe-bench.py homr [--only NAME,...]
  transcribe-bench.py score CANDIDATE [--only NAME,...] [--json OUT]

The songs are research/transcribe-bench.json's: the pages of a public-domain
scan and a checked transcription (the answer key, most from the OpenScore
Lieder Corpus). Both are the scan-bench repository's
(https://github.com/fermata-music/scan-bench): BENCH_DATA names a clone of
it. Each song's work goes in BENCH_WORK/NAME/ (BENCH_DATA/work/ when it is
not set; nothing of it is committed anywhere):

  prepare     renders the scan's pages at 300 dpi (p-1.png ...; blank_above
              and blank_below blank where a neighbouring piece shares the
              page) and writes them as pages.pdf; copies the key as
              key.musicxml (parts dropped and renumbered as the manifest
              says); writes header.fmn from the key (parts, key, time,
              clefs: what a person would write by hand) unless the manifest
              names one.
  crops       cuts the bar crops for a model's reading into work/ with
              transcribe-guide.py, where Audiveris found the systems and
              bars (its project, omr/pages.omr), the clefs from the header,
              and says whether as many bars were cut as the key has; and
              writes Audiveris's draft (transcribe-xml2fmn.py): draft.fmn.
  audiveris   runs Audiveris ($AUDIVERIS, a build with the LSTM option of
              research/README.md; $TESSDATA_PREFIX, tessdata_best; and
              $AUDIVERIS_JAVA_HOME where Java is not on the path) with the LSTM
              engine in the song's language, folds its parts into the
              header's (transcribe-omr-merge.py): audiveris.musicxml.
  homr        runs homr ($HOMR; transcribe-homr.py) on the crops' pages:
              homr.musicxml (a page it miscounts kept, its bars numbered
              from the page's first), homr.layout.json, homr-draft.fmn.
  score       scores CANDIDATE, a path inside each song's folder
              (audiveris.musicxml, or a reading's run/score.fmn), against
              the song's key with transcribe-eval.py, a line a song and the
              totals: notes right, bars right in every staff and word,
              syllables right (and by their letters alone).

A model's reading is transcribe-read.py on the song's folder:
  transcribe-read.py BENCH/NAME/work BENCH/NAME/header.fmn BENCH/NAME/RUN/score.fmn --draft BENCH/NAME/draft.fmn
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
# the skill's own scripts, which these measure (research/ is not shipped with the plugin)
PIPELINE = os.path.join(os.path.dirname(HERE), "plugins", "scan-to-score", "skills", "scan-to-score", "scripts")


def at(file):
    """A script of the pipeline's, else one of research/'s."""
    return os.path.join(PIPELINE if os.path.exists(os.path.join(PIPELINE, file)) else HERE, file)
ROOT = os.path.abspath(os.environ.get("BENCH_DATA") or os.getcwd())
BENCH = os.path.abspath(os.environ.get("BENCH_WORK") or os.path.join(ROOT, "work"))
MANIFEST = os.path.join(HERE, "transcribe-bench.json")
AUDIVERIS = os.environ.get("AUDIVERIS")
TESSDATA = os.environ.get("TESSDATA_PREFIX")
LANG2 = {"ita": "it", "deu": "de", "fra": "fr", "eng": "en", "lat": "la", "spa": "es"}
CLEF_LETTER = {"treble": "T", "bass": "B", "soprano": "S", "alto": "A", "tenor": "N", "treble8": "T"}


def songs(only):
    manifest = json.load(open(MANIFEST, encoding="utf-8"))
    chosen = manifest["songs"]
    if only:
        names = only.split(",")
        chosen = [s for s in chosen if s["name"] in names]
    return manifest, chosen


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        sys.exit(f"{' '.join(cmd[:3])}...: {r.stderr.strip()[-800:]}")
    return r.stdout


def load_xml(path):
    if path.endswith(".mxl"):
        z = zipfile.ZipFile(path)
        name = next(n for n in z.namelist() if not n.startswith("META") and n.endswith((".xml", ".musicxml")))
        text = z.read(name).decode("utf-8")
    else:
        text = open(path, encoding="utf-8").read()
    text = re.sub(r"<!DOCTYPE[^>]*>", "", text)
    text = re.sub(r"<\?xml[^>]*\?>", "", text)
    return ET.fromstring(text)


def data(path):
    """A file of the scan-bench repository's, named by the manifest."""
    full = os.path.join(ROOT, path)
    if not os.path.exists(full):
        sys.exit(f"{path} is not under {ROOT}: set BENCH_DATA to a clone of "
                 "https://github.com/fermata-music/scan-bench")
    return full


def write_key(song, folder):
    root = load_xml(data(song["key"]))
    drop = set(song.get("drop_parts", []))
    plist = root.find("part-list")
    for sp in list(plist):
        if sp.tag == "score-part" and sp.get("id") in drop:
            plist.remove(sp)
    for p in list(root.findall("part")):
        if p.get("id") in drop:
            root.remove(p)
    drop_verses = set(song.get("drop_verses", []))
    for note in root.iter("note"):
        for ly in note.findall("lyric"):
            if ly.get("number", "1") in drop_verses:
                note.remove(ly)
    ids = {}
    for k, sp in enumerate(plist.findall("score-part"), 1):
        ids[sp.get("id")] = f"P{k}"
        sp.set("id", f"P{k}")
    for p in root.findall("part"):
        p.set("id", ids[p.get("id")])
    ET.ElementTree(root).write(os.path.join(folder, "key.musicxml"), encoding="utf-8", xml_declaration=True)
    return root


def header_of(song, root):
    """What a person writes by hand before reading: the parts, key, time and
    the clefs the print opens with."""
    title = (root.findtext("work/work-title") or root.findtext("movement-title") or song["name"]).strip()
    lines = [f"# {song['name']}: the bench's header, made from the answer key (research/transcribe-bench.py)", "",
             f"title: {title}", ""]
    parts = root.findall("part")
    names = ["V", "P"] + [f"X{k}" for k in range(3, 10)]
    clefs = []
    for pid, part in zip(names, parts):
        staves = int(part.findtext("measure/attributes/staves") or 1)
        if staves == 1:
            lang = LANG2.get(song.get("lang", ""), None)
            lines.append(f'part {pid} "Voice" voice' + (f" lang={lang}" if lang else ""))
        else:
            lines.append(f'part {pid} "Piano" piano' + ("" if staves == 2 else f" staves={staves}"))
        first = part.find("measure/attributes")
        for st in range(1, staves + 1):
            name = "bass" if (staves > 1 and st == staves) else "treble"
            if first is not None:
                for c in first.findall("clef"):
                    if int(c.get("number", "1")) == st:
                        sign, line = c.findtext("sign"), c.findtext("line")
                        if (sign, line, c.findtext("clef-octave-change")) == ("G", "2", "-1"):
                            name = "treble8"
                            continue
                        name = {("G", "2"): "treble", ("F", "4"): "bass", ("C", "1"): "soprano",
                                ("C", "3"): "alto", ("C", "4"): "tenor"}.get((sign, line), name)
            name = song.get("clefs", {}).get(f"{pid}.{st}", name)
            clefs.append((pid, st, name, staves))
    first = parts[0].find("measure/attributes")
    fifths = int(first.findtext("key/fifths") or 0) if first is not None else 0
    mode = (first.findtext("key/mode") if first is not None else None) or "major"
    beats = first.findtext("time/beats") if first is not None else None
    beat_type = first.findtext("time/beat-type") if first is not None else None
    lines += ["", f"key {fifths} {mode}"]
    if beats:
        lines.append(f"time {beats}/{beat_type}")
    for pid, st, name, staves in clefs:
        default = "bass" if (staves > 1 and st == staves) else "treble"
        if name != default:
            lines.append(f"clef {pid}.{st} {name}")
    return "\n".join(lines) + "\n", "".join(CLEF_LETTER.get(c[2], "T") for c in clefs)


def prepare(args):
    manifest, chosen = songs(args.only)
    from PIL import Image
    for song in chosen:
        folder = os.path.join(BENCH, song["name"])
        os.makedirs(folder, exist_ok=True)
        pdf = data(song["scan"])
        pages = list(range(1, 1 + int(re.search(r"Pages:\s+(\d+)", run(["pdfinfo", pdf])).group(1))))
        pngs = []
        for k, p in enumerate(pages, 1):
            out = os.path.join(folder, f"p-{k}.png")
            if not os.path.exists(out):
                tmp = os.path.join(folder, "render")
                run(["pdftoppm", "-r", "300", "-gray", "-png", "-singlefile", "-f", str(p), "-l", str(p), pdf, tmp])
                im = Image.open(tmp + ".png").convert("L")
                cut = song.get("blank_above", {}).get(str(p))
                if cut:
                    im.paste(255, (0, 0, im.width, int(im.height * cut)))
                cut = song.get("blank_below", {}).get(str(p))
                if cut:
                    im.paste(255, (0, int(im.height * cut), im.width, im.height))
                im.save(out)
                os.remove(tmp + ".png")
            pngs.append(out)
        ims = [Image.open(p).convert("L") for p in pngs]
        ims[0].save(os.path.join(folder, "pages.pdf"), "PDF", resolution=300, save_all=True, append_images=ims[1:])
        root = write_key(song, folder)
        text, clefs = header_of(song, root)
        if song.get("header"):
            text = open(data(song["header"]), encoding="utf-8").read()
        open(os.path.join(folder, "header.fmn"), "w", encoding="utf-8").write(text)
        first_bar = root.find("part/measure").get("number", "1")
        first_bar = int(first_bar) if first_bar.lstrip("-").isdigit() else 1
        bars_key = len({m.get("number") for m in root.find("part").findall("measure")})
        json.dump({"pages": len(pngs), "clefs": clefs, "first_bar": first_bar, "bars": bars_key},
                  open(os.path.join(folder, "song.json"), "w"))
        print(f"{song['name']}: {len(pngs)} pages, clefs {clefs}, bars {first_bar} to {first_bar + bars_key - 1}")


def crops(args):
    """The bar crops for a model's reading, cut where Audiveris found the
    systems and bars (else where transcribe-guide.py finds them), checked
    against the key's count of bars."""
    _, chosen = songs(args.only)
    for song in chosen:
        folder = os.path.join(BENCH, song["name"])
        info = json.load(open(os.path.join(folder, "song.json")))
        pngs = [os.path.join(folder, f"p-{k}.png") for k in range(1, info["pages"] + 1)]
        book = os.path.join(folder, "omr", "pages.omr")
        if not os.path.exists(os.path.join(folder, "omr", "pages.mxl")):
            book = ""  # Audiveris did not finish: its project is not to be trusted
        work = os.path.join(folder, "work")
        shutil.rmtree(work, ignore_errors=True)
        r = subprocess.run([sys.executable, at("transcribe-guide.py"), "bars", work, *pngs,
                            "--first-bar", str(info["first_bar"]), "--clefs", info["clefs"]]
                           + (["--omr", book] if book else [])
                           + (["--from", song["from"]] if song.get("from") else [])
                           + (["--to", song["to"]] if song.get("to") else []),
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(f"{song['name']}: no crops: {r.stderr.strip()[-300:]}")
            continue
        got = sum(s["bars"][1] - s["bars"][0] + 1 for s in json.load(open(os.path.join(work, "systems.json"))))
        # the draft: Audiveris numbers its measures as the crops number their
        # bars (a courtesy sliver takes no number; a measure it did not export
        # leaves its bar out of the draft)
        merged = os.path.join(folder, "audiveris.musicxml")
        if os.path.exists(merged):
            r = subprocess.run([sys.executable, at("transcribe-xml2fmn.py"), merged,
                                os.path.join(folder, "header.fmn"), os.path.join(folder, "draft.fmn")],
                               capture_output=True, text=True)
            if r.returncode != 0:
                print(f"{song['name']}: no draft: {(r.stderr or r.stdout).strip()[-200:]}")
        print(f"{song['name']}: {got} bars cut ({'Audiveris' if book else 'found here'}), "
              f"the key has {info['bars']}{'' if got == info['bars'] else '  <- MISMATCH'}")


def homr(args):
    """homr's reading of every song (transcribe-homr.py): homr.musicxml,
    the pages' bar counts beside it, and homr-draft.fmn with Audiveris's
    words under the voice."""
    _, chosen = songs(args.only)
    tool = at("transcribe-homr.py")
    for song in chosen:
        folder = os.path.join(BENCH, song["name"])
        if not os.path.exists(os.path.join(folder, "work", "systems.json")):
            print(f"{song['name']}: no crops yet")
            continue
        out = os.path.join(folder, "homr.musicxml")
        r = subprocess.run([sys.executable, tool, "run", os.path.join(folder, "work"),
                            os.path.join(folder, "header.fmn"), out, "--miscounted", "keep"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(f"{song['name']}: {(r.stderr or r.stdout).strip()[-300:]}")
            continue
        words = os.path.join(folder, "draft.fmn")
        d = subprocess.run([sys.executable, tool, "draft", out, os.path.join(folder, "header.fmn"),
                            os.path.join(folder, "homr-draft.fmn")] + (["--words", words] if os.path.exists(words) else []),
                           capture_output=True, text=True)
        if d.returncode != 0:
            print(f"{song['name']}: no homr draft: {(d.stderr or d.stdout).strip()[-200:]}")
        off = [l for l in r.stdout.splitlines() if l.startswith("page") and "agrees" not in l]
        print(f"{song['name']}: {r.stdout.strip().splitlines()[-1].split(': ')[-1]}" + ("; " + "; ".join(off) if off else ""))


def audiveris(args):
    _, chosen = songs(args.only)
    if not (AUDIVERIS and TESSDATA):
        sys.exit("set AUDIVERIS to Audiveris's launcher and TESSDATA_PREFIX to a tessdata_best folder (research/README.md)")
    for song in chosen:
        folder = os.path.join(BENCH, song["name"])
        out = os.path.join(folder, "omr")
        shutil.rmtree(out, ignore_errors=True)
        os.makedirs(out)
        for stale in ("audiveris.musicxml", "draft.fmn"):
            if os.path.exists(os.path.join(folder, stale)):
                os.remove(os.path.join(folder, stale))
        env = dict(os.environ, TESSDATA_PREFIX=TESSDATA)
        if os.environ.get("AUDIVERIS_JAVA_HOME"):
            env["JAVA_HOME"] = os.environ["AUDIVERIS_JAVA_HOME"]
        try:
            done = subprocess.run(
                [AUDIVERIS, "-batch", "-export",
                 "-option", f"org.audiveris.omr.text.Language.defaultSpecification={song.get('lang', 'eng')}",
                 "-option", "org.audiveris.omr.text.tesseract.TesseractOrder.useLstm=true",
                 "-output", out, "--", os.path.join(folder, "pages.pdf")],
                capture_output=True, text=True, env=env, timeout=1800)
        except subprocess.TimeoutExpired:
            print(f"{song['name']}: Audiveris took over 30 minutes; left out")
            continue
        mxl = os.path.join(out, "pages.mxl")
        if not os.path.exists(mxl):
            print(f"{song['name']}: Audiveris exported nothing (exit {done.returncode}; its log: {out})")
            continue
        z = zipfile.ZipFile(mxl)
        name = next(n for n in z.namelist() if not n.startswith("META") and n.endswith(".xml"))
        raw = os.path.join(out, "pages.musicxml")
        open(raw, "wb").write(z.read(name))
        merged = os.path.join(folder, "audiveris.musicxml")
        header = os.path.join(folder, "header.fmn")
        for cmd in ([at("transcribe-omr-merge.py"), raw, header, merged],):
            r = subprocess.run([sys.executable, *cmd], capture_output=True, text=True)
            said = ((r.stdout if r.returncode == 0 else r.stderr) or r.stdout or r.stderr or "").strip()
            print(f"{song['name']}: {os.path.basename(cmd[0])}: {said.splitlines()[-1] if said else '(nothing said)'}")
            if r.returncode != 0:
                break


def score(args):
    _, chosen = songs(args.only)
    rows = []
    tot = {"notes": 0, "right": 0, "heard": 0, "sounds": 0, "sounds_right": 0, "bars": 0, "bars_right": 0, "syl": 0, "syl_right": 0, "syl_letters": 0}
    for song in chosen:
        folder = os.path.join(BENCH, song["name"])
        cand = os.path.join(folder, args.candidate)
        if not os.path.exists(cand):
            print(f"{song['name']:32s} (no {args.candidate})")
            continue
        js = os.path.join(folder, ".score.json")
        r = subprocess.run([sys.executable, at("transcribe-eval.py"),
                            os.path.join(folder, "key.musicxml"), cand, "--json", js,
                            "--skip", ",".join(song.get("key_differs", {})),
                            "--respell", ",".join(song.get("print_words", []))],
                           capture_output=True, text=True)
        if r.returncode != 0:
            said = (r.stderr or r.stdout or "").strip() or "(nothing said)"
            print(f"{song['name']:32s} does not score: {said.splitlines()[-1][:120]}")
            continue
        s = json.load(open(js))
        rows.append((song["name"], s))
        tot["notes"] += s["notes_checked"]
        tot["right"] += round(s["recall"] * s["notes_checked"])
        tot["heard"] += round(s["recall_heard"] * s["notes_checked"])
        tot["sounds"] += s["sounds"]
        tot["sounds_right"] += s["sounds_right"]
        tot["bars"] += s["bars"]
        tot["bars_right"] += s["bars_right"]
        tot["syl"] += s["syllables"]
        tot["syl_right"] += s["syllables_right"]
        tot["syl_letters"] += s["syllables_letters_right"]
        print(f"{song['name']:32s} notes {100 * s['recall']:5.1f}% ({100 * s['recall_heard']:5.1f}% heard, "
              f"{100 * s['sounds_right'] / max(1, s['sounds']):5.1f}% sounds) of {s['notes_checked']:4d}  "
              f"bars {s['bars_right']:3d}/{s['bars']:3d}  syllables {s['syllables_right']:3d} "
              f"({s['syllables_letters_right']:3d}) of {s['syllables']:3d}")
    if tot["notes"]:
        print(f"{'all':32s} notes {100 * tot['right'] / tot['notes']:5.1f}% ({100 * tot['heard'] / tot['notes']:5.1f}% heard, "
              f"{100 * tot['sounds_right'] / max(1, tot['sounds']):5.1f}% sounds) of {tot['notes']:4d}  "
              f"bars {tot['bars_right']:3d}/{tot['bars']:3d}  syllables {tot['syl_right']:3d} "
              f"({tot['syl_letters']:3d}) of {tot['syl']:3d}")
    if args.json:
        json.dump({"songs": {n: s for n, s in rows}, "total": tot}, open(args.json, "w"), indent=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--only")
    p = sub.add_parser("audiveris")
    p.add_argument("--only")
    p = sub.add_parser("homr")
    p.add_argument("--only")
    p = sub.add_parser("crops")
    p.add_argument("--only")
    p = sub.add_parser("score")
    p.add_argument("candidate")
    p.add_argument("--only")
    p.add_argument("--json")
    a = ap.parse_args()
    {"prepare": prepare, "audiveris": audiveris, "crops": crops, "homr": homr, "score": score}[a.cmd](a)


if __name__ == "__main__":
    main()
