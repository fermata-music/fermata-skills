---
name: scan-to-score
description: Turn scanned or photographed sheet music (a PDF or page images) into accurate MusicXML that opens in MuseScore, Dorico, Sibelius, Finale or any notation app. Use this whenever someone wants to transcribe, digitise, import, OCR or "scan" printed music, convert a score PDF to MusicXML or an editable score, or asks for optical music recognition (OMR), even if they do not say MusicXML. It reads the pages with an open music-reading model, has Claude read every system against that draft, checks each bar with a compiler, and then asks the person a handful of pointed questions only where the two readers disagree. Built for songs for voice and piano and for solo piano.
---

# Transcribe sheet music to MusicXML

A scan goes in; a MusicXML file comes out, with the few places worth a
person's eye put to them as small questions. Two readers that fail in
different ways read every bar: **homr**, an open music-reading model that
runs on this machine, and **Claude**, which reads each system of the scan
with homr's reading as a draft. A compiler refuses any bar whose rhythm
does not add up, so what comes out always opens. Where the two readers
still disagree about one notehead or one accidental, the person is asked
about exactly that, with the bar cut from the scan in front of them.

How good it is, as measured so far: the same reading method, with
another program finding the bars, read 99.7% of 6,703 notes correctly on
eight songs it had never seen, before any question was asked; the
questions (none to 15 a song) then pointed at seven of the eight bars
that were wrong. The skill exactly as packed has been run on one of
those songs, both ways of reading: every note right, four to six of
138 syllables off (hyphens and spelling), no questions. Say "about 99% of the notes" to a person, not
more.

It needs Claude Code on the person's own machine (its subagents do the
reading, and the music-reading model runs there) and about 600 MB of
disk for that model. It runs on macOS, Windows and Linux.

## What it is for, and what it is not

Good for: songs for voice and piano, solo piano, printed (engraved) music,
scans at about 300 dpi or clean phone photos taken flat.

Say so and stop, rather than produce something poor, when the music is:
handwritten; for more than a voice and a piano (choir, chamber, orchestra);
or guitar tablature. The format writes endings, D.C./D.S./coda jumps,
cross-staff notes, tremolos, pedal marks, ottavas, chord symbols, figured
bass and nested tuplets (`references/format.md`); a mark it does not write
can be left out: tell the person which marks were.

Only transcribe music the person has the right to copy. Public-domain
editions are the ordinary case.

## The steps

All commands are `python3 <this skill>/scripts/score.py ...` (on Windows
the command is usually `python` or `py`; use whichever the machine has). Pick a
working folder for the piece (`DIR` below), next to the person's scan.
Every step keeps what it made, so a step that stops can be run again.

### 1. Check the tools (first use only)

```
score.py check            # says what is there and what is missing
score.py check --install  # installs homr (about 550 MB, once) and builds the compiler if needed
```

Tell the person before installing: homr is a 550 MB download into a
folder of its own (`~/.cache/scan-to-score`), and nothing else on
their machine changes. It is installed by `uv`, a small program that
brings the Python homr needs; if `uv` is not on the machine the command
fetches it into the same folder, checked against its release's checksum.
The compiler ships built for macOS, Windows and Linux (copyist's release
named in `bin/COPYIST_VERSION`, checked against its `SHA256SUMS`); on any
other machine `--install` builds that release from copyist's source with
cargo, which needs Rust (rustup.rs).

If the machine has no `python3` to run `score.py` with at all (common on
Windows), install `uv` first (https://docs.astral.sh/uv/, one command)
and run every command as `uv run --python 3.12 <this skill>/scripts/score.py ...`.

### 2. Pages

```
score.py pages DIR scan.pdf [--first 3 --last 6]    # or page images in order
```

This writes each page as `DIR/pages/p-N.png`, has homr read them (about
20 s a page) and prints what homr saw on each page: parts, staves,
systems, bars, key and time.

### 3. Write the header

Look at the first page yourself (Read `DIR/pages/p-1.png`) and write
`DIR/header.fmn`: the title and composer as printed, the parts, the key,
the time, the tempo words. No bars. `references/format.md` is the format;
the header is its first block. For a song:

```
title: Morgenlied, Op. 33 No. 1
composer: Anton Rubinstein
lyricist: Ludwig Uhland

part V "Voice" voice lang=de
part P "Piano" piano

key -3 major
time 4/4
tempo "Andante"
```

Take the key and time from the print, not from homr's line: homr gets the
key signature wrong on some pages (that is one of the questions later).
Count the sharps or flats on the first staff carefully; everything else is
read in this key. `lang` is the language sung (it decides nothing about
the notes). For solo piano, one `part P "Piano" piano` line.

### 4. Read

```
score.py read DIR --clefs TTB          # voice and piano; TB for piano alone
```

`--clefs` names each staff's clef in a full system, top to bottom (T
treble, B bass). Use `--first-bar 0` when the piece starts with a pickup
bar, and `--from P:S` / `--to P:S` (page:system) when the scan holds more
than the piece. These are remembered: every later call is just
`score.py read DIR`.

The first call finds every system and bar. Then the systems are read one
at a time, **each by a subagent of yours**, and the same command drives
it. Each call does one step and tells you the next:

- It prints `ASK system N of M` with the path of a request file, and
  under `NEXT:` the exact task to give a subagent. Start one subagent
  for that system with that task, word for word (the Agent or Task
  tool; a general-purpose agent; the most capable model you can give
  it, since reading music from a picture is hard). The subagent looks
  at the system's crops, writes its bars to a file and runs the same
  command, which compiles them: `ACCEPTED`, or `REFUSED` with the
  compiler's words, after which the subagent corrects and tries again.
- When the subagent has finished, run `score.py read DIR` yourself. It
  prints the next system's `ASK`. Repeat until it stops asking.

One subagent for each system, a fresh one each time, one after another:
each system needs the one before it accepted (ties and words run on),
so do not start two at once, and do not read the systems yourself in
this conversation; a reader that has only its own system in front of it
reads better, and your context stays clear for the person. Tell the
person how many systems there are before you start (a three-page song
has about twelve, at under a minute each) and say a word every few
systems.

When every system is accepted the same command writes:

- `DIR/score.fmn`: the transcription as text, and `DIR/score.read.fmn`, the same as first read
- `DIR/score.musicxml`: the result
- `DIR/questions/`: the questions

If a system is refused three times, the command says which and stops.
Read that system's crops yourself (`DIR/work/sNN-*.png`), write its bars
into `DIR/work/read/sNN.fmn` by the format, delete
`DIR/work/read/sNN.error`, and run `read` again: it goes on from there.

**Without subagents.** If this session cannot start subagents, add
`--via claude` to the first call: the command then reads every system
itself, one `claude -p` request each on the person's plan, with no
steps in between (it needs the `claude` command on the PATH, and takes
from under a minute to several minutes a system). `--model` names the
model for that route.

### 5. The review, in Fermata

```
score.py review DIR
```

Run it in the background and tell the person a page has opened in their
browser with one button, **Open in Fermata**. A browser opens a new tab
only on a press, so they must press it. Fermata (a free score player)
opens with the score already in it: it plays, each question sits on the
bar it is about with their scan beside it, and they can mark any other
bar as wrong and say why. The score and the scan go from this machine to
Fermata's tab inside the browser; the music is not uploaded (at the end
Fermata counts the review: bars, questions, corrections, numbers only). Ask them to keep
the first page open: it connects Fermata to you.

Most answers work themselves into the score at once, with nothing for
you to do. The command returns when one of two things happens:

- **The person asks something of you.** It prints each item: an `ANSWER`
  that could not apply itself (with the question, what they chose and
  what that means), or a `FLAG` on a bar with their note. For each, look
  at that bar's crops (`DIR/work/sNN-bBB-*.png`, or the picture named),
  mend the bar in `DIR/score.fmn` (`references/answers.md`), then

  ```
  score.py finish DIR
  ```

  which compiles, marks those items as mended and sends Fermata the new
  score; then run `score.py review DIR` again to go on waiting. Be quick
  and say what you are doing: Fermata is showing them "Claude is fixing
  bar N". If you cannot tell what is printed, ask them in the chat.
- **The review is finished.** It prints what the review came to: the
  piece's bars, how many were doubted, how many corrected. Give the
  person that account, anything left out (marks the format cannot
  write), and where `DIR/score.musicxml` is. The page and Fermata both
  offer the file as a download.

If it returns saying nothing was asked, run it again: the person is
still looking.

No questions means the two readers agreed everywhere: say so, and that
agreement is strong evidence but not proof. The review still opens, so
they can listen and mark a bar.

The questions never block the result. `score.musicxml` is there from the
moment the reading ends.

If no browser can be opened from here (a remote or headless session),
give them the address the command prints, to open on the same machine.
The page can also show the questions itself ("Answer the questions on
this page instead"), for a Fermata that does not take a review; and if
no page can be opened at all, read `questions/questions.json` and ask
each question in the chat, naming the bar and the picture's path.

## When something goes wrong

- **homr found no staves on a page, or the bar counts look wrong**: the
  scan may be too small or skewed. Ask for a 300 dpi scan. A system whose
  barlines were not plain is reported by `read`, and becomes a question.
- **The header's key or time was wrong** (the key question's answer says
  so): correct `header.fmn` and run `score.py read DIR --clefs ... --only 1-N`
  to read everything again; it costs the same as the first reading, so
  tell the person first.
- **A system's bar count was wrong** (a "bars" question's answer):
  `score.py read DIR --clefs ... --bars S=N`, as that option's `means`
  says. The bars are cut and numbered again and everything is read again.
- **A fix the person asked for does not compile.** `finish` names the
  bar; mend it and finish again. Until it compiles, Fermata keeps the
  score it has.
- **Reading again replaces `score.fmn`.** `--only`, `--bars` and
  `--relayout` start from the reading, so corrections already worked in
  are gone from `score.fmn` (the old file is kept beside it as
  `score.fmn.<time>.bak`, and the command says so). Do the rereading
  first and the answers after; if answers were already worked in, put
  them in again from `answers.json`.
- **Another piece** goes in another folder. `score.py pages DIR ... --fresh`
  starts a folder again from new pages.
- **A bar will not compile after an edit**: every voice line must fill the
  bar. `references/format.md` has the rules; the compiler's message names
  the bar, the voice and by how much it is off.
