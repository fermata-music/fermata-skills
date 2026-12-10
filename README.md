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
