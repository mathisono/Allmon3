# Allmon3 Logs & Connection Logging

This local backport adds an authenticated collapsible log panel and navigation button,
matching Audio Player & Scheduler. It preserves favorites3 and audio12.

- `connectlog`: latest records filtered by exact local node, independent recording switches.
- `messages.log`: shared Asterisk diagnostics, available only to users allowed on every
  locally configured node. Not a complete per-node connect history. Not switchable per node.
- Refresh, optional 5-second refresh while visible/open, text search and download of
  the shown lines. At most 1,000 lines from the last 256 KiB of the current file.
  Rotated history is not browsed. Text is escaped; no HTML/ANSI execution.
- Anonymous access is forbidden. Node restrictions apply to reads and mutations.
  Mutations require same-origin JSON. Remote Asterisk nodes and audio local-node overrides
  do not establish local logging eligibility. No API arbitrary-path reads or shell commands.
- Recording switches affect future CONNECT/DISCONNECT hook writes only. Existing history
  remains. Missed events while disabled are not reconstructed. Asterisk shutdown disconnects
  and failed attempts are not fully covered by these hooks. No audio recording or RF-user identity.

## Installation / integration

Package ships `asl_allmon.logs`, web assets, `/usr/lib/allmon3/log-reader`, and
`/usr/lib/allmon3/connection-log`. Sudoers permits Allmon3 to run only the fixed bounded
reader as **asterisk**, not root; its arguments are validated and paths are allowlisted.
Allmon3 is not added to the asterisk group and receives no arbitrary file-read or shell access.

`/etc/allmon3/logging-nodes.json` has `{"nodes":[]}` by default. Operators add only local
nodes whose `connpgm` and `discpgm` run the shipped hook with CONNECT or DISCONNECT,
respectively. This task integrates existing `/usr/local/sbin/allstar-connection-log`
through a root-owned wrapper, leaving rpt.conf unchanged.

`/var/lib/allmon3-log-settings/nodes.json` is atomically updated, owned by allmon3 and
read-only to the hook account. Default absent node setting is enabled. Corrupt/missing
settings fail open in the hook to preserve history; the UI reports corrupt settings.
`/var/lib/allmon3-log-settings` is mode0755 and contains only recording flags (no secrets).
The existing `/etc/logrotate.d/allstar-connectlog` policy remains unchanged.

No Asterisk restart/reload is required for a GUI switch. An Allmon3 restart loads the UI/API.
Test hooks using isolated output files, not RF links; do not create fabricated CONNECT
records in production. Rollback: reinstall backed-up prior package, restore original
hook and Allmon3 config, restart only Allmon3.

This is a local backport, not a change to the open upstream Favorites PR.
