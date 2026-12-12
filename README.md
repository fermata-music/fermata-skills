# Fermata skills

## scan-to-score: sheet music to MusicXML

A plugin for Claude Code that turns scanned or photographed sheet music
into MusicXML you can open in MuseScore, Dorico, Sibelius, Finale or any
notation app, and hear in [Fermata](https://app.fermatissimo.com).

Two readers go through every bar: [homr](https://github.com/liebharc/homr),
an open music-reading model that runs on your machine, and Claude, which
reads each system of the scan with homr's reading as a draft. A compiler
refuses any bar whose rhythm does not add up. Where the two readers still
disagree about a notehead or an accidental, you are asked about exactly
that, on a page in your browser, with the bar from your scan in front of
you. The same page then opens the finished score in Fermata.

Built for songs for voice and piano and for solo piano, in print.

**How well it reads:** about 99% of the notes right before you answer
anything, on songs it had never seen; the corpus, the numbers and what
has not been measured are in [QUALITY.md](QUALITY.md).

### The open music readers on their own

Before settling on homr, we tried the open optical music recognition
(OMR) programs alone, with no language model, on songs for voice and
piano printed 1786 to 1927 (IMSLP scans, about 300 dpi). Notes right
means against a checked transcription, before anyone corrected
anything. Each figure is one run.

| Reader | Fair set: 8 songs it had never seen, 6,703 notes | Bench: 14 songs (Audiveris 15), most in homr's training music |
| --- | --- | --- |
| [homr](https://github.com/liebharc/homr) 0.7 | **88.5%** (72% to 100% a song) | 88.8% |
| [Audiveris](https://github.com/Audiveris/audiveris) | 55.2% (seven songs) | 53.3% |
| [Polyphonic-TrOMR](https://github.com/NetEase/Polyphonic-TrOMR), its published weights | | 46.8% |
| [oemer](https://github.com/BreezeWhite/oemer) | | not scored: it merges the voice into the piano |

- **homr** found the right number of bars on 29 of 32 bench pages and
  keeps the voice and the piano's two staves apart. It reads no words.
  On the three bench songs outside the corpus it was trained on, it
  read 94.8%. It runs on a CPU at about 17 s a page. Where it fails, it
  fails in specific ways:
  - tuplets not marked on every group (Chausson: 60.5% of the notes,
    with 96 to 100% of the pitches right)
  - ottava lines, which it ignores
  - key signatures of five or six sharps or flats (Lang 58.7%; on the
    fair set, Godard's five flats 72% and Lassen's six 81%)
  - a single accidental, missed now and then
  - an extra bar on two pages
- **Audiveris** reads the words (505 of 892 syllables on the fair
  set) but gets barely half the notes. It was still useful for the
  words and for finding systems and bars.
- **oemer** and **Polyphonic-TrOMR** were dropped. homr's own models
  build on both.

**Agreement as a check.** A reading you can trust needs two readers
that make different mistakes. On the bench's five hardest songs
(measured 2026-11-24):
- Claude (Fable 5.2) and homr agreed on 76.5% of the bars of a part,
  and those bars were right 96.6% of the time.
- Where Claude, homr and a second, independent Claude reading all
  agreed (60% of bars), one unit in 184 was wrong (99.5% right).

On the other ten bench songs, a Claude reading and homr agreed on 77%
of the bars and were right in 98.6% of them. Two open readers checking
each other with no language model (homr against Audiveris, say) has
not been measured. Given Audiveris's 53%, few bars would pass.

Two cautions:
- Twelve of the fifteen bench songs are in the OpenScore Lieder
  Corpus, which homr was trained on (as engraved renders, not these
  scans), so the bench flatters homr. Quote the fair set instead.
- On the bench, the reference transcriptions are not always the
  printed edition, so "wrong" there may overstate the errors by up to
  half.

**Public-domain music only.** Claude may not be used to transcribe
music still under copyright, and declines to. Use it on public-domain
editions (in the US, published before 1931) or music you hold the
rights to: see [QUALITY.md](QUALITY.md#copyright-public-domain-music-only).

## Install

In Claude Code:

```
/plugin marketplace add fermata-music/fermata-skills
/plugin install scan-to-score@fermata
```

Then ask: "transcribe this scan to MusicXML" with a PDF or page images.

## What it puts on your machine

Nothing until you first use it, and then, after telling you:

- **homr 0.7.1** and the libraries it runs on, about 550 MB, in a folder
  of its own (`~/.cache/scan-to-score`), fetched from PyPI.
  homr is AGPL-3.0 software by its own authors; it is not part of this
  plugin, and running it on your own machine asks nothing of you.
- **uv**, a small program that fetches the Python homr needs, if you do
  not have it, from its own releases, checked against their checksums.

The reading itself is done by Claude on your own plan, a subagent for
each system of the score (or the `claude` command, one request a system).

Your scan and your score stay on your machine. The page that opens the
review is served on your machine only, and hands the score to Fermata
inside your browser, where it is kept in that browser's library; the
music is not uploaded. Fermata is a website (app.fermatissimo.com) and
counts its use as it does for every visitor, without names or music;
when you finish a review it adds seven numbers to that: how many bars
the piece has, how many were doubted and how many questions were asked,
how many you answered and how many answers changed something, how many
bars you flagged and how many were corrected.

## What is in the plugin

- `skills/scan-to-score/`: the instructions Claude follows, the
  scripts, and the `.fmn` compiler, `fmn`, built for macOS (Intel and
  Apple silicon), Windows and Linux (`bin/`). The compiler and the
  format it reads (`references/format.md`) are
  [copyist](https://github.com/fermata-music/copyist)'s, from the
  release named in `bin/COPYIST_VERSION` and checked against its
  `SHA256SUMS` (`scripts/pin_copyist.py`).

## Licence

Apache-2.0: see `LICENSE` and `NOTICE`. The `fmn` builds are copyist's,
under MIT OR Apache-2.0. homr and uv are not part of this repository and
keep their own licences. The name Fermata is not licensed
with the code.
