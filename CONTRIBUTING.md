# Contributing

This repository is where scan-to-score is written: the skill (`SKILL.md`), its scripts, the
README, QUALITY.md and NOTICE are edited, reviewed and tagged here. Nothing here is generated from
another repository any more (until 2026-12 it was rebuilt from Fermata; Fermata's
`docs/skill-boundary.md` says why that stopped).

Two things are not written here, and each has its own owner:

- **The `.fmn` compiler and the format it reads** are copyist's
  (https://github.com/fermata-music/copyist): `bin/fmn-*` and `references/format.md` come from the
  copyist release named in `bin/COPYIST_VERSION`. To move to a new release:

  ```
  python scripts/pin_copyist.py pin vX.Y.Z
  ```

  It downloads the release's builds and spec, checks each against the release's `SHA256SUMS`, and
  writes them with `bin/SHA256SUMS`. A change to the language is a copyist pull request and
  release, never an edit here. CI checks that what is committed is the pinned release's.
- **The handoff protocol** the review page speaks to Fermata is Fermata's (`docs/handoff.md`
  there). Its contract is published with the app, https://app.fermatissimo.com/handoff/v2.json,
  and is not copied here: the tests read it from there, and at run time the page fits what it
  sends to the limits the app states in its `ready` message (`fitHandoff` in
  `scripts/review_server.py`). While a protocol change is not yet deployed, run the tests with
  `HANDOFF_CONTRACT` naming Fermata's `apps/fermata-web/handoff/v2.json`.

Nothing here depends on a Fermata checkout, and Fermata depends on nothing here. This repository
reaches Fermata only through what the app publishes: the contract and its `handoff.js`.

Run the tests with `python -m unittest discover tests`. `tests/handoff-e2e.mjs` (Playwright on
`NODE_PATH`, not run by CI) drives a real review between the review page and production's
`handoff.js` (`HANDOFF_JS` names another copy); run it after a change to the review commands or
the page, and before a release when Fermata's `handoff.js` has changed.

The rest of the repository:

- `research/`: the scripts that measure and tune the reading (the bench and its helpers), which
  load the plugin's own scripts. Not shipped with the plugin. `research/README.md` says what each
  does and where its data comes from.
- `evals/`: test prompts for `claude plugin eval`, outside `plugins/` so they do not ship either.
