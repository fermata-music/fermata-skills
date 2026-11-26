# Working the answers into the score

Most answers need nothing from you: where an option carries its bar
already rewritten, the page's server swaps the bar in `score.fmn` and
compiles the moment the person chooses it. What reaches you, through
`score.py review`, is what could not be done that way:

- an **ANSWER** whose option has no rewrite (a note moved to another
  moment of the bar, a grace note, "something else" with a note), or
  whose bar had already been changed by something else;
- a **FLAG**: a bar the person marked as wrong, with their note.

For each:

1. Look at the bar in the scan: its crops are `work/sNN-bBB-BB.png` (the
   system's number and the bar's), and an ANSWER names its picture.
2. Edit that bar in `score.fmn`. The item's "which means" names the
   pitch and where in the bar: "quarter 2 and 1/2" is the note that
   starts one and a half quarter notes after the second quarter begins,
   counted from 1 at the bar's start, in the part and staff the question
   names. Pitches in `.fmn` are absolute: in three flats a B flat is
   `bf4` every time and `b4` is a B natural.
3. Do not change anything the person did not ask about, with one
   exception: when an answer shows a pattern (a figure that repeats in
   the next bars was read the same wrong way), look at those bars' crops
   and put the same question to the person in the chat before changing
   them.
4. `score.py finish DIR`, then `score.py review DIR` again.

`answers.json` (`{"answers": {"<id>": {"answer": "other", "note": ""}}}`)
is the record of what the person chose, matched to
`questions/questions.json` by `id`; you do not need to read it unless
the person answered on a page with no server (`score.py finish DIR
--answers FILE` takes such a file; then work through every answer that
is not "reading" by its option's `means`).

## The kinds

- **key**: asked once. If the header's key was wrong, every note the key
  touches was read against the wrong signature: correct the header and
  read again rather than patching notes.
- **bars**: a system whose barlines were not plain. If the count the
  person gives is not the one used, the bars from there on are numbered
  wrongly: the option's `means` gives the command (`score.py read DIR
  --clefs ... --bars S=N`). Tell the person first that it reads the
  piece again, and work the other answers in afterwards, since a new
  reading replaces `score.fmn`.
- **accidental**: is there a sign in front of a notehead. The option says
  which pitch to write for which.
- **note**: a notehead one reader has and the other does not, on a marked
  line or space. Add, remove or replace as the option says, and keep the
  voice's line filling the bar (a chord gains or loses a pitch; a single
  note removed becomes a rest of its length).
- **grace**: small notes, and on which side of a barline one stands. Move
  it to the end of the bar before or the start of the bar after as printed.
