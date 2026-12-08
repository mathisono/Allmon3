# Direct Allmon3 integration and scale review

Reviewed 2026-12-07. This is a development proposal, not a live deployment or
upstream acceptance. It revisits [audio PR #340](https://github.com/AllStarLink/Allmon3/pull/340)
and [logs PR #341](https://github.com/AllStarLink/Allmon3/pull/341).

## Scope and architecture

The new direction is **direct Allmon3 integration**: one Debian package, explicit
HTTP routes, static browser assets and built-in per-node audio shortcuts.
The preview's generic plugin discovery, registration/manifest endpoint, dynamic
asset injection, optional manager package and optional-package lifecycle harness
have been removed from this development branch. Historical branches remain intact.
The `announcements` Python module is an internal controller, not a plugin interface.
Debian Breaks/Replaces metadata refers to the old preview package solely for
migration; it is not a shipped or supported second package.

Inputs: audio branch `0d5625487e3d9205e8eb0cc347ef549d201e96fe`, logs branch
`7612745b9d6c7680b94fe215bce58b0b67d45895`, and upstream develop
`e1b55c962ad01ca25f76a35e5740186035ef4877`. Neither closed PR was reopened or edited.
The earlier maintainer preference for modularity/ASL WebUI remains an upstream
acceptance question; changing direction does not imply maintainer approval.

## Review findings and changes

| Finding | Change | Verification scope |
| --- | --- | --- |
| Idle scheduler opened three databases per configured node plus three per due pass | Two transactions per idle pass; indexed batch claims; at most 500 due schedules per pass | Connection-count invariant at 1,000 nodes; late schedules marked missed without replay |
| Unbounded simultaneous per-node workers | Host-wide `max_active_jobs` default 8, range 1–64; persisted active claims included in atomic capacity accounting | Two concurrent claimers, 1,000 nodes and 10,000 queued jobs; unique node/job claims |
| Concurrent upload conversions can exhaust CPU | `conversion_workers` default 2, range 1–8 | Config validation and existing conversion tests; total upload requests are not rate-limited |
| Full library/schedules and inaccessible older history | SQL pages (100 default, 200 maximum); selected-node schedules/history; active jobs returned separately | Stable paging, permission scope, controls on old pages |
| Large node dashboards repeatedly rebuild controls | Log switches paged 50 nodes; stable node selectors; per-node audio shortcut scans coalesced once per animation frame | Real HTML/JS with 1,000-node simulated API |
| Identical viewers independently spawn log readers; semaphore alone permits an unbounded wait queue | Coalesced reads, 1-second cache capped at 32 entries, at most 16 distinct pending reads and 2 helper processes | Concurrent reads, cancelled client, queue bound, cache bound and shutdown |
| Filesystem sync and state reads can block the HTTP loop | Audio snapshots and log-setting writes moved to worker threads | Existing permission, persistence and API tests |
| Packaging could omit module entrypoints or conceal failed sub-builds | All Python module files installed, direct scripts/configs/helpers/timer in one package; sub-build errors propagate | Binary build and staged-payload checks |

Existing node permissions and origin validation remain enforced before log-cache
access or audio state reads. Shared `messages.log` requires access to every local
host node; a user's permitted connection log is filtered by exact local node.
Audio is limited to Asterisk nodes sharing the server's filesystem. This does
not add remote audio upload or distribution. The audio library remains shared
among users with local playback access, as in PR #340; it is not per-user storage.

## Synthetic idle benchmark

Measured on the same development machine using temporary SQLite stores, no media,
no Asterisk, no AMI sessions and no RF. One `_due_schedules` + claim pass, not an
end-to-end throughput benchmark. Timings are single observations, not a latency SLA.
Reproduce with `PYTHONPATH=src python3 tests/bench_idle.py` (dependencies installed).

| Configured nodes | Before DB connections | After DB connections | Before time | After time |
| ---: | ---: | ---: | ---: | ---: |
| 10 | 33 | 2 | 18.005 ms | 1.278 ms |
| 100 | 303 | 2 | 165.111 ms | 0.783 ms |
| 1,000 | 3,003 | 2 | 1,855.688 ms | 1.479 ms |

The connection-count regression is asserted in tests. Wall-clock values are
reported, not asserted. Scheduling remains best-effort, not real-time: the
one-second loop, queue capacity, host CPU and SQLite contention affect start time.
Scheduled jobs more than five minutes late are skipped rather than replayed.

## Stock audio versus this player

Here “stock player” means ASL3's `asl-play-arn` and native app_rpt playback, not a
stock Allmon3 web library. The inspected upstream Allmon3 tree does not contain
an equivalent player/scheduler panel.

Inspected ASL3 source: commit
[`87d6e145116573946a2adacc92cbad09e1362a3c`](https://github.com/AllStarLink/ASL3/tree/87d6e145116573946a2adacc92cbad09e1362a3c),
[`bin/asl-play-arn`](https://github.com/AllStarLink/ASL3/blob/87d6e145116573946a2adacc92cbad09e1362a3c/bin/asl-play-arn)
and its [manual](https://github.com/AllStarLink/ASL3/blob/87d6e145116573946a2adacc92cbad09e1362a3c/bin/asl-play-arn.1.md).

| Capability | Stock `asl-play-arn` / native playback | Integrated player |
| --- | --- | --- |
| ARN and ARRL Audio News | Downloads, converts and plays either source | Same sources, persistent library and edition/freshness checks |
| Scheduling | `--when HHMM` for a later time today; documented systemd timer for recurring use | Persistent Once/Daily/Weekly schedules with seconds, server timezone, missed-job handling and history |
| Arbitrary saved audio | Native app_rpt can play prepared files; bulletin helper is not a general web library | Upload, conversion, ordered stacks, retained originals and browser preview |
| Preview | No fetch-only or browser-preview mode in this CLI | Browser-only preview; does not invoke RF playback |
| Playback | `/usr/sbin/asterisk -rx 'rpt playback ...'` | Same app_rpt mechanism through AMI; not a new radio audio engine |
| Controls | Simple one-shot dispatch; no UI pause/resume/queue | Per-node queue, segment checkpoint resume, stop and separate audio/command master switches |
| Spoken text | Separate stock ASL3 TTS tooling | Packaged Piper synthesis reused for stack text, not a separate model runtime installation |
| Timeout handling | Manual describes app_rpt TOT functions for long bulletins | Owned temporary override and persisted recovery leases with independent timer |
| Operational cost | Small CLI + OS timer; simpler to maintain | Web/API/database/worker dependencies and more state to back up |

**Recommendation:** retain stock `asl-play-arn` for simple recurring bulletin-only
stations. The new player is justified for browser-operated libraries, multiple
stacks, queue controls, permissions and scheduling visibility. Both ultimately
use app_rpt; this proposal does not claim better RF audio quality.

The new implementation duplicates some bulletin retrieval/conversion logic.
Do **not** call the stock transmitting CLI for Refresh or Preview: it currently
has no fetch-only contract and would bypass queue/segment/timeout ownership.
A reusable generation-only helper in ASL3 could reduce duplication in a future
direct integration. That is a helper/API extraction, not a plugin framework;
it is not implemented or claimed resolved here.

Pause/resume is segment-based, not sample-accurate. Stop uses app_rpt COP 24 and
can also clear unrelated local telemetry. Neither implementation supplies
end-to-end proof that listeners heard audio; stock's short post-dispatch sleep
and this player's status tracking are not RF reception measurements.

## Remaining scale and deployment limits

- Existing core AMI/WebSocket connection topology and node-card rendering are
  unchanged. The 1,000-node tests isolate the new features, not a complete
  1,000-session Allmon3 installation or 1,000 simultaneous RF transmissions.
- SQLite write transactions still run in the scheduler/API path. The busy-queue
  query examines eligible pending rows, and lock contention can delay a tick.
  Polling snapshots are threaded, but this is not a distributed scheduler.
- Original media, completed jobs and schedules have no new automatic retention
  policy. Indexed pages bound responses, not disk growth; COUNT/OFFSET costs
  grow with very large histories. No existing user history is silently deleted.
- Log reads examine at most 256 KiB and return at most 1,000 lines. A busy shared
  connectlog may omit an infrequently active node's older entries. This is a
  recent-log viewer, not a searchable historical logging database.
- Coalescing/caching is process-local. Distinct reads beyond the 16-request cap
  receive a retryable error; cache data may be up to one second old.
- More workers are not always better. Leave conservative defaults on Pi-class
  hardware. Network downloads, synthesis and conversion still require load tests
  appropriate to that host. Upload size limits do not replace admission control,
  disk quotas or capacity planning for many simultaneous clients.
- No live deployment, ARM installation, RF listening test or package upgrade
  lifecycle on an ASL appliance is established by this review. Earlier optional-
  package lifecycle evidence does not validate the new single-package layout.

## Validation commands

```sh
PYTHONPATH=src python3 -m pytest -q tests
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium npm run test:audio-ui
CHROMIUM_PATH=/usr/bin/chromium python3 tests/check_browser.py
PYTHONPATH=src python3 tests/bench_idle.py
dpkg-buildpackage -b -us -uc
```

Browser APIs and helper transports in tests are simulated. Actual Piper synthesis
requires its runtime and model; missing-model skips must be reported separately.
Build staging verifies payload/entrypoints and timer installation, not live
package restart behavior. Do not substitute a transmitting station for these tests.

### Recorded local results

- Python: **131 passed, 70 subtests passed, 1 skipped** (packaged Piper runtime/model
  unavailable). Four warnings concern upstream legacy WebSocket APIs.
- Four Chromium suites passed: audio UI, playback controls, command scheduler,
  and 1,000-node paging/batching. Isolated log-panel browser checks also passed.
- Single `allmon3_1.11-1+direct1_all.deb` binary built with real debhelper/pandoc;
  `dh_missing` passed. Local tools were extracted in a task directory, so the
  local invocation used `dpkg-buildpackage -d -b -us -uc` to bypass dpkg's
  installed-dependency registry check, not the build steps.
- `tests/check_package.py PACKAGE.deb` verifies installed source/asset hashes,
  configuration/docs, helper/sudoers modes, module entrypoint, timer enablement,
  maintainer-script shell syntax and absence of plugin payload, without installing.

No appliance installation/upgrade, service restart or RF activity was performed.
