# Upstream findings

Bugs, rough edges and surprising behaviour found while building this project,
recorded so they can be reported (or fixed) upstream.

**Before filing anything:** search the project's existing issues, reproduce on
the latest stable version, and reduce the repro to the minimum. Several entries
below are documented behaviour: those are usability reports, not bug reports.

Status values: `to-investigate` (not sure it is a bug) · `confirmed`
(reproduced, cause understood) · `checked-not-reported` (searched upstream
issues, found nothing) · `reported` (link) · `wont-report` (expected
behaviour).

---

## F-001 · LXD: `lxc launch` blocks forever on a non-TTY stdin that never closes

| | |
|---|---|
| **Owner** | LXD (Canonical) |
| **Upstream** | <https://github.com/canonical/lxd> (issues) |
| **Component** | `lxc` client, `launch` / `init` commands |
| **Found with** | LXD 5.21.10 LTS (snap, rev 41505), Ubuntu 24.04 on WSL2 |
| **Date** | 2026-11-29 |
| **Status** | `confirmed` (behaviour) · upstream issues not searched yet |
| **Kind** | Usability report, not a crash: reading config from stdin is documented |

**What happens.** When stdin is not a terminal, `lxc launch` reads instance
configuration (YAML) from stdin and waits for EOF before contacting the
daemon. If stdin is an open pipe or socket that never closes (CI runners, test
harnesses, `sleep 120 | lxc launch ...`), the command hangs silently: no output,
no operation shows up in `lxc operation list`, no hint about stdin.

**Repro.**
```bash
sleep 120 | lxc launch ubuntu:24.04 demo   # hangs ~120 s, then proceeds
lxc launch ubuntu:24.04 demo < /dev/null   # returns in seconds
```
Evidence it is stdin: `/proc/<pid>/wchan` is `unix_stream_read_generic` on fd 0,
and the process has no socket open to the LXD daemon.

**Documented?** Yes, `lxc launch --help` shows
`lxc launch ubuntu:24.04 u1 < config.yaml`.

**Possible improvement to propose.** Only read stdin when explicitly asked
(e.g. a `--config-file -` style flag), or print a notice such as
"Reading instance config from stdin..." when stdin is not a TTY, so the hang
is diagnosable.

**Workaround in this repo.** `tests/lxd.py` passes `stdin=subprocess.DEVNULL`
to every `lxc` call that has no input (commit `14ce9c5`).

**Next steps.** Search existing LXD issues for "stdin" / "hang" / "launch
blocks"; check whether Incus (the community fork) behaves the same.

---

## F-002 · cloud-init: `cloud-init status` shows `last_update` in 1970 under LXD

| | |
|---|---|
| **Owner** | cloud-init (Canonical) |
| **Upstream** | <https://github.com/canonical/cloud-init> (issues) |
| **Component** | `cloud-init status --long` output |
| **Found with** | cloud-init 26.1-0ubuntu1~24.04.1, ubuntu:24.04 image 20261017, LXD 5.21.10 |
| **Date** | 2026-11-29 |
| **Status** | `to-investigate`: may be intended (seconds since boot), not a bug |

**What happens.** After a normal boot, `cloud-init status --long` prints
`last_update: Thu, 01 Jan 1970 00:00:05 +0000` (container) and
`... 00:00:20 +0000` (VM). The values look like seconds since boot rendered
as an epoch date.

**Why it is not yet a bug.** Seen in both container and VM, so it is not a
container clock quirk. We have not read the code or docs to learn what
`last_update` is meant to hold. If it is meant to be a wall-clock time, a
real bug; if it is uptime, the rendering as a 1970 date is at most misleading.

**New evidence (2026-11-29, `cloud-init status --format json`).** The JSON
report has per-stage `start` / `finished` values in seconds since boot, and
`last_update` equals the `finished` time of `modules-final`, truncated and
rendered as an epoch date: `finished: 8.69` → `00:00:08`, `finished: 5.07` →
`00:00:05`. So it looks like an uptime-relative value formatted as a
wall-clock date, which is misleading. Still not confirmed as unintended.

**Next steps.** Read where cloud-init computes `last_update` (status code,
likely the stage `finished` timestamps); check on a non-LXD datasource (e.g. a
Multipass VM) to see if it is LXD-specific; search existing issues for
"last_update 1970". Revisit during phase 2 (boot timing), where timestamps
matter.

---

## Not bugs (expected behaviour, do not report)

- **`pkill -f <pattern>` killed its own shell** (exit 144). `-f` matches the
  full command line of every process, including the `bash -c "... pkill -f
  <pattern> ..."` running it. Use `pgrep -x <name>` or a pattern that cannot
  match itself.
- **`pytest | tail` hides pytest's exit code.** A pipeline's status is the last
  command's. With no tests collected pytest exits 5, but the pipeline showed 0.
  In CI use `set -o pipefail`.
- **WSL2 gives Linux only ~50% of host RAM by default** (6.7 GB of ~14 GB here).
  Configurable with `memory=` under `[wsl2]` in `%UserProfile%\.wslconfig`.

## Bugs in this repo (already fixed)

- **`tests/lxd.py` inherited stdin into `lxc`** → launches hung until timeout
  under a harness with an open stdin. Root cause is F-001. Fixed in `14ce9c5`.
