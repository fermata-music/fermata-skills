## The format

One statement a line; `#` starts a comment at a line's start or after a space
(so `F#7` and `#6` stay whole). Metadata first, then the
parts, then the defaults, then the bars.

```
title: Voi che sapete          # also: subtitle work number composer lyricist
composer: W. A. Mozart         #       arranger source rights transcriber
                               #       transcribed (a date) notes
part V "Cherubino" voice lang=it      # a sung part: program 54, voice.vocals
part P "Piano" piano                  # two staves, program 1
# other options: staves=N program=N (MusicXML's 1-based) sound=voice.soprano
#   drums (unpitched percussion: channel 10, a percussion clef)
#   in=bf3 (a transposing part: the note that sounds where c4 is written)

key -2 major                   # fifths, flats negative; major or minor
time 2/4                       # or `time common`, `time cut` (the signs C and cut
                               # C), `time 3+2/8`, `time none` (none printed)
key P.2 0 major                # a part's own (`key Cl -1 major`) or a staff's
time P 6/8                     # a part's own, or a staff's (`time P.2 6/8`)
clef V treble                  # the clefs are listed below
drum D f4 36 "Bass Drum"       # a percussion staff's place, its MIDI note, its name
staff G.1 lines=6              # a staff not of five lines (`lines=1`); a tablature
                               # staff's strings from the lowest line up:
                               # `staff G.1 tuning=e2,a2,d3,g3,b3,e4`
tempo "Andante con moto" 4=72  # the words as printed; the number is ours,
                               # written as <sound tempo> only. A number the
                               # score prints takes `!`: `4=72!`, `4.=60!`
                               # (the metronome mark; `tempo "" 2=50!` alone)

bar 0 pickup                   # bars count up by one; 0 only for a pickup
                               # short: a bar shorter than its time; free: a
                               # bar of no fixed length (a cadenza)
V: f4/8
V lyrics: Voi
P.1: r/8
P.2: r/8

bar 1 system                   # system / page: the source starts one here
key 1 major                    # key, time, clef, tempo change in a bar
barline final                  # final double repeat-start repeat-end
jump segno                     # segno coda (at the bar's start); to-coda fine ds
                               # ds-al-coda ds-al-fine dc dc-al-coda dc-al-fine (at its end)
ending 1                       # the bar is in this ending (volta): `ending 1,2`
V: bf4/8.( c5/16) d5/8 ef5
V lyrics: che _ sa- pe-
P.1: \p bf3/16 d4 f4 d4 bf3 d4 f4 d4
P.1/2: ...                     # staff 1, voice 2: stems apart
P.2: bf2/4-. r
```

**Jumps and endings** are what a player follows, written as MusicXML's
signs and words with their `<sound>` hints. `jump segno` and `jump coda`
put the sign at the bar's start; `to-coda`, `fine`, the D.S. and the D.C.
stand at its end. Each bar of an ending (a volta bracket) says its
numbers (`ending 1`, `ending 1,2`); the bracket runs over the bars that
say the same, closed with a hook where the bar repeats. A repeat closing
an ending of several passes (`ending 1,2`) is taken that many times, so
the third pass goes on to `ending 3`. As played: after a D.S. or D.C. the
repeats are not taken again (the last ending of each is), up to the coda,
whose own repeats are.

**A key or a time of a part's own.** `key -2 major` and `time 2/4` are the
whole score's. A transposing part, a staff printed with no signature beside
staves with three flats, a piano in 6/8 under a voice in 2/4: `key P -3
major`, `key P.2 0 major`, `time P 6/8`, `time P.2 6/8` give a part (`P`) or
one staff (`P.2`) its own, in the header or in a bar, and it holds until that
part's or staff's next. The score's own line in a later bar is every
staff's again (what a part had of its own ends there), so a part that
keeps its own says it again in that bar; within one bar (and in the
header) the score's line is taken first, whatever the order written. Each
staff's accidentals go by its own key. Each voice must fill its own time's
bar: under `time 2/4` and `time P 6/8` the voice's bars hold two quarters
and the piano's three, and MusicXML gets each part's `<time>` in its own
`<attributes>` (a staff's as `<time number="2">`, a key likewise). In a
pickup, a `short` or a `free` bar the voices under one time must agree with
each other; a staff with no line rests as long as they do, or where its
time has no voice, as long as the others in proportion (an eighth of 2/4 is
a dotted eighth of 6/8). The names of a part's own key or time start with a
letter (`P`, `Cl`), which is how the line is told from the score's.

**No time, and a time printed as a sum.** `time 3+2/8` is written as
printed (`<beats>3+2</beats>`) and its bars hold five eighths. Under `time
none` (no time printed and none kept: chant, an unmeasured prelude) every
bar is as a `free` bar: its voices agree with each other and it holds what
they hold; MusicXML gets `<senza-misura/>`. A part or a staff may be so on
its own (`time P none`): it lasts as long as the others.

**A transposing part** is written as printed, in its own key (`key Cl 2
major` beside `key 0 major`), and says what it sounds: `part Cl "Clarinet
in B♭" in=bf3` (a written c4 sounds bf3; a horn in F `in=f3`, a guitar
`in=c3`, a piccolo `in=c5`). MusicXML gets `<transpose>`, and `readback`
gives the notes where they sound.

**Percussion.** Under a percussion clef (a `drums` part's own, or `clef D.1
percussion`, or `\clef:percussion` from there on) a note has no pitch: it
is written by its place on the staff, the one a treble clef would give the
pitch written (`e4` on the bottom line, `c5` in the third space), as
MusicXML's `<unpitched>`, and shows no accidental. `-head:x` and the other
heads say what is printed. Which drum a place is, the header says a place
at a time, with its MIDI note and its name: `drum D f4 36 "Bass Drum"`,
`drum D c5 38 "Snare"`; each is an instrument of the part in MusicXML and
the notes on its place name it (a place with no `drum` line is left to the
reading program's own drum map). Two drums on one place told apart by
their heads say the head: `drum D g5:x 42 "Hi-hat"` is the notes written
`-head:x` there, beside `drum D g5 49 "Cymbal"` for any other.

**Clefs**, as a staff's (`clef P.2 bass`, in the header or a bar) and as a
change in a bar (`\clef:bass`):

| Name | Clef |
| --- | --- |
| `treble` `bass` `alto` `tenor` | the G clef, the F clef, the C clef on the middle line and on the fourth |
| `treble8` `treble15` `treble8va` `treble15ma` | a G clef with an 8 or a 15 under it (an octave, two octaves down), over it (up) |
| `bass8` `bass15` `bass8va` `bass15ma` | an F clef with an 8 or a 15 under it, over it |
| `french` | a G clef on the bottom line (the French violin clef) |
| `soprano` `mezzo` `baritoneC` | a C clef on the first line, the second, the fifth |
| `baritone` `subbass` | an F clef on the middle line, on the top line |
| `percussion` `tab` | the percussion clef (its notes are places, not pitches: below); a tablature staff's (its notes are written as pitches, with `-string` and `-fret`) |

**A line of music** is `PART[.STAFF][/VOICE]: tokens`. Every voice line
must fill the bar (a pickup's, a `short` or a `free` bar's voices must agree
with each other); a staff with no line rests the bar. `bar 12 free` is a
bar of no fixed length (a cadenza, a bar printed longer than its time): it
holds what its voices hold, and MusicXML's measure simply holds that.

| Token | Means |
| --- | --- |
| `bf4/8` | a pitch: letter, accidentals (`s` sharp, `f` flat, doubled for double, `n` natural), octave (`c4` is middle C), then `/` and the duration (1 2 4 8 16 32 64 128 256; `0` a double whole note, `00` a long, `000` a maxima; dots after, as many as printed: `c5/1...`). **Pitches are absolute**: in B flat a B flat is written `bf4` every time; `b4` is a B natural, and the compiler prints the accidental. The duration carries on to the next note until another is written; a line's first note must give one |
| `<bf3 d4 f4>/4` | a chord |
| `r/4` `R` `s/8` | a rest; the whole bar's rest; time with nothing written (a voice that enters later, a rest the print hides). A voice may hold rests alone, beside another's notes: `P.2/2: s/4 r/16 r/16 r/8` |
| `~` | tie (after the duration: the whole note or chord; after a pitch inside a chord: that pitch). It lands on the voice's next note; where that is not of its pitch (or is a rest, or the voice stops or goes blank with `s`), on the note of that pitch that starts where the tied note ends in another voice of the part, on its staff or the part's other |
| `~~` | a tie held over the notes that follow (an arpeggio whose notes are each held into the chord after it: `a2/8 e3 g3 cs4~~ g3~~ e3~`, then `<e3 g3 cs4>/2.`). It lands on the part's next note of its pitch that starts where the tied note ends or later, in this bar or the next, whatever its voice has between: the earliest such note, and of several at once its own voice's, then its own staff's. Written where `~` is: after the duration, or after a pitch inside a chord (`<c3 c4~~>/8`). The note it lands on shows no accidental, as with `~`, but is a new note of its voice's line: sung, it takes a lyric token (`_` or `*` where no syllable is printed under it). One with no note to land on by the end of the next bar is refused |
| `-lv` | a tie's curve after the note that lands on no note (laissez vibrer: left to ring), a chord's on each of its notes; MusicXML's `<tied type="let-ring"/>` |
| `(` `)` | slur start, end (after the duration). `)` ends its own voice's innermost open slur; with none open in its voice, the one opened last in another voice of its part (its own staff's before the other's), so a slur may start in one voice and end in another (`P.1/2: e4/4( f4`, `P.1: c5/4 d5)`) |
| `-.` `->` `-_` `-^` `-'` | staccato, accent, tenuto, marcato, staccatissimo |
| `-fermata` `-tr` `-turn` `-mordent` `-prall` `-arp` `-breath` | the marks so named |
| `-fermatabelow` `-shortfermata` `-longfermata` | a fermata under the note; the angled one; the square one |
| `-caesura` `-spiccato` `-portato` `-stress` `-unstress` `-softaccent` `-scoop` `-plop` `-doit` `-falloff` | more articulations (`-portato`: dots under a slur, MusicXML's detached-legato) |
| `-invturn` `-delayedturn` `-shake` `-schleifer` `-haydn` | more ornaments |
| `-upbow` `-downbow` `-open` `-stopped` `-snap` `-thumb` | a string part's marks: the bowings, an open string (o), stopped (+), a snap pizzicato, thumb position |
| `-harm` | a natural harmonic (the small circle over the note) |
| `<d4 g4>/4-aharm` | an artificial harmonic, written as its chord: the stopped note, then the note touched (drawn as a diamond), then the sounding note if it is printed too |
| `-string2` `-fret3` | the string and the fret; a chord's one a note, low to high: `-string432`, `-fret0,2,2` |
| `-doubletongue` `-tripletongue` `-heel` `-toe` | a wind player's and an organist's marks |
| `-turnsharp` `-turnflat` `-turnnatural`; `-sharpturn` `-flatturn` `-naturalturn` | a turn with an accidental printed under it (its lower note) or over it (its upper) |
| `bf4!` `bf4?` | an accidental shown even where not needed, plain or in parentheses (a cautionary) |
| `g:d5/16` `gs:d5/8` | a grace note, an acciaccatura (slashed), before the note it leads to |
| `ga:c5/16` `gsa:c5/16` | a grace note after its note (a trill's closing notes): it follows the note it belongs to, and takes a share of its time |
| `3:2{ c5/8 d5 ef5 }` | a tuplet: 3 in the time of 2; tuplets nest (`3:2{ c5/4 3:2{ d5/8 e5 f5 } g5/4 }`) |
| `-f1` `-f135` | fingering: one digit a note, a chord's low to high |
| `-trem3` | a tremolo of three strokes on the note; `-trem2=` joins it to the next note (a two-note tremolo: each is written at the whole length, and takes half) |
| `-gliss` | a glissando to the voice's next note |
| `-cue` | a note or rest printed small, its time still its own (a second verse's other rhythm, an optional note, an ossia); MusicXML's `<type size="cue">`, as MuseScore writes a small sung note. Per note or chord |
| `-head:x` | the notehead's shape: `x` `diamond` `triangle` `slash` `square` `cross` `circlex` |
| `c3/4@1` | a note of this staff's voice drawn on staff 1 (cross-staff; after the duration) |
| `[` `]` | after a note's duration: beam these notes as one group (otherwise beams go by the beat) |
| `\p` `\sf` `\fp` ... | a dynamic before the next note: any run of the letters `p m f s z r n` as printed (`\pppppp`, `\n`, `\sfzp`, `\sfffz`); one MusicXML has no element for is written as `<other-dynamics>` |
| `\<` `\>` `\!` | a hairpin opens, closes: the staff's, whichever of its voices' lines each mark is written on (opened in `P.1/2` and closed later in `P.1` is one hairpin); a staff's marks pair in time order |
| `\<2` `\>2` `\!2` | a second hairpin at once on the staff (and `3`, `4`), closed by its own number |
| `^"dolce"` `_"cresc."` | words above, below |
| `_"cresc."--` `\--` | words with a line of dashes running on from them (`cresc. - - -`), and where the line ends: `\--` ends its own voice's line or, where that has none open, the one another voice of its staff opened (in time order, as hairpins) |
| `\clef:bass` | a clef change in the bar |
| `\key:2` `\key:-3:minor` | a key change in the bar, before the note it holds from, on the staff it is written on (each staff of a piano says its own); the mode only if said |
| `\chord:Cm7` `\chord:F#7b9/C#` `\chord:N.C.` | a chord symbol over the next note |
| `\mark:A` `\mark:"Verse"` | a rehearsal mark |
| `\tempo:"Più mosso"` `\tempo:"Più mosso":4=96` `\tempo:4=96!` | a tempo mark inside the bar, before the note it holds from: its words, its number (with `!` where printed), or both |
| `\ped` `\ped^` `\ped*` | the pedal down, changed, up (each mark is written where it stands; none is paired with another, so any voice's line of the staff will do) |
| `\8va` `\15ma` `\8vb` `\15mb` `\loco` | an ottava line opens (the pitches are written as they sound), closes: the staff's, over every voice of it, whichever voice's line says it |
| `\8va:voice` `\15ma:voice` `\8vb:voice` `\15mb:voice` | an ottava line over the notes of its own voice alone (the staff's other voice is as printed); that voice's next `\loco` closes it |
| `\fig:6/4` `\fig:#6/_` | figured bass: the figures top to bottom, `/` between, `_` an extender |

**A line of words** is `PART[.STAFF][/VOICE] lyrics[N]: tokens`, one token
per sung note of that voice in the bar (a note reached by a tie, a grace
note and a rest take none). The words are in the part's language
(`lang=it`); a verse in another (a singing translation under the original)
says so once, `V lyrics2 lang=en: ...`, and it holds for that verse of the
part from there on:

| Token | Means |
| --- | --- |
| `sa-` | a syllable the word goes on from |
| `pe` | a syllable that ends its word (or a word alone) |
| `sa_è` | two syllables on one note (an elision, ‿) |
| `_` | the syllable before is held over this note (a melisma: the line after the word, or the hyphens inside one) |
| `*` | nothing on this note |
| `to\ the` `a\_b` `\*` `\#1` `x\-` `\\` | a backslash takes the character after it as it stands: a space inside a syllable (two words under one note), and the marks read otherwise: an underscore, an asterisk, a sharp after a space (else a comment's start), a hyphen at a syllable's end that is its own, a backslash |

## What the compiler decides

- **Accidentals** come from the key and the bar so far, per staff across
  its voices (the staff's own key where it has one); a note tied over shows
  none; a new bar starts from the key. A key change inside a bar (`\key:2`)
  says every line anew: what the bar had altered before it is forgotten.
- **Beams** go by the beat: within a quarter in x/4 and x/2 time, a
  dotted quarter in 6/8, 9/8 and 12/8 (each voice by its own part's or
  staff's time); rests break them, as does a note crossing the group. `[` `]` overrides. Grace notes beam among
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

- **An ottava over one voice** (`\8va:voice`) moves that voice's notes
  alone, and its `<octave-shift>` names the voice. MusicXML has no stronger
  way to say whose the line is: a program that takes every ottava for the
  whole staff's will draw the other voice an octave off, though each note's
  pitch is right.
- **A part's own time** makes its bars its own length in MusicXML (a 6/8
  piano's three quarters under a 2/4 voice's two). `readback` counts such a
  part's notes in the first part's quarters, so they sound together.

- **Numbers.** MusicXML tells a part's slurs, hairpins, lines of dashes,
  ottava lines and glissandos apart by number, and a reading program pairs
  each kind's starts and stops by it, some in the order of the file and
  some by time. The two orders differ wherever a part has two voices (a
  voice's whole bar is written before the next voice's), so two of a kind
  share a number only where both orders agree that one is over before the
  other starts: the left hand's slur that ends on the beat where the right
  hand's starts keeps its number to itself.
- **Time with nothing written inside a tuplet** (`3:2{ s/8 g4/4 }`) is
  written as a rest that is not printed (`print-object="no"`), so the tuplet
  has all its members and its bracket both ends; outside a tuplet it is
  `<forward>`. A grace note is no end of a bracket.
- **A grace note's tie** (`gs:f4/8~ f4/2`) ends on its voice's next note
  of its pitch, up to the note it leads to, which stays a note of its own (it
  takes its syllable). One that finds no such note is left out, with a
  warning.
- **Accidentals** go by the staff a note is drawn on (`c4/8@2` counts with
  the other staff's notes) and by the line it is printed on (under an ottava
  line, not where it sounds).
- **A verse's language** is said on each syllable's `<text xml:lang="it">`
  (the schema has none on `<lyric>`).

The MusicXML is checked three ways, none of them by `cargo test` unless asked
(copyist's `tools/validate/README.md`): a structural check, the MusicXML 4.0 schema, and
a round trip through MuseScore. What MuseScore's importer does not keep, though
it is written rightly: a tie that passes over other notes (`~~`: the tie's
start becomes a note left to ring), an accidental printed again in a bar
where it already holds, a grace note after its note, a key change or a
tempo's metronome mark inside a bar, a tuplet short of its members (a
triplet written as two brackets around a grace note: it pads each with rests
and the bar's later notes move), a part's own time (every part gets the
longest bar), `time none`, a verse's language, a turn's accidental, strings
and frets off a tablature staff, artificial harmonics, the segno and coda as
signs (they come back as words), `<sound>` hints; and it gives nothing at all
for a breath mark on a tuplet's last note at a bar's end.

Where a score needs something the format cannot write, add it to
copyist's `crates/fm-transcribe/src/lib.rs` with a test and its row here.
