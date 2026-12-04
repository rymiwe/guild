# Guild release plan

**Goal.** Update the Surface to one verified set of Guild tools without copying a command into a terminal for each release. Keep the Surface guard in place and keep the previous release usable for rollback.

**Status.** Steps 1 to 3 are done. Step 4 is done: the owner enabled the updater on the Surface on 2026-11-18, and its first run activated `g-086883398120` with the Quartermaster cgroup fix. Running jobs stay on the release they started on across a switch and a `bopeep-watch` restart, and `guild-release prune` keeps releases used by a running process or named by a retained attribution baseline. Running `.github/workflows/ci.yml` on GitHub Actions requires the `GUILD_READ_TOKEN` repository secret (`contents:read` on `bridgekeeper`, `bopeep`, `quartermaster`, `conclave`, and `thresher`).

| Step | Work | Done when |
| --- | --- | --- |
| 1. Test the cross-repo contract | Pin a known-good set of member commits in Guild. Install them into a temporary prefix and run `pr-gate` with the real `pr-lint` and `threads-check`. Use synthetic GitHub responses. | Guild CI sees a clear gate, a blocker URL, and an error when a helper is missing. The test never changes the host installation. |
| 2. Prepare and switch a release | Build the candidate from the pins in a separate directory. Check it before atomically switching one active pointer. Retain the prior release. | An interrupted or failed preparation leaves the old commands callable. A successful switch and rollback restore the expected commands and dependencies. |
| 3. Keep running jobs on their release | Resolve the concrete release path at job startup. Give child processes that release's commands on PATH. Define when the watcher restarts and when old releases can be removed. | An old job calling a helper after activation still gets its old helper. A new job gets the new helper. Restarting the watcher leaves running jobs intact. |
| 4. Roll out to the Surface | Verify the complete mechanism on BLD. After approval, enable the Surface-owned updater once. Publish only releases that pass Guild CI on their exact pins. | A routine release activates without a terminal command. A failed candidate leaves the previous release active and reports the error. |

## Scope

Member repos own their unit and component tests. Guild owns the installed command contracts and release lifecycle. A member suite that needs a sibling's file exits 77 in its own CI and runs in Guild CI against both pins. Bridgekeeper's three posting suites (`test-evidence-check.sh`, `test-post-gated-review.sh`, `test-review-lint.sh`) need Conclave's label checker and run that way. Keep machine configuration, credentials, and live job state outside release directories. A change that makes shared state unreadable by the previous release needs its own rollout decision.

Do not add a rollout format or scheduler in step 1. The first deliverable is the integration test and its exact input pins. Record the test command and result in the change that closes each step.

## Step 1 checks and pins

- **Pins**: `tests/member-pins.json` holds the member commits. CI and `guild-update` read that file; git history records each bump and why. `bin/guild-pin` prints which pins would move to their member's trunk head and the commits each carries. `bin/guild-pin --apply` opens the bump PR, waits for Guild CI, and merges it. A member head moves when every check run on it passed, or, while Actions is off on that member, when a `local-tests` status on it passed (see [When GitHub Actions is off](#when-github-actions-is-off)). Any other head keeps its old pin, a head with no check runs included.
- **Command**: `python3 tests/test_pr_gate_contract.py -v`
- **Result**: `Ran 7 tests in 5.500s, OK` (installed wrappers, clear gate `pr-gate PASS`, blocker URL `FAIL: unanswered_threads: unanswered: https://github.com/AcmeCorp/widgets/pull/7#discussion_r456`, real `pr-lint` failure, missing `threads-check` error, missing `pr-lint` error, and unchanged host install paths; also verified against shallow detached-HEAD CI-style source clones with `GUILD_MEMBER_SOURCES_DIR`).
- **CI workflow**: `.github/workflows/ci.yml` checks out the exact SHAs from `tests/member-pins.json` using `secrets.GUILD_READ_TOKEN` (failing closed if unset) and runs `python3 tests/test_pr_gate_contract.py -v`.

## Step 2 checks and mechanism

- **Release tool (`bin/guild-release`)**: `prepare`, `check`, `switch`, `deploy`, `rollback`, and `status` manage releases under `--root`:
  - Builds candidate checkouts, `install.sh` prefixes, and release-bound `bin/` + `hooks/` launchers (with `bin/guild-exec` binding `PATH`, `CONCLAVE_HOME`, `BRIDGEKEEPER_HOME`, `BOPEEP_HOME`, and `QUARTERMASTER_HOME` to that concrete release while keeping `HOME`, `.guild.json`, and `bopeep.state_dir` external). pstack is not copied into a release: installers read the user's one checkout (`PSTACK_HOME`, default `~/code/cursor-plugins/pstack`), and `pstack-root` resolves it from `HOME` at run time.
  - Verifies checkout integrity, `install.sh --check`, and the installed `pr-gate` contract before promoting from `.staging/` and atomically replacing the `current` symlink while retaining `previous`.
- **Commands**: `python3 tests/test_pr_gate_contract.py -v && python3 tests/test_release_lifecycle.py -v`
- **Results**:
  - `python3 tests/test_pr_gate_contract.py -v`: `Ran 7 tests in 6.342s, OK`
  - `python3 tests/test_release_lifecycle.py -v`: `Ran 4 tests in 67.341s, OK` (external config/state separation and fail-closed initial rollback, interrupted preparation leaves `r1` active and callable, failed candidate check on broken `conclave/scripts/risk_freshness.py` and failing `--check-cmd` leaves `r1` active, and `r1` -> `r2` switch + `rollback` restores both commands such as `bopeep-v2-only`/`pr-lint` and dependencies such as `CONCLAVE_HOME/scripts/risk_freshness.py` without modifying guarded host paths).
- **CI workflow**: `.github/workflows/ci.yml` also runs `python3 tests/test_release_lifecycle.py -v` against the pinned `.deps` checkouts.

## Step 3 checks and mechanism

- **A job binds to one release when it starts.** A launcher reached through `current` resolves the link once, with `readlink -f`. Its `guild-exec` then puts that release's concrete `releases/<id>/bin` first on `PATH` and exports `GUILD_RELEASE_DIR`. Every child inherits that `PATH`, so each later helper call, by name or through a member-format host wrapper (`exec guild-exec TOOL PATH`), runs the same release. No member repo change was needed.
- **tmux jobs keep it too.** `job-launch` starts each job in a detached tmux session. A new session takes `PATH` from the tmux client, not from the server, so the job gets the launcher's release. Other variables come from the server's environment, which is that of the job that started the server. So a job's `GUILD_RELEASE_DIR` and `*_HOME` can name an older release than its `PATH`. Guild commands are unaffected, because `guild-exec` resets those variables from its own release. A process that reads them directly sees the older release. The test starts the tmux server with r1's `PATH` and variables and shows a job started from r2 still runs r2.
- **Rules for entry points.** Inside a job, call Guild commands by name, or through a host wrapper that dispatches with `guild-exec` on `PATH`. A direct path into `<root>/current/bin` or `<root>/current/hooks` resolves `current` at each call and does not stay bound. A job bound to a release that lacks a command fails closed: that release's `guild-exec` refuses it.
- **When `bopeep-watch` restarts.** A switch or rollback does not restart the watcher. A running watcher keeps starting jobs on the release it started on. The test shows this: the old watcher starts its job after the switch, and the job still runs r1. After a successful `switch` or `rollback`, run `systemctl --user try-restart bopeep-watch.service`. The step 4 updater owns that call. The unit sets `KillMode=process`, so the restart stops only the watcher process. Jobs already running in tmux keep running on their own release.
- **When an old release can be removed.** Never remove `current` or `previous`. Remove any other release only when no running process is bound to it. `guild-release status` reports `in_use` from `/proc`. A process counts for a release when its executable, working directory, a command-line argument, a `PATH` entry, `GUILD_RELEASE_DIR`, or a `*_HOME` variable that `guild-exec` sets lies in that release. Counting the inherited variables keeps a release that a job could still reach through them; it can hold an old release until the tmux sessions that inherited it exit. A tmux server, which leads its own session, is skipped: it keeps the environment of the job that started it but runs no Guild code. A tmux client still counts, so a session being started keeps its release. Processes of other users are not read. A process also counts for each release that an attribution baseline (`*attribution-baseline.json`) in its working directory, or a parent of it, names. Bridgekeeper's `attribution-guard` records every repository a job's git commands touch, release checkouts included, and its end-of-job `check` fails closed when one is missing. `job-launch` runs the job and that check from the job dir, so the baseline's releases stay until the job's last process there exits. A baseline that cannot be read stops `status` and `prune`, which then remove nothing. Prune also reads baselines in job directories under `quartermaster.jobs.root`. A stopped job can still need its original baseline for posting, so its release stays until the job is archived outside that root. On a work host, an unavailable job root or unreadable baseline stops pruning. Personal hosts without a work-account configuration still prune using the running-process checks. `guild-release prune [--dry-run]` lists these release IDs under `retained_for_attribution` in its JSON output. A new job can only bind to `current`, or to a release that a running bound process already holds, so a release found unused stays unused.
- **Commands**: `python3 tests/test_pr_gate_contract.py -v && python3 tests/test_release_lifecycle.py -v`
- **Results**:
  - `python3 tests/test_pr_gate_contract.py -v`: `Ran 7 tests in 6.521s, OK`
  - `python3 tests/test_release_lifecycle.py -v`: `Ran 5 tests in 117.487s, OK`. The new `test_running_jobs_keep_their_release_across_switch_and_watcher_restart` runs the real `bopeep-watch --once` through `current/bin`. Its harvest command starts each job in a detached tmux session, as `job-launch` does. Watcher W1 starts on r1 and holds while `current` switches to r2, then starts job A. A restarted watcher W2 starts job B on r2. After a further switch to r3, each job calls `pr-lint` again, by name and through a host wrapper whose `guild-exec` links to `current`. Job A prints the r1 result (`pr-lint PASS`) on both calls, and job B prints the r2 result (`pr-lint PASS (v2)`) on both. The same host wrapper outside a job prints the r2 result. While A runs, `prune` keeps r1. Once A exits, `prune` removes r1, even though the tmux server still has r1 on its `PATH`.
- **CI workflow**: `.github/workflows/ci.yml` installs tmux before the lifecycle tests. The job binding test fails, rather than skips, when tmux is missing under `CI`.

## Step 4 checks and mechanism

- **Updater (`bin/guild-update`, `systemd/guild-update.{service,timer}`)**: every 2 minutes it fetches its own Guild checkout (`~/.local/share/guild/src`) and reads `origin/HEAD`. It installs release `g-<sha12>` only when the latest attempt of every push workflow run on that exact commit completed with success, skipped, or neutral, or, while Actions is off on Guild, when a `local-tests` status on that commit passed. A merge commit with the same tree as its second parent (a pin PR merged while main stood still) also takes that parent's `local-tests` pass. It waits while CI is queued or running, and fails after 24 hours of waiting. A run stops at 20 minutes.
  - It exports that commit to a candidate directory, fetches each pinned member under `~/code`, and runs the candidate's `guild-release deploy` (or `switch`, when an earlier run built the release but did not activate it). On success it records `<root>/installed/<id>`, runs `systemctl --user try-restart bopeep-watch.service` and `guild-release prune`, and moves its checkout to that commit.
  - A failed deploy writes `<root>/failed/<id>` and leaves the active release and the checkout in place. Later runs skip that commit until the next Guild commit; delete the file to retry it. A failed CI run is checked again each run, so a passing re-run recovers the commit.
  - Every failure exits 1 and sends one `job-notify --send` ping per commit and kind. A fetch or GitHub API error retries quietly; from the 60th in a row (two hours at the timer's pace) each run fails, with one ping for the streak.
  - The updater and host `guild-exec` run from that checkout, so a new version of either takes effect only with a release that passed CI and deployed.
  - `installed/` outlives `prune`. A commit installed once is never reinstalled, so a hand rollback or switch stands until the next Guild commit.
- **Host `guild-exec` (`bin/guild-exec-host`)**: member wrappers in `~/.local/bin` and `~/.claude/hooks` call `guild-exec TOOL PATH`. Linked as `~/.local/bin/guild-exec`, this sends a tool the active release carries to that release, and any other tool (for example `orderly`) to `~/code/quartermaster/bin/guild-exec`. With no release it sends everything there, so installing it first changes nothing.
- **BLD verification (2026-11-18)**: `guild-release deploy` into a scratch root with `tests/member-pins.json` built `bld1` in 8 s. Through `current/bin`, `pr-gate --repo rymiwe/guild --pr 6` printed the same eleven lines as the live `~/.local/bin/pr-gate`. A second release from member trunks switched and rolled back. The Quartermaster pin [d47a182](https://github.com/rymiwe/quartermaster/commit/d47a182c8e5d03f95c681fcb4a51de34d690f8e3) is the cgroup fix ([quartermaster#109](https://github.com/rymiwe/quartermaster/pull/109)).
- **Command**: `python3 tests/test_guild_update.py -v`. **Result**: `Ran 8 tests, OK` (a `local-tests` pass installs only the exact commit, or a merge commit with its head's tree; waits on running or missing CI and fails once after 24 hours; a member fetch error retries quietly and fails from the eighth run in a row with one ping; failed CI pings once, installs nothing, and recovers when a re-run passes; a hand rollback stands after prune removes the rolled-away release; passed CI activates, a repeat run is a no-op, the host `guild-exec` routes release and non-release tools, and a CI-passed commit with an unfetchable pin leaves the release and the updater checkout where they were, then skips that commit).

### Enable on the Surface (owner runs, once)

```bash
gh repo clone rymiwe/guild ~/.local/share/guild/src
ln -sfn ~/.local/share/guild/src/bin/guild-exec-host ~/.local/bin/guild-exec   # no-op until a release exists
~/.local/share/guild/src/bin/guild-update && readlink ~/.local/share/guild/current
systemctl --user link ~/.local/share/guild/src/systemd/guild-update.service ~/.local/share/guild/src/systemd/guild-update.timer
systemctl --user enable --now guild-update.timer
```

Check the launcher version: `~/.local/share/guild/current/code/quartermaster` must contain [d47a182](https://github.com/rymiwe/quartermaster/commit/d47a182c8e5d03f95c681fcb4a51de34d690f8e3). Undo: `systemctl --user disable --now guild-update.timer`, then `ln -sfn ~/code/quartermaster/bin/guild-exec ~/.local/bin/guild-exec` and `systemctl --user try-restart bopeep-watch.service`.

## Every roster tool is in the release

`guild-release prepare` and `deploy` refuse a pins file that leaves out a tool named in [`roster`](../roster), unless `NOT_RELEASED` in `bin/guild-release` lists it with a reason. Only `orderly` is listed: it has no `guild-exec` commands. A release-bound job runs a host wrapper's `guild-exec TOOL` through its release, and that `guild-exec` refuses a tool the release lacks. On 2026-11-19 the Surface's scheduled `thresher` harvest exited 3 for that reason: `tests/member-pins.json` had no Thresher pin. `switch` and `rollback` still accept a release built before this rule.

## Normal release

Each step on the pin host starts the next one when it finishes. The timers stay as the fallback.

1. The pin host's `guild-local-ci.timer` runs a merged member head's suite within 10 minutes (see [When GitHub Actions is off](#when-github-actions-is-off)). Its pass starts `guild-pin.service`.
2. `bin/guild-pin --auto` opens a pin bump PR for each member head that passed, and starts `guild-local-ci.service`. That runs `scripts/local-suite` on the PR head, about 10 minutes on the pin host, and its pass starts `guild-pin.service` again, which merges the PR. With Actions on, the run that opens the PR waits for CI and merges it. Manual runs can still use `bin/guild-pin --apply`.
3. Within 2 minutes of the merge, the Surface's `guild-update.timer` builds and activates `g-<sha12>` and restarts `bopeep-watch`. A deploy takes about 12 seconds.
4. On BLD (where `guild-exec` runs directly from `~/code/<tool>`), `guild-host-sync.timer` runs `bin/guild-host-sync` every 15 minutes to fast-forward `guild`, `roster` checkouts, and `pstack`, and `try-restart` `orderly.service` when `orderly` advances.
5. On the Surface, `guild-pstack-sync.timer` runs the deployed `bin/guild-host-sync` every 15 minutes on pstack alone (`GUILD_SYNC_REPOS`). It leaves the Surface's `~/code/<tool>` checkouts alone, because Surface tools run from the release.

On both hosts, each pstack sync runs quartermaster's `install.sh --pstack-links`, so Codex, Antigravity and cursor-agent see a skill pstack added or removed. On the Surface that `install.sh` comes from the active release. Enable the Surface timer once:

```bash
systemctl --user link ~/.local/share/guild/src/systemd/guild-pstack-sync.service ~/.local/share/guild/src/systemd/guild-pstack-sync.timer
systemctl --user enable --now guild-pstack-sync.timer
```

## Event wakeups

A GitHub delivery can start the same commands the timers run. It does not skip their checks. `bin/guild-release-event` reads one authenticated body on stdin. The host ingress sets `GUILD_EVENT_AUTHENTICATED=1` after it checks the signature. Without that, the command checks `GUILD_EVENT_SIGNATURE` against `GUILD_GITHUB_WEBHOOK_SECRET` and otherwise exits 2.

`GUILD_RELEASE_EVENT_STEPS` names what this host may start: `local-ci`, `pin`, `update`. Unset, the command records the delivery and starts nothing.

- A push to a pinned member's default branch starts `guild-local-ci MEMBER SHA` only when that commit is still the live head, Actions is off, and the commit has no `local-tests` status.
- A `local-tests` success, or a completed successful check, on that live head starts `guild-pin --auto`. The same pass on the live head of an open `pin/*` pull starts `guild-pin --auto`.
- An opened or updated `pin/*` pull in this Guild repo starts `guild-local-ci GUILD SHA` when its head is still an open pin head, Actions is off, and the head has no `local-tests` status.
- A merged `pin/*` pull whose merge commit is the live default head, with the pull head as a parent, starts `guild-update`. A pass on that live Guild head does too.

A repeated delivery id, a stale head, and a fork pull do nothing. A delivery marker older than 7 days is removed. Open pin pulls are read with paginated REST (`GET /repos/{owner}/{repo}/pulls`, 100 per page), including from the timers. `systemd/guild-release-event-pin.service` (`local-ci,pin` on the pin host) and `systemd/guild-release-event-update.service` (`update` on the installer host) have no install section. The `guild-pin`, `guild-local-ci`, and `guild-update` timers stay the fallback.

Activation still to do, and not done by installing this tree: point the existing ingress at the command with the body on stdin, set the steps on that host, and leave the timers enabled. Other open release work stays with its current owners.

### Steps start the next step

The release steps use the same rules without a webhook. `guild-local-ci` reports each pass it posted with `guild-release-event --after status REPO SHA`. `guild-pin` reports each pin pull it opened or merged with `guild-release-event --after pull_request NUMBER`. The command reads that repository or pull from GitHub, builds the body GitHub would deliver, and decides with the rules above. It then starts the next step's unit with `systemctl --user start --no-block`, either `guild-local-ci.service` or `guild-pin.service`. It records no delivery and needs no secret. The started unit runs its full command with its own checks and lock.

- **Install step.** The installer runs on the Surface, so `--after` only reports it. A 2-minute `guild-update.timer` there picks it up. That is one changed line in a file each release already reloads, with no command from the pin host to the Surface. An idle run fetches the Guild checkout and exits in about a second. A changed unit file takes effect at the activation after the release that carries it: `guild-update` runs `systemctl --user daemon-reload` after each switch, before it moves its checkout.
- **Lost starts.** A start sent while that unit still runs does nothing, so the work waits for the unit's timer. This happens when two members merge close together: the second member's pin PR opens on the next `guild-pin.timer` run after the first pin PR merges.

## When GitHub Actions is off

While Actions is off on a repo, a `local-tests` commit status stands in for its CI. `bin/guild-local-pass REPO SHA -- COMMAND` runs COMMAND in a new detached worktree of `~/code/REPO` at exactly SHA, then posts `success` or `failure` on that commit. A pass on one commit never counts for another, so a new head always needs its own run.

`guild-local-ci.timer` on the pin host runs `bin/guild-local-ci` every 10 minutes and does the runs a CI runner would:

1. For each member with Actions off whose trunk head differs from its pin and has no `local-tests` status, it runs that member's workflow test steps at the head through `scripts/ci-step`, which reads the steps from the commit under test.
2. `guild-pin --auto` then opens the pin PR and leaves it open: with Actions off on Guild, no check will come.
3. `guild-local-ci` runs `scripts/local-suite` on the PR head. The next `guild-pin --auto` run merges the PR on that exact head's pass. A pin PR whose base main has moved past is closed instead, and the run re-plans on the new main, so the merge always has the tested tree.
4. The updater installs the merge commit on the head's pass. If main still moved in the moment before the merge, the trees differ and the updater waits: run `bin/guild-local-pass guild SHA -- scripts/local-suite` on the merge commit.
5. A commit pushed straight to Guild main needs that same run by hand before the Surface installs it.

A failed run is not retried, so its head waits for a person. `guild-pin --auto` sends one ping for a failed run on a member head or on the open pin PR head, and exits 1 on each run until it clears. It reads member heads only while no pin PR is open, so a failed member head pings once that PR merges or closes. The ping names the run's log, `~/.local/state/guild/local-ci/<repo>-<sha12>.log`, and the rerun: `systemd-run --user --scope --quiet guild-exec guild bin/guild-local-ci REPO SHA`. That form runs REPO's suite on that full commit SHA the way the timer does, whatever status the commit carries, and replaces the status. An open pin PR head that has waited over an hour from its commit for a passing run pings the same way. That ping names the rerun and `journalctl --user -u guild-local-ci` in place of a log, since a run that never started, as when guild-local-ci cannot read GitHub, has none. Run a suite by hand from its own scope, as that command does: inside a T3 agent's scope, quartermaster's `job-launch` wraps tmux in `systemd-run --user`, which fails in a clean env.

`scripts/local-suite` runs the test steps of `ci.yml` against the pinned members. `tests/test_guild_local_pass.py` fails when the two lists drift. An updater older than this gate cannot install a commit without CI, so the first release with the gate was installed by running its own `bin/guild-update` once by hand on the Surface.

To turn Actions back on:

1. Enable it, all actions allowed, on each repo: `for r in guild conclave quartermaster bridgekeeper bopeep thresher; do gh api -X PUT repos/rymiwe/$r/actions/permissions -F enabled=true -f allowed_actions=all; done`.
2. Re-add the two required checks, both from the GitHub Actions app (id 15368): `suite` on conclave `master` and `test` on quartermaster `main`. For conclave: `gh api -X PATCH repos/rymiwe/conclave/branches/master/protection/required_status_checks --input checks.json`, with `checks.json` holding `{"strict": false, "checks": [{"context": "suite", "app_id": 15368}]}`.
3. Check that Guild Pages and the quartermaster seats widget run again: `gh run list --repo rymiwe/guild --limit 3`, and the same for quartermaster.

The local gate can stay. Each gate reads a repo's Actions state first, so once Actions is on again the check runs decide and a `local-tests` status counts for nothing. A failed read of that state blocks; it never reads as off. Limits: `guild-local-pass` trusts the command it is given, and records it in the status description, so a wrong command posts a pass that means nothing. A billing failure with Actions still enabled blocks until Actions is turned off or a run passes.

A new roster tool also needs a pin, a checkout step in `.github/workflows/ci.yml`, and `contents:read` for `GUILD_READ_TOKEN`.

## Open follow-ups

- Passing `-e GUILD_RELEASE_DIR=...` and the `*_HOME` variables to `tmux new-session` in `job-launch` (quartermaster) would make a job's variables match its `PATH` and let `prune` free an old release sooner. Guild commands do not need it.

- A statechart log write error in the inherited `pr-gate` can hide earlier gate results. Track that independently of release activation. The archived Conclave report is under `~/code/conclave/tmp/council/guild-pr-gate-move/`.
