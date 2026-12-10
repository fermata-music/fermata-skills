# Research: measuring and tuning the reading

These scripts measure the scan-to-score pipeline and try changes to it. They
are not part of the plugin: nothing here ships to someone who installs it.
They load the plugin's own scripts
(`plugins/scan-to-score/skills/scan-to-score/scripts/`), so they always
measure the code the plugin ships. `QUALITY.md`'s numbers come from them.

| Script | What it does |
| --- | --- |
| `transcribe-bench.py` | The bench: fetches each song of `transcribe-bench.json`, reads it, and scores the reading against its answer key |
| `transcribe-settle.py` | Puts two readings' disagreements to the model |
| `transcribe-agree.py` | Where two readings agree, and how often agreement is right |
| `transcribe-compare.py` | Engraves the reading's bars and asks the model to compare them with the scan's crops |
| `transcribe-verify.py`, `transcribe-recheck.py` | Check a reading against the noteheads on the page |
| `transcribe-doubt.py` | The bars most likely wrong, worst first, for a person to proof |
| `transcribe-omr-merge.py` | Folds an OMR reading's parts back into the header's |
| `transcribe-engrave-bars.mjs` | Engraves bars with the Verovio build Fermata uses (6.2.0, fetched once into `.cache/`) |
| `omr-pairs.py`, `omr-lyrics-recall.py` | Data and measures for the OMR model work |
| `audiveris-lstm.patch` | The fix to Audiveris the bench runs it with. It is a patch to Audiveris and is under Audiveris's licence, the AGPL-3.0, not this repository's |

`pip install -r research/requirements.txt` for the Python packages. The
scripts that read by the API need `ANTHROPIC_API_KEY`, or `claude -p`.

## The data

Nothing scanned is committed here. The bench reads the paths in its
manifest (answer keys, headers, hand-cut PDFs) from `BENCH_DATA`, or from
the current folder when that is not set. Today that is a Fermata checkout:
the answer keys are its public-domain fixtures, and the scans sit in its
git-ignored `fixtures/private/`. Each song's work goes in
`BENCH_DATA/fixtures/private/bench/NAME/`.

The write-up of these experiments, with the reasons behind each step, is in
Fermata's `docs/transcribing.md` and `docs/omr-model.md`.
