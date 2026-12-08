# Preserved integrated Allmon3 modifications

This is a source archive of the combined deployment verified on 2026-12-07,
not an upstream release or a new plugin implementation. The deployed package was
`1.7.0-1.deb13+favorites3+audio18+logs2`.

## Preserved functionality

- Audio Player & Scheduler: uploads/library, browser previews, ordered stacks,
  bulletin retrieval, Piper speech, queued audio, timeout recovery, independent
  audio/command enable switches, and Once/Daily/Weekly schedules with seconds.
- Logs & Connection Logging: authenticated/scoped log viewing, filtering and
  downloads, per-node recording controls, connection hook and restricted reader.
- Shared deployed Favorites, speech, API and UI integration required by those
  features, plus the later matching disclosure-header styling in `conf/custom.css`.

`manifest.json` maps all 46 captured source/assets/unit/stylesheet files to their
installed paths and SHA-256 hashes. Forty-five match the saved deployment package
exactly; the custom stylesheet contains the later heading appearance/font changes.
The source snapshot itself is byte-for-byte, without rewriting its older behavior.
`packaging/` and `doc/` preserve reference material from that deployment package.
The tests were retained with paths adjusted for this archive layout; the weather
script under `tests/fixtures/` is only the companion used by the speech regression.

No live credentials, AMI configuration, user database, logs, recordings, audio
library, schedules, runtime databases or station radio configuration are included.
This is **not a complete installable filesystem image or .deb build tree**: those
private configuration/state files must be backed up separately. The archived
maintainer scripts are for reference, not instructions to run on an existing node.

## Distinct versions retained

The repository root retains the newer optional-package/add-in proposal. It must
not be overlaid with this older integrated deployment. The original feature
branches remain independent and unchanged:

- [Audio Player & Scheduler](https://github.com/mathisono/Allmon3/tree/feature/audio-player-scheduler),
  verified at `0d5625487e3d9205e8eb0cc347ef549d201e96fe`.
- [Logs & Connection Logging](https://github.com/mathisono/Allmon3/tree/feature/log-viewer-node-recording),
  verified at `7612745b9d6c7680b94fe215bce58b0b67d45895`.
- [Command scheduler](https://github.com/mathisono/Allmon3/tree/feature/command-scheduler),
  verified at `d650cef4b13e0f49ceed9ed7a0d30fc611a8a701` (also contained in the newer audio branch).

The original PRs remain closed. This preservation does not reopen review, imply
maintainer approval, install software or change the running radio system.

## Verification

From this directory, with Python dependencies in `tests/requirements.txt`:

```sh
python3 verify_manifest.py
PYTHONPATH=source python3 -m pytest -q tests
```

2026-12-07 result: **77 tests and 47 subtests passed** against the captured
integrated source. JavaScript syntax checks passed for all captured JavaScript
files. Tests use temporary data and mocked dispatch; no radio transmission or
live app login is claimed. Package building/installing was not repeated for this
source-preservation task. The live Asterisk and Allmon3 processes were unchanged.
