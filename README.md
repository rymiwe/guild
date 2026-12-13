<p align="center"><img src="crests/guild.svg" width="160" alt="A guildhall on a gold shield"></p>

<h1 align="center">The Workflow Guild</h1>

<p align="center">Six tools for agent workflows, with shared tests, releases, and crests.</p>

<table align="center">
  <tr>
    <td align="center"><a href="https://github.com/rymiwe/quartermaster"><img src="crests/quartermaster.svg" width="96" alt="An abacus on a red shield"><br><b>quartermaster</b></a></td>
    <td align="center"><a href="https://github.com/rymiwe/conclave"><img src="crests/conclave.svg" width="96" alt="A gavel on a purple shield"><br><b>conclave</b></a></td>
    <td align="center"><a href="https://github.com/rymiwe/bridgekeeper"><img src="crests/bridgekeeper.svg" width="96" alt="A lantern on a blue shield"><br><b>bridgekeeper</b></a></td>
    <td align="center"><a href="https://github.com/rymiwe/bopeep"><img src="crests/bopeep.svg" width="96" alt="A crook on a green shield"><br><b>bopeep</b></a></td>
    <td align="center"><a href="https://github.com/rymiwe/orderly"><img src="crests/orderly.svg" width="96" alt="A gold bell on a black shield"><br><b>orderly</b></a></td>
    <td align="center"><a href="https://github.com/rymiwe/thresher"><img src="crests/thresher.svg" width="96" alt="A gear-toothed drum and a wheat stalk on an orange shield"><br><b>thresher</b></a></td>
  </tr>
</table>

| Tool | What it does | Motto |
| --- | --- | --- |
| [quartermaster](https://github.com/rymiwe/quartermaster) | Reads seat usage and routes work to seats with capacity. | *Rationes finitae sunt* ("the rations are finite") |
| [conclave](https://github.com/rymiwe/conclave) | Runs a review with multiple models and asks a judge for one decision. | *Quot capita, tot sententiae* ("as many heads, as many opinions") |
| [bridgekeeper](https://github.com/rymiwe/bridgekeeper) | Checks pushes, PR readiness, review posts, and merges. | *Thou shalt not push* |
| [bopeep](https://github.com/rymiwe/bopeep) | Tracks open PRs you authored or were asked to review. Reports the next step and merges eligible PRs. | *They will NOT come home on their own* |
| [orderly](https://github.com/rymiwe/orderly) | Shows the day's work on a browser new tab page. | *Audite, audite* ("hear ye, hear ye") |
| [thresher](https://github.com/rymiwe/thresher) | Finds small tasks in review findings and backlogs and turns them into PRs. | *Triticum a palea* ("the wheat from the chaff") |

## PR review workflow

All six member tools wire into one seven-stage pull request path from intake through harvest. Read the [PR review workflow guide](docs/pr-review-workflow.md) for the Mermaid diagram and stage notes, or open the standalone [HTML page](docs/pr-review-workflow.html) locally.

![Seven-stage Guild PR review workflow diagram](docs/pr-review-workflow.png)

## The style sheet

[`index.html`](index.html) shows the crests at several sizes, the palette, and prompts for painted character crests. [Open the style sheet on GitHub Pages](https://rymiwe.github.io/guild/).

## Rules of the house

- Use parchment `#efe4c8`, ink `#1d1a16`, tarnished gold `#b8892f`, and one field color per tool.
- Use the shared `wobble` SVG displacement filter for the thick ink outlines.
- Keep the glyph legible at 16 pixels. Use painted character crests in READMEs and on pages with room for them.

## Org config in `.guild.json`

Keep org details in local files outside version control. Store secret references in these files and keep secret values in your secret manager. Use made-up names such as `AcmeCorp` in tests and examples.

| File | What it holds |
| --- | --- |
| `<work root>/.guild.json` | Org defaults such as persona names, colleague handles, author identities, and secret references. |
| `<work root>/<repo>/.guild.json` | Repo settings such as ticket prefixes, the changelog route, the CI workflow, and lint allowances. Add `.guild.json` to the checkout's `.git/info/exclude`. |

- Quartermaster's `guild-config` reads `work_path_prefixes` and `work_github_owners` from `~/.config/work-account/config.json`. Set `WORK_ACCOUNT_CONFIG` to use another file.
- Pass `--repo OWNER/NAME` or let the loader read the GitHub `origin` of the current directory. Use `--path PATH` to read another directory's `origin`. The owner must match a work owner, and exactly one work root must contain the named checkout.
- The loader reads that checkout's `.guild.json` and any parent files up to the work root. Nearer values win, and objects merge key by key. Clones and worktrees use the same canonical checkout. `--org` reads only the root file and requires exactly one work root.
- Share top-level keys across tools. Put tool-specific keys under the tool's name.
- `guild-config` prints JSON for a dotted key. Use `-r` for a raw string or `--dump` for the merged config and its source files. Python callers import the loader and use `load()` and `Config.get()`.
- Bad usage exits 2. Unreadable or invalid config, an unrecognized owner, an absent or ambiguous checkout, no applicable `.guild.json`, and missing keys exit 3. Commands that need org config must load it before they post, merge, or push.

Example org config for a fictional team.

```json
{
	"personas": ["Pat"],
	"colleagues": {"alex": "alex-gh"},
	"author_logins": ["you-gh"],
	"author_emails": ["you@example.invalid"],
	"secrets": {"review_token": "<secret manager reference>"},
	"conclave": {"lint_names": ["Pat"]}
}
```

## Member checkouts and releases

[`roster`](roster) lists one tool per line. `bopeep sync` reads it to fast-forward Guild and the member checkouts on their remote default branches. It runs `install.sh --check` wherever an installer exists.

Member command wrappers call `guild-exec TOOL PATH "$@"`. Installers that emit these two-line wrappers compare their text during `install.sh --check`. Call other tools by command name on `PATH` so a release can supply its own dependencies.

- [`bin/guild-exec-host`](bin/guild-exec-host) is the host dispatcher when installed as `~/.local/bin/guild-exec`. It sends tools in the active release to its `bin/guild-exec`. Otherwise it calls Quartermaster's `~/code/quartermaster/bin/guild-exec`, which requires the tool's main checkout to be on its default branch with no uncommitted tracked changes. The fallback exits 3 if the checkout or command fails its checks.
- [`bin/guild-host-sync`](bin/guild-host-sync) fast-forwards Guild, the roster checkouts, and the checkout that `pstack-root` returns when available. `GUILD_SYNC_REPOS` (colon-separated paths) replaces that repository list. It updates only checkouts on their remote default branch with no uncommitted tracked changes. After syncing a checkout named `pstack`, it runs Quartermaster's `install.sh --pstack-links` using `QUARTERMASTER_HOME` or `~/code/quartermaster`. When `orderly` advances, it runs `systemctl --user try-restart orderly.service`. It reports each failure once through `job-notify` until the failure clears.
- [`bin/guild-release`](bin/guild-release) builds and checks isolated releases from [`tests/member-pins.json`](tests/member-pins.json). Every roster member needs a pin except `orderly`, which has no `guild-exec` commands. Release launchers bind jobs to one release so their helpers keep working across a switch.

| `guild-release` command | What it does |
| --- | --- |
| `prepare --root DIR` | Builds and checks a release under `DIR/releases` without activating it. Use `--pins FILE` or `--sources-dir DIR` to change the inputs. |
| `check --root DIR` | Checks the active release. Use `--release-id ID` to choose another release under the root or `check --release DIR` to name a release directory. |
| `deploy --root DIR` | Prepares, checks, and activates a release. |
| `switch --root DIR --release-id ID` | Checks and activates an existing release. It replaces the `current` symlink atomically and records the old release as `previous`. |
| `rollback --root DIR` | Restores `previous`. Use `--to ID` to choose another release. |
| `status --root DIR` | Lists releases, the `current` and `previous` pointers, and releases in use. |
| `prune --root DIR [--dry-run]` | Removes unused releases. It retains `current`, `previous`, and releases that running processes or retained job attribution baselines reference. On work hosts, unavailable job data stops pruning. |

### Pins, updates, and local CI

- [`bin/guild-pin`](bin/guild-pin) reads the pins on `origin/main` and checks whether member default branch heads passed their checks. Pass member names to limit the plan. `--apply` opens a pin PR and merges it when checks pass on its head and the base still matches. `--auto` also handles existing pin PRs before looking at member heads. It closes stale or conflicting PRs, reports failed local runs, and pings once when a pin PR head has waited an hour for a passing run.
- [`bin/guild-update`](bin/guild-update) reads `origin/HEAD` from its Guild checkout at `~/.local/share/guild/src` by default. It deploys `g-<sha12>` when the push workflows for that exact commit pass. It waits up to 24 hours for runs to appear and finish. After activation it checks the home installation, tries to restart `bopeep-watch.service`, prunes unused releases, and updates its source checkout. An installed marker preserves manual rollbacks. A failed deploy marker blocks retries of that commit until you remove the marker.
- [`bin/guild-local-ci`](bin/guild-local-ci) runs pending member or pin PR suites while Actions is off for the repo. It considers member heads that differ from their pins and open `pin/*` PR heads. In both cases it runs only on heads that lack a `local-tests` status. `guild-local-ci REPO SHA` reruns a suite at a full SHA, including after a failure. Logs go to `guild/local-ci/<repo>-<sha12>.log` under `$XDG_STATE_HOME` or `~/.local/state`.
- [`bin/guild-local-pass`](bin/guild-local-pass) runs `guild-local-pass REPO SHA -- COMMAND` in a temporary detached worktree at the requested commit. It posts the result as a `local-tests` status on that commit and returns the command's exit code if posting succeeds. Repositories come from `GUILD_MEMBER_SOURCES_DIR`, which defaults to `~/code`.

With GitHub Actions off for a repo, `guild-pin` and `guild-update` accept a successful `local-tests` status for the commit they check. The updater can also use the second parent's pass if the merge commit has the same tree. See the [release plan](docs/guild-release-plan.md) for setup and recovery commands.

Each release step starts the next one when it finishes. `guild-local-ci` reports each pass, and `guild-pin` each pin PR it opens or merges, to [`bin/guild-release-event`](bin/guild-release-event) `--after`. That command decides the next step with the same rules it applies to a GitHub delivery and starts its unit. The timers stay the fallback.

## Grok Bot pace check

[`bin/grokbot-pace-check`](bin/grokbot-pace-check) reads Quartermaster's cached usage and prints one line. It uses `$SEAT_USAGE_CACHE_DIR/latest.json` by default, or `~/.cache/seat-usage/latest.json` when the variable is unset. Use `--cache PATH` to choose another file.

- The script divides the percentage of weekly allowance used by the percentage of the week elapsed at the reading time. It rounds only for display.
- Exit 0 means the pace is at most 1.1x or usage is under 5% and the allowance is available. Exit 1 means pace is above the threshold or the allowance is exhausted.
- Exit 3 means the reading is missing, invalid, stale, more than 60 seconds in the future, or from a week that already reset. The default age limit is one hour from `as_of.grokbot`. Set `--max-age-s` or `GUILD_PACE_MAX_AGE_S` to change it.
- Exit 2 means the arguments or age limit are invalid.

```sh
bin/grokbot-pace-check || exit "$?"
```

## HITL scorecard lint

[`bin/scorecard-append`](bin/scorecard-append) validates one JSON object from stdin and appends it under a `flock` on `LOG.lock`. It exits 1 on an invalid row and leaves the log intact. It rejects a row that carries both lean timestamps. On a resolution row, it fills an absent `match_poteto` by comparing `ryan_pick` with the latest `poteto-shadow` lean when that lean is a letter.

[`bin/lint-scorecard`](bin/lint-scorecard) checks the human review scorecard without editing the log.

- Row checks cover timestamps with UTC offsets, canonical bot names from `agents/*/profile.json`, and `decision_id`. The lint also checks automation values, unavailable Jev reasons, `poteto-shadow` rows, and positive integer `test_lines` when present on correction rows.
- Decision checks run after a grace period of 15 minutes from the newest row. Use `--grace MIN` to change it. The bot needs a lean with `bot_lean_ts`, including when the lean is null. Jev needs a lean with `jev_ts` or an `unavailable` row with a reason. If both timestamps exist, the bot's must be strictly earlier.
- Report mode exits 0. `--fail-any` exits 1 on any finding. `--fail-new` exits 1 on findings after the baseline and 2 if no baseline exists. `--write-baseline` records the count of nonempty rows in `FILE.lint-baseline` once. Use `--by-bot` for counts by bot or `--json` for JSON output.
- Both commands use `--file FILE`, then `SCORECARD_FILE` or `HITL_SCORECARD_LOG`, then `~/agent-data/fleet/experiments/hitl-scorecard/log.jsonl`. Without `--file`, conflicting environment values cause exit 2.

```sh
printf '%s\n' "$row_json" | bin/scorecard-append || exit "$?"
bin/lint-scorecard --fail-new --by-bot
```

## Outcome ledger

[`bin/guild-ledger`](bin/guild-ledger) keeps an append-only JSONL record at `$GUILD_LEDGER` or `~/.local/state/guild/ledger.jsonl`. Run it from the Guild checkout.

| `guild-ledger` command | What it does |
| --- | --- |
| `append` | Validates one event from stdin and skips it if its ID already exists. |
| `backfill` | Joins posted Conclave findings to GitHub outcomes via REST. |
| `backfill-prs --repo OWNER/NAME` | Records merged and closed PRs from the last 30 days by default. Repeat `--repo` for more repos. |
| `refresh` | Runs both backfills. It reads the PR list from Guild, the roster, and `guild-config --org guild-ledger.pr_repos`. It pings once per failed step until that step passes. |
| `touches` | Reports human stops per merged PR from the ledger alone. The default window is seven days. |

See the [outcome ledger reference](docs/outcome-ledger.md) for the event schema and the limits of each measurement.

## Poteto watch

Grok Bot reads `@poteto` posts on X and passes proposal JSON to [`bin/poteto-watch`](bin/poteto-watch). The command checks the Guild repository allowlist, kill switch at `~/.config/guild/poteto-watch.off`, Grok Bot pace, and daily and open PR caps.

- `precheck` checks whether a run can proceed. `status` shows state, pace, and open PRs.
- `intake PROPOSAL.json` checks the proposal, skips duplicates, and records the rejected proposal or prepares a build worktree.
- `open-pr PROPOSAL.json --worktree DIR` checks the committed diff for disallowed paths and secrets and verifies that the target is outside work repos. It runs tests before opening a draft PR and writing to the outcome ledger. It reports `true-check` by default. Use `--require-true` to require a pass or `--dry-run` to check without publishing.
- `report` summarizes decisions and PR outcomes. `set-cursor POST_ID` sets the starting point for live runs.

The [Poteto watch runbook](docs/poteto-watch.md) describes proposal fields, caps, and rollout modes.

## Triage and review requests

- [`bin/guild-triage`](bin/guild-triage) gathers failed job alerts and seat health markers from the local machine or additional hosts over read-only SSH. `collect` deduplicates incidents and writes excerpts to local evidence bundles. It prefers the active release's Quartermaster config for local job paths. `record INCIDENT_ID --outcome OUTCOME --summary TEXT` records a disposition. `status` reports the kill switch, draft PR count and cap, and recent dispositions. See the [triage runbook](docs/guild-triage.md).
- [`bin/work-review-requests-check.sh`](bin/work-review-requests-check.sh) reads GitHub metadata for review requests to the owner or the owner's teams. It gets the repos and login from `guild-config --org review_requests.repos` and `guild-config --org review_requests.owner_login`. It tracks active requests by PR number and repo in `--seen FILE` or `REVIEW_REQUESTS_SEEN`. It prints new requests as tab-separated rows and exits 10 when there are none. `--dry-run` leaves existing seen entries intact.
- [`bin/autostart_draft_review.py`](bin/autostart_draft_review.py) checks whether a colleague's new request can start a draft review. The poller enables it with `--auto-start-draft` or `AUTOSTART_DRAFT=1` and requires `AUTOSTART_PREFS`. The default threshold is under 100 changed lines. Eligible requests need a classified repo, acceptable risk, and an unchanged head. The helper checks daily limits and writes a draft job directory with `HOLD-NO-POST`. Its CLI has `decide`, `start`, `write-hook`, and `hook` commands. See the [review-request gate reference](docs/review-request-gates.md).

## TRUE checks, Poteto judging, and memory lint

- [`bin/true-check`](bin/true-check) evaluates whether an action is trivial, reversible, unrisky, evidently better, and consistent with Poteto principles. `eval SUBJECT.json` runs the fixed rules and uses independent model judgment for the evidence and principle checks. It also checks the gate ledger when the action requires approval. It exits 0 when the action is allowed, 11 on a hold, and 3 on bad usage. `verify RESULT.json SUBJECT.json` checks the subject hash, reruns the evaluation, and consumes a required one-time PASS record on success. `limits` prints the rule limits. `ledger-render` renders the gate ledger and `ledger-check FILE` checks the rendered copy for drift.
- [`bin/poteto-judge`](bin/poteto-judge) reads options recorded before the decision card and omits bot and Jev leans. `card DECISION_ID` asks an independent model which option best follows the [rubric](docs/rubric-v1.md) and whether future decisions could use a rule or assistance. On a quota error from its default seat, and only then, it makes one call to a fallback seat picked by `seat-usage`, with the same prompt and checks, and logs the fallback on the row. It returns a display line, an automation assessment, a `poteto-shadow` row, and any rule candidate. The caller appends the row. `request DECISION_ID` prints a request without calling a model. Add `--true-subject SUBJECT.json` to include the evidence and principle questions from `true-check`.
- [`bin/memory-lint`](bin/memory-lint) checks each Claude project's `memory/MEMORY.md` for links to missing Markdown files and for memory files that the index omits. Use `--root DIR` to replace `~/.claude/projects`. It prints nothing on a clean run. It exits 1 for findings or 2 if the root is missing.

## systemd user units

| Service | Command | Timer | Schedule |
| --- | --- | --- | --- |
| [`guild-host-sync.service`](systemd/guild-host-sync.service) | `guild-exec guild bin/guild-host-sync` | [`guild-host-sync.timer`](systemd/guild-host-sync.timer) | 5 minutes after boot, then every 15 minutes after activation. |
| [`guild-ledger-refresh.service`](systemd/guild-ledger-refresh.service) | `guild-exec guild bin/guild-ledger refresh` | [`guild-ledger-refresh.timer`](systemd/guild-ledger-refresh.timer) | Daily. The timer catches up on a missed run when it starts. |
| [`guild-local-ci.service`](systemd/guild-local-ci.service) | `guild-exec guild bin/guild-local-ci` | [`guild-local-ci.timer`](systemd/guild-local-ci.timer) | 9 minutes after boot, then every 10 minutes after activation on the pin host. |
| [`guild-pin.service`](systemd/guild-pin.service) | `guild-exec guild bin/guild-pin --auto` | [`guild-pin.timer`](systemd/guild-pin.timer) | 7 minutes after boot, then every 15 minutes after activation on the pin host. |
| [`guild-pstack-sync.service`](systemd/guild-pstack-sync.service) | `~/.local/share/guild/src/bin/guild-host-sync` with `GUILD_SYNC_REPOS` set to `pstack` | [`guild-pstack-sync.timer`](systemd/guild-pstack-sync.timer) | 10 minutes after boot, then every 15 minutes after activation on the Surface. |
| [`guild-update.service`](systemd/guild-update.service) | `~/.local/share/guild/src/bin/guild-update` | [`guild-update.timer`](systemd/guild-update.timer) | 5 minutes after boot, then every 2 minutes after activation on the Surface. |

## Scripts

| File | What it does |
| --- | --- |
| [`scripts/local-suite`](scripts/local-suite) | Runs the Guild CI test commands against the pinned member checkouts. |
| [`scripts/ci-step`](scripts/ci-step) | `scripts/ci-step WORKFLOW STEP_NAME...` runs named `run:` steps from a workflow in the current checkout. It uses an empty home directory, a clean environment, the caller's `python3`, and `CI_ENV` for workflow variables. |
| [`scripts/build-crests.py`](scripts/build-crests.py) | Generates the seven SVGs under `crests/` from the sprite in `index.html` using Python's standard library. |
| [`scripts/migrate-autostart-prefs.py`](scripts/migrate-autostart-prefs.py) | Renames legacy draft review prefs, state files, and pause markers when their new names are unused. It fills missing prefs from `--state-dir`, `--gates-dir`, `--audit-log`, and `--timezone`. Pass `--owner-login` if neither owner key is set. Use `--dry-run` to preview the changes. |

## Docs

- [Guild release plan](docs/guild-release-plan.md) covers pins, activation, rollback, and local CI.
- [Guild triage](docs/guild-triage.md) describes the scheduled alert review and evidence bundles.
- [Teammate PR intake proposal](docs/intake-in-guild.md) describes a proposed team setup.
- [Outcome ledger](docs/outcome-ledger.md) defines events, backfills, and human stop counts.
- [Poteto watch](docs/poteto-watch.md) defines proposal fields, run modes, and caps.
- [PR review workflow](docs/pr-review-workflow.md) traces a pull request across all seven stages, with a standalone [HTML page](docs/pr-review-workflow.html) and [PNG export](docs/pr-review-workflow.png).
- [Review-request gates](docs/review-request-gates.md) describes request detection and draft review rules.
- [Poteto judge rubric v1](docs/rubric-v1.md) lists the principles and response schema.

## Tests

Run these commands from the Guild checkout.

```sh
scripts/local-suite
python3 tests/test_memory_lint.py -v
```

`scripts/local-suite` needs `gitleaks` and `tmux` on `PATH`. It reads [`tests/member-pins.json`](tests/member-pins.json) and checks out the exact member commits in a temporary directory. It uses member clones under `GUILD_MEMBER_SOURCES_DIR` or `~/code` and fetches from their origins if a pin is missing locally.

The suite runs the test commands from [`.github/workflows/ci.yml`](.github/workflows/ci.yml), including the installed PR gate contract, Bridgekeeper posting suites against pinned Conclave, and the release lifecycle. [`tests/test_guild_local_pass.py`](tests/test_guild_local_pass.py) checks that the two lists stay in sync. The suite stops at the first failure and prints `local-suite: passed` on success. Inside a T3 agent session, run `systemd-run --user --scope --quiet scripts/local-suite` so the tmux test runs in its own scope.

The separate memory lint tests cover a clean tree, orphan and dangling entries, a missing index, and a missing root.

## Changing a crest

1. Edit the crest's `<symbol>` in the hidden SVG sprite in `index.html`.
2. Run `scripts/build-crests.py` to regenerate `crests/*.svg`.
3. For a member crest, copy the generated file to `assets/logo.svg` in that tool's repo.
