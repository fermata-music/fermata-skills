#!/usr/bin/env python3
"""The .fmn compiler and the format's spec come from a copyist release, never from a copy here.

  pin_copyist.py pin VERSION [--from DIR]   fetch release VERSION's assets (or take them from DIR,
                                            a release's dist/ built locally), check them against its
                                            SHA256SUMS, and put them in the skill: bin/fmn-*,
                                            bin/SHA256SUMS, bin/COPYIST_VERSION, references/format.md
  pin_copyist.py check [--offline]          the committed binaries and spec are the pinned release's:
                                            each file's sum is in bin/SHA256SUMS, and (online) that
                                            file is the release's own SHA256SUMS, renamed

copyist: https://github.com/fermata-music/copyist (MIT OR Apache-2.0); its docs/skill-boundary
counterpart in Fermata is docs/skill-boundary.md.
"""
import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request

REPO = "https://github.com/fermata-music/copyist"
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "plugins", "scan-to-score", "skills", "scan-to-score")
BIN = os.path.join(SKILL, "bin")
FORMAT = os.path.join(SKILL, "references", "format.md")
# the release's names, and the names score.py looks for (fmn-<system>-<arch>)
TARGETS = {
    "fmn-aarch64-apple-darwin": "fmn-darwin-arm64",
    "fmn-x86_64-apple-darwin": "fmn-darwin-x86_64",
    "fmn-x86_64-unknown-linux-musl": "fmn-linux-x86_64",
    "fmn-aarch64-unknown-linux-musl": "fmn-linux-arm64",
    "fmn-x86_64-pc-windows-gnu.exe": "fmn-windows-x86_64.exe",
}
SPEC = {"format.md": "format.md"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_sums(text):
    sums = {}
    for line in text.splitlines():
        if line.strip():
            digest, name = line.split(None, 1)
            sums[name.lstrip("*").strip()] = digest.lower()
    return sums


def fetch(version, name, to):
    url = f"{REPO}/releases/download/{version}/{name}"
    with urllib.request.urlopen(url, timeout=120) as r, open(to, "wb") as f:
        shutil.copyfileobj(r, f)


def release_sums(version, source):
    if source:
        return open(os.path.join(source, "SHA256SUMS"), encoding="utf-8").read()
    with urllib.request.urlopen(f"{REPO}/releases/download/{version}/SHA256SUMS", timeout=60) as r:
        return r.read().decode()


def ours(sums):
    """The release's sums under the names the skill keeps them by."""
    names = {**TARGETS, **SPEC}
    missing = [n for n in names if n not in sums]
    if missing:
        sys.exit(f"the release's SHA256SUMS lacks {', '.join(missing)}")
    return {names[n]: sums[n] for n in names}


def pin(version, source):
    sums = parse_sums(release_sums(version, source))
    with tempfile.TemporaryDirectory() as tmp:
        for name in {**TARGETS, **SPEC}:
            got = os.path.join(tmp, name)
            if source:
                shutil.copyfile(os.path.join(source, name), got)
            else:
                fetch(version, name, got)
            if sha256(got) != sums[name]:
                sys.exit(f"{name}: its sum is not the one the release's SHA256SUMS gives; nothing was changed")
        os.makedirs(BIN, exist_ok=True)
        for name, kept in TARGETS.items():
            shutil.copyfile(os.path.join(tmp, name), os.path.join(BIN, kept))
            os.chmod(os.path.join(BIN, kept), 0o755)
        shutil.copyfile(os.path.join(tmp, "format.md"), FORMAT)
    with open(os.path.join(BIN, "SHA256SUMS"), "w", encoding="utf-8", newline="\n") as f:
        for kept, digest in sorted(ours(sums).items()):
            f.write(f"{digest}  {kept}\n")
    with open(os.path.join(BIN, "COPYIST_VERSION"), "w", encoding="utf-8", newline="\n") as f:
        f.write(version + "\n")
    print(f"pinned copyist {version}: {len(TARGETS)} builds of fmn and the format's spec")


def check(offline):
    version = open(os.path.join(BIN, "COPYIST_VERSION"), encoding="utf-8").read().strip()
    kept = parse_sums(open(os.path.join(BIN, "SHA256SUMS"), encoding="utf-8").read())
    bad = []
    for name in list(TARGETS.values()) + ["format.md"]:
        path = FORMAT if name == "format.md" else os.path.join(BIN, name)
        if not os.path.exists(path):
            bad.append(f"{name}: missing")
        elif sha256(path) != kept.get(name):
            bad.append(f"{name}: not the file bin/SHA256SUMS names")
    if not offline:
        if ours(parse_sums(release_sums(version, None))) != kept:
            bad.append(f"bin/SHA256SUMS is not copyist {version}'s SHA256SUMS")
    if bad:
        sys.exit("\n".join(bad) + f"\nrun scripts/pin_copyist.py pin {version}")
    print(f"ok: copyist {version}" + (" (sums not checked against the release)" if offline else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pin")
    p.add_argument("version")
    p.add_argument("--from", dest="source")
    c = sub.add_parser("check")
    c.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    if a.cmd == "pin":
        pin(a.version, a.source)
    else:
        check(a.offline)


if __name__ == "__main__":
    main()
