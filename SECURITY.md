# Security

## Reporting a problem

Please report a vulnerability privately: on this repository's Security tab,
choose "Report a vulnerability". Do not open a public issue for it. You
should hear back within a week.

## What the plugin does on your machine

- **It runs local scripts.** The skill runs the Python scripts in
  `plugins/scan-to-score/skills/scan-to-score/scripts/` and the `fmn`
  compiler in `bin/`, a build from a
  [copyist](https://github.com/fermata-music/copyist) release whose checksums
  are in `bin/SHA256SUMS` (CI checks them against the release).
- **It installs two tools on first use**, each from its own publisher: uv,
  and homr with the model weights homr downloads.
- **The review page is served on 127.0.0.1 only**, on a port of this
  machine, and its server accepts requests only from local origins. It is
  not reachable from the network and stops when the review ends.
- **Your pages go to the model you are using** (through Claude, or the
  Anthropic API when you run the scripts with `ANTHROPIC_API_KEY`), and
  nowhere else. The score is sent to Fermata only if you choose "Open in
  Fermata" on the review page.

A report is in scope if it shows any of these to be untrue: a way for
another site or another machine to reach the review server, for a scanned
page or a score to run code, or for data to leave the machine otherwise.
