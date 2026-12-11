# Research: measuring and tuning the reading

These scripts measure the scan-to-score pipeline and try changes to it. They
are not part of the plugin: nothing here ships to someone who installs it.
They load the plugin's own scripts
(`plugins/scan-to-score/skills/scan-to-score/scripts/`), so they always
measure the code the plugin ships. `QUALITY.md`'s numbers come from them.

| Script | What it does |
| --- | --- |
| `transcribe-bench.py` | The bench: prepares each song of `transcribe-bench.json`, reads it, and scores the reading against its answer key |
| `transcribe-settle.py` | Puts two readings' disagreements to the model |
| `transcribe-agree.py` | Where two readings agree, and how often agreement is right |
| `transcribe-compare.py` | Engraves the reading's bars and asks the model to compare them with the scan's crops |
| `transcribe-verify.py`, `transcribe-recheck.py` | Check a reading against the noteheads on the page |
| `transcribe-doubt.py` | The bars most likely wrong, worst first, for a person to proof |
| `transcribe-omr-merge.py` | Folds an OMR reading's parts back into the header's |
| `transcribe-engrave-bars.mjs` | Engraves bars with the Verovio build Fermata uses (6.2.0, fetched once into `.cache/`) |
| `omr-pairs.py`, `omr-lyrics-recall.py` | Data and measures for the OMR model work |

`pip install -r research/requirements.txt` for the Python packages. The
scripts that read by the API need `ANTHROPIC_API_KEY`, or `claude -p`.

## The data

Nothing scanned is committed here. The bench's sixteen songs, each the pages
of a public-domain scan and a checked answer key, are the
[scan-bench](https://github.com/fermata-music/scan-bench) repository's
(public domain and CC0). Clone it and name the clone in `BENCH_DATA`:

```
git clone https://github.com/fermata-music/scan-bench
BENCH_DATA=scan-bench python research/transcribe-bench.py prepare
```

Each song's work goes in `BENCH_WORK/NAME/`, or `BENCH_DATA/work/NAME/` when
that is not set (scan-bench ignores `work/`). The manifest,
`transcribe-bench.json`, says for each song which files of scan-bench it
uses and how it is scored.

## Audiveris

`transcribe-bench.py audiveris` runs [Audiveris](https://github.com/Audiveris/audiveris)
(AGPL-3.0, not part of this repository) as a free second reader. Set
`AUDIVERIS` to its launcher and `TESSDATA_PREFIX` to a folder of Tesseract's
`tessdata_best` models (`AUDIVERIS_JAVA_HOME` if Java is not on the path).
The bench asks for Tesseract's LSTM engine
(`TesseractOrder.useLstm`), an option that is not in Audiveris's releases:
it is offered upstream in [Audiveris#1203](https://github.com/Audiveris/audiveris/pull/1203),
with a staff-line fix the bench also needs,
[Audiveris#1202](https://github.com/Audiveris/audiveris/pull/1202). Until they
are merged, build Audiveris from those two branches.
