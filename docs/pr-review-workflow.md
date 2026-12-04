# PR review workflow harness

How the six Guild member tools wire into one PR review path. Org facts stay in `.guild.json` (via quartermaster `guild-config`). Commands call each other by name on `PATH` through `guild-exec`.

Rendered page with crests and a stage-by-stage walk-through: [`pr-review-workflow.html`](pr-review-workflow.html). PNG export: [`pr-review-workflow.png`](pr-review-workflow.png). The Mermaid below has the same steps. Node color is the owning tool. GATE marks a step that can block the PR. ✦ marks a step where a model runs. Every other step is plain code.


```mermaid
flowchart TB
  subgraph S1["1 Intake: find the PRs that need you"]
    GH["Open PRs on GitHub"] --> WATCH["Plan one next step per PR<br/>(bopeep-watch → plan.json)"]
    GH --> REQ["Alert on new review requests<br/>(work-review-requests-check)"]
    WATCH --> ORDERLY["New-tab board of today's review work<br/>(orderly)"]
    REQ --> ORDERLY
  end
  subgraph S2["2 Ready: checks before the PR leaves your machine"]
    PUSH["GATE · Refuse unsafe pushes<br/>(push-guard)"] --> RRG["GATE ✦ Hold ready-for-review until a local<br/>model review passed on this head<br/>(ready-review-gate)"] --> PRG["GATE · Lint the PR, confirm every thread answered<br/>(pr-gate)"]
  end
  subgraph S3["3 Route: pick reviewers with headroom"]
    RISK{"How risky?<br/>low → 1 · med/high → 2 vendors"} --> SU["Pick seats with usage left<br/>(seat-usage --route lineup)"] --> JL["✦ Start a headless review job<br/>(job-launch)"]
  end
  subgraph S4["4 Council: several models, one judgment ✦"]
    P0["0 Dry-run seating"] --> P1["1 Models review blind"] --> P2["2 Chair merges notes<br/>(findings.json)"] --> P3["3 Outside judge rules<br/>(Jev → judgment.md)"] --> P4["4 Draft comments<br/>(decide.md)"] --> P5["5 TRUE self-check<br/>never blocks"]
  end
  subgraph S5["5 Post: one checked path to GitHub"]
    RPG["GATE · Block raw gh reviews on work PRs<br/>(review-post-gate)"] --> PRG2["GATE · The only path allowed to post<br/>(post-review-gate)"] --> EV["GATE · Every note needs a failing repro<br/>(evidence-check)"] --> API["Review or advisory comment<br/>published"]
  end
  subgraph S6["6 Shepherd: one next step, then land"]
    PLAN["Pick one next step per PR<br/>(bopeep · bopeep go)"] --> PERS{"Whose repo?"}
    PERS -->|personal| MG["GATE · One findings ballot, then this head<br/>(needs-findings · merge-gate review)"] --> MM["GATE · Squash-merge only the approved head<br/>(merge-gate merge)"]
    PERS -->|"work, teammate approved"| WORK["Offer the merge<br/>(go --merge-work · automerge)"] --> AMG["GATE · Merge only if every check passes<br/>(automerge-gate)"]
  end
  subgraph S7["7 Harvest: leftovers become tiny PRs"]
    HV["Collect small sourced tasks<br/>(harvest → winnow → sheaf)"] --> ACT["✦ Start a build job<br/>(job-launch)"] --> FG["GATE · Re-check size limits<br/>(followup-gate verify)"] --> DO["Open a draft PR, no reviewers<br/>(draft-open)"]
  end
  S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7
  DO -.-> BACK(["↺ back to 1 Intake"])

  classDef github fill:#efe4c8,stroke:#6e6558,color:#1d1a16,stroke-dasharray:4 3
  classDef bopeep fill:#3d6b3a,stroke:#1d1a16,color:#efe4c8
  classDef bridgekeeper fill:#2d5a8a,stroke:#1d1a16,color:#efe4c8
  classDef quartermaster fill:#a8322d,stroke:#1d1a16,color:#efe4c8
  classDef conclave fill:#5b3a7a,stroke:#1d1a16,color:#efe4c8
  classDef thresher fill:#b5602a,stroke:#1d1a16,color:#efe4c8
  classDef orderly fill:#b8892f,stroke:#1d1a16,color:#1d1a16
  classDef guild fill:#1d1a16,stroke:#1d1a16,color:#efe4c8
  classDef decide fill:#efe4c8,stroke:#1d1a16,color:#1d1a16
  class GH,API github
  class WATCH,RRG,RPG,PLAN,WORK bopeep
  class PUSH,PRG,PRG2,EV,MG,MM,AMG bridgekeeper
  class SU,JL,ACT quartermaster
  class P0,P1,P2,P3,P4,P5 conclave
  class HV,FG,DO thresher
  class ORDERLY orderly
  class REQ guild
  class RISK,PERS decide
  class BACK github
```


## bopeep's next-step plan

Not every open PR in the org. Discovery is open PRs **you authored** or **were asked to review** (`gh search --author=@me` and `--review-requested=@me`, including team asks).

The plan is deterministic. `classify(Facts) -> Step` in [`bopeep/bin/bopeep`](https://github.com/rymiwe/bopeep/blob/main/bin/bopeep) is an ordered if/else over GitHub facts (draft, checks, review decision, threads, gate verdict, work vs personal). Same facts, same step. No model in the plan path. Call it a priority decision tree, not a formal state machine: there is no separate transition table, only first-matching rule order as the policy.

`bopeep-watch` reruns that plan into `~/.local/state/bopeep/plan.json` when GitHub activity touches those PRs. Acting on steps (merge, start a fix job) is separate and gated.

## Who owns what

| Stage | Owner | Key commands |
| --- | --- | --- |
| Surface | orderly | new-tab board, reads `plan.json` |
| Review-request alert | guild | `bin/work-review-requests-check.sh` |
| Shepherd plan and hooks | bopeep | `bopeep`, `bopeep go`, `bopeep-watch`, `ready-review-gate`, `review-post-gate`, `teammate-review-status` |
| Leave-the-machine gates | bridgekeeper | `push-guard`, `pr-gate`, `post-review-gate`, `evidence-check`, `merge-gate`, `automerge-gate`, `eyes-gate` |
| Seat pick | quartermaster | `seat-usage --route lineup --kind review`, `job-launch` |
| Council | conclave | `conclave.sh` phases 0–5, `gate-review.sh` for personal merge-gate |
| Harvest | thresher | `thresher`, `followup-gate`, `draft-open` |
| Shared config | guild + quartermaster | `roster`, `guild-config`, `guild-exec` |

## Two land paths

**Personal.** A head that is not `pin/*` waits until one finished findings ballot names the pull. `bopeep go` then runs `merge-gate review` (conclave `gate-review.sh`), then `merge-gate merge` when the verdict approves that exact head with `one_way: no` (or an owner ack). A `pin/*` head skips the ballot wait.

**Owner work.** A person already reviewed. `bopeep go --merge-work` or `bopeep automerge` asks `automerge-gate`: clean checks, human approval, `risk:low`, threads clear, `pr-gate`, `eyes-gate`, and a matching TRUE record. Conclave's posted review is a separate path through `post-review-gate`.

## Risk seating (work)

Verified classifier low → one frontier reviewer. Medium or high → two vendors. Missing or stale risk → one ordinary reviewer, never the scored low route. Quartermaster seats; conclave stops if the lineup falls short or the head moves.
