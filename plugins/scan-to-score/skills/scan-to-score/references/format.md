## The format

One statement a line; `#` starts a comment. Metadata first, then the
parts, then the defaults, then the bars.

```
title: Voi che sapete          # also: subtitle work number composer lyricist
composer: W. A. Mozart         #       arranger source rights transcriber
                               #       transcribed (a date) notes
part V "Cherubino" voice lang=it      # a sung part: program 54, voice.vocals
part P "Piano" piano                  # two staves, program 1
# other options: staves=N program=N (MusicXML's 1-based) sound=voice.soprano

key -2 major                   # fifths, flats negative; major or minor
time 2/4
clef V treble                  # treble treble8 bass alto tenor soprano mezzo
tempo "Andante con moto" 4=72  # the words as printed; the number is ours,
                               # written as <sound tempo> only

bar 0 pickup                   # bars count up by one; 0 only for a pickup
V: f4/8
V lyrics: Voi
P.1: r/8
P.2: r/8

bar 1 system                   # system / page: the source starts one here
key 1 major                    # key, time, clef, tempo change in a bar
barline final                  # final double repeat-start repeat-end
V: bf4/8.( c5/16) d5/8 ef5
V lyrics: che _ sa- pe-
P.1: \p bf3/16 d4 f4 d4 bf3 d4 f4 d4
P.1/2: ...                     # staff 1, voice 2: stems apart
P.2: bf2/4-. r
```

**A line of music** is `PART[.STAFF][/VOICE]: tokens`. Every voice line
must fill the bar (a pickup's or a `short` bar's voices must agree with
each other); a staff with no line rests the bar.

| Token | Means |
| --- | --- |
| `bf4/8` | a pitch: letter, accidentals (`s` sharp, `f` flat, doubled for double, `n` natural), octave (`c4` is middle C), then `/` and the duration (1 2 4 8 16 32 64, dots after). **Pitches are absolute**: in B flat a B flat is written `bf4` every time; `b4` is a B natural, and the compiler prints the accidental. The duration carries on to the next note until another is written; a line's first note must give one |
| `<bf3 d4 f4>/4` | a chord |
| `r/4` `R` `s/8` | a rest; the whole bar's rest; time with nothing written (a voice that enters later) |
| `~` | tie (after the duration: the whole note or chord; after a pitch inside a chord: that pitch) |
| `(` `)` | slur start, end (after the duration) |
| `-.` `->` `-_` `-^` `-'` | staccato, accent, tenuto, marcato, staccatissimo |
| `-fermata` `-tr` `-turn` `-mordent` `-prall` `-arp` `-breath` | the marks so named |
| `-turnsharp` `-turnflat` `-turnnatural`; `-sharpturn` `-flatturn` `-naturalturn` | a turn with an accidental printed under it (its lower note) or over it (its upper) |
| `bf4!` `bf4?` | an accidental shown even where not needed, plain or in parentheses (a cautionary) |
| `g:d5/16` `gs:d5/8` | a grace note, an acciaccatura (slashed) |
| `3:2{ c5/8 d5 ef5 }` | a tuplet: 3 in the time of 2 |
| `[` `]` | after a note's duration: beam these notes as one group (otherwise beams go by the beat) |
| `\p` `\sf` `\fp` ... | a dynamic before the next note |
| `\<` `\>` `\!` | a hairpin opens, closes |
| `^"dolce"` `_"cresc."` | words above, below |
| `\clef:bass` | a clef change in the bar |

**A line of words** is `PART[.STAFF][/VOICE] lyrics[N]: tokens`, one token
per sung note of that voice in the bar (a note reached by a tie, a grace
note and a rest take none):

| Token | Means |
| --- | --- |
| `sa-` | a syllable the word goes on from |
| `pe` | a syllable that ends its word (or a word alone) |
| `sa_è` | two syllables on one note (an elision, ‿) |
| `_` | the syllable before is held over this note (a melisma: the line after the word, or the hyphens inside one) |
| `*` | nothing on this note |

## What the compiler decides

- **Accidentals** come from the key and the bar so far, per staff across
  its voices; a note tied over shows none; a new bar starts from the key.
- **Beams** go by the beat: within a quarter in x/4 and x/2 time, a
  dotted quarter in 6/8, 9/8 and 12/8; rests break them, as does a note
  crossing the group. `[` `]` overrides. Grace notes beam among
  themselves. A chord's beams are on its first note only (Verovio drops
  the rest of a bar otherwise, verovio#4560).
- **Stems** are left to the engraver, except where a staff has two voices
  in a bar: the first up, the second down.
- **Syllables** take begin, middle, end or single from the hyphens; `_`
  after a word-final syllable draws its extender.
- **Voices** are MuseScore's numbering, 1 to 4 on the first staff and 5 to
  8 on the second, which `fm_model::choir` and the repairs expect.
- The page head (title, subtitle, composer, lyricist) is written as
  credits; the source, the rights and the transcriber go into
  `<identification>`.

What it does not do yet (add it to `transcribe.rs` with a test when a
score needs it): first and second endings, D.C./D.S./coda marks, cross-staff
notes, tremolos, pedal marks, ottavas, figured bass, chord symbols, and
nested tuplets.
