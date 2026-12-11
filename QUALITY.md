# How well scan-to-score reads

What has been measured, on what music, and what has not. Every figure
here is one run, on a few dozen songs; read them as evidence, not as a
guarantee. No bar is ever certain, which is why the review asks
questions.

## Copyright: public-domain music only

Claude may not be used to transcribe music that is still under
copyright. Anthropic's Usage Policy forbids using Claude to infringe
intellectual property, and reading a copyrighted score into MusicXML
note for note is a copy of it. Claude declines such requests, and
scan-to-score is built and tested only for:

- **public-domain editions**: in the United States, music published
  before 1931; elsewhere, usually a composer dead more than 70 years.
  Both the composition and the edition count: a modern engraving or an
  editor's additions can be under copyright when the music is not.
  IMSLP marks the status of each scan by country.
- **music you hold the rights to**, such as your own composition or
  arrangement.

Every piece in the corpora below is a public-domain print. The scans,
answer keys and readings are not in this repository.

## The corpora

### The fair set: eight songs the readers had never seen

Chosen on 2026-11-24 to be a fair test: engraved prints of one voice and
piano, each by a composer absent from the OpenScore Lieder Corpus (the
music homr was trained on), and none of them in PDMX's list of 254,077
scores by title. Scans from IMSLP, 25 pages, 411 bars, 6,703 notes,
1,046 sung syllables, in four languages, printed 1836 to 1902.

| Song | Print | What makes it hard |
| --- | --- | --- |
| Jensen, Fernsicht, Op. 14 No. 2 | Leuckart, 1876 | constant sixteenths, ottava lines |
| Lassen, Ich ging hinaus, Op. 58 No. 2 | Hainauer, 1877 | six flats, triplets |
| Marschner, Wo?, Op. 92 No. 3 | Nagel, 1836 | oblong, grey print |
| Rubinstein, Morgenlied, Op. 33 No. 1 | Kistner, c. 1858 | four sharps |
| Godard, Je ne veux pas d'autres choses, Op. 11 | Durand, c. 1872 | five flats, hollow noteheads |
| Widor, Il tempo passato, Op. 32 No. 2 | Hamelle (facsimile) | Italian, grace notes |
| Chadwick, Rose Guerdon, Op. 8 No. 1 | Schmidt, 1882 | |
| Foote, The Rose and the Gardener, Op. 51 No. 1 | Schmidt, 1902 | |

A ninth, Lalo's Souvenir, was dropped: its torn first page defeated
both layout programs, as did the French reserve (a 150 dpi library
scan). Two prints in ten could not be laid out at all.

**The answer key** is the first reading corrected by hand, in three
passes: the 190 bars a doubt check marked; the 99 undoubted bars that an
independent third reading (Claude Opus 5.5, with no draft) disputed;
and 40 bars drawn at random from the 122 no reader disputed. Eight bars
were corrected, none of them in the random 40. The 82 bars no person
read are therefore probably right, at most about six of them wrong (95%
confidence, from none in forty).

### The bench: sixteen songs used for development

Songs for voice and piano in Italian, German, French and English,
printed 1786 to 1927, scans from IMSLP. Fifteen keys are the
OpenScore Lieder Corpus's checked transcriptions (CC0). The scans' pages
and the keys are published as
[scan-bench](https://github.com/fermata-music/scan-bench). The method was
tuned on these, and homr was trained on that corpus, so the bench
flatters both. Its figures are below for completeness; the fair set is
the one to quote.

## Results

### Notes, bars and words, on the fair set

Against the corrected key, the reading as first made, before any
question was asked. The layout (systems and bars) came from Audiveris
and homr together, and the draft's words from Audiveris.

| Reader | Notes right | Bars right in every note and word | Syllables right |
| --- | --- | --- | --- |
| Claude Fable 5.2 on homr's draft (the method of this skill) | **99.7%** of 6,703 | **402 of 411** | **1,046 of 1,046** |
| Claude Opus 5.5, no draft | 91.1% | 205 of 411 | 1,007 of 1,046 |
| homr 0.7 alone | 88.5% | (no words) | (no words) |
| Audiveris alone (seven songs) | 55.2% | 68 of 343 | 505 of 892 |

homr alone ranged from 72% (Godard's five flats) and 81% (Lassen's six
flats with triplets) to 97 to 100% (Widor, Foote). The model calls cost
$31.12 for the eight songs, about $4 a song.

### The questions

On the same first readings the review asked 54 questions over the
eight songs' 411 bars, from none to 15 a song, and they pointed at
seven of the eight bars that were wrong. The one missed was Godard's
bar 19, a damaged flat that both readers took for no sign: when both
readers agree there is no question. Nearly all 54 were answered "as
read": that is the price of finding the seven.

Of the eight wrong bars, five held a wrong note or accidental (three of
them accidentals in Godard's five flats), two a grace note a step too
high, and one a grace note placed in the next bar.

### The skill as packed, end to end

The packaged skill finds the bars with homr alone (no Audiveris), and
its draft has no words. It has been run on one song of the fair set,
Foote's The Rose and the Gardener (35 bars), on 2026-11-25:

| Route | Notes right | Syllables right | Bars right in everything | Questions | Time and cost |
| --- | --- | --- | --- | --- | --- |
| `claude -p`, one request a system | 507 of 507 | 132 of 138 | | none | $2.70 |
| subagents, one a system (3 of 11 refused by the compiler and corrected) | 507 of 507 | 134 of 138 | 33 of 35 | none | about 6 minutes |

The syllables missed were hyphenation and spelling. One song is one
song: the 99.7% above was measured with Audiveris's layout and its words
in the draft, and the other seven songs have not been read this way.

### The bench

| Reader, on the five hardest bench songs (166 bars) | Notes right | Bars right | Syllables right | Cost |
| --- | --- | --- | --- | --- |
| Claude Fable 5.2 on Audiveris's draft | 97.5% | 110 of 166 | 486 of 507 | $21.88 |
| Claude Fable 5.2 on homr's draft | 99.1% | 126 of 166 | 487 of 507 | $17.32 |

On all fifteen bench songs that could be laid out (570 bars), an earlier
form of the pipeline (Claude Opus 5.5 on Audiveris's draft, then one
recheck) read 96.6% of the notes; Audiveris alone, 53.3%. Running the
same pipeline twice moved a song by one to five points either way.

## What has not been measured

- **Phone photographs.** Every figure above is from scans of engraved
  prints at about 300 dpi.
- **Solo piano** on its own set; the piano parts of the songs are the
  only measure.
- **Choral, chamber and orchestral scores, handwriting, tablature and
  lead sheets**: not supported, and the skill says so.
- **Marks added after these runs** (endings, repeats and jumps,
  cross-staff notes, tremolos, pedal, ottavas, chord symbols, nested
  tuplets): written by the format since 2026-11-29, not yet measured.
- **Other Claude models.** The skill reads with whatever model its
  subagents run on; the figures are for Fable 5.2 at high effort. Haiku
  5.5 read markedly worse on the bench (80 to 97%).
- **Repeat runs.** Each figure is one run; readings vary from run to run.

## How to say it

To a person: "about 99% of the notes right before you answer anything,
and the questions point at most of what is left". Not more.
