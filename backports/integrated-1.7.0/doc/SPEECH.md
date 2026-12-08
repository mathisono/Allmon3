# Shared speech voice

Edit `/etc/allmon3/speech.ini` as root. To select Ryan:

```ini
[speech]
voice = en_US-ryan-medium
```

Retain the installed `model_dir` and `piper_bin` lines. To select the other
installed voice, change only `voice` to `en_US-lessac-medium`. Both the `.onnx`
and matching `.onnx.json` must be installed and readable by `allmon3` and
`asterisk`. This does not install or download voices.

Before use, validate without transmitting:

```
sudo -u allmon3 python3 -m asl_allmon.speech
sudo -u asterisk python3 -m asl_allmon.speech
```

After successful validation, at idle with no active/paused/pending audio jobs or
imminent schedules, restart **Allmon3 only** (`sudo systemctl restart allmon3`).
Never restart Asterisk for this voice change. Weather reads the selected profile
for each render; the audio service freezes it on first synthesis until restart.
Do the edit/validation/restart at idle to avoid temporarily different profiles.
Apply the same procedure after replacing model files at their existing paths.
An active/paused audio job retains its already-prepared voice; do not restart it
mid-job. This release does not implement hot reload.

The setting covers weather, queued and scheduled opening/closing announcements,
and missing-bulletin speech. It does not alter native time/status/GPS/link prompts,
CW IDs, uploaded media or downloaded news. Weather ZIP/node settings stay in
`/etc/allmon3/weather.ini`.

Precedence: an existing valid shared speech.ini is authoritative for both users;
legacy weather `piper_model`/`piper_bin` and `ALLMON3_PIPER_MODEL`/`ALLMON3_PIPER_BIN`
do not override it. If the shared file is absent, environment values precede
legacy weather values, then built-in defaults. A malformed/unreadable shared
file fails closed instead of silently falling back. Legacy node-specific weather
voice fields are superseded when the shared configuration exists; ZIP overrides
remain supported. Do not delete the shared file as a normal switching procedure.

The model and matching JSON are SHA256-fingerprinted along with the synthesis
settings for stack and fallback cache keys. Different voices, model contents or
settings do not reuse the old voice's cached audio. Old cache files need not be
deleted. In-place model changes require an idle restart; rendering with a frozen
profile whose model has changed fails before radio dispatch.

Preserved settings: length scale 1.25, Piper volume 0.8, 180ms sentence silence,
conversion gain 4/3, limiter 0.95, 8kHz mono mu-law, 15-second playback gaps.
Weather's QST pronunciation and temperature/negative-number normalization remain.

The root-owned mode-0644 conffile is under `/etc/allmon3` for backups and is not
service-writable. Pair this weather build with the updated Allmon3 build containing
`asl_allmon.speech`; install/roll back the packages together. These are local
backports, not upstream-merged changes. Native Asterisk speech integration is deferred.
