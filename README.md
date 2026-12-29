# AI Orchestra

A multi-agent engineering workflow for Claude Code. `/ai-orchestra:orchestra <requirement>` plans, designs, challenges, implements, builds, tests and independently reviews a change using seven specialized subagents. State, approvals, retries, quality gates and reports are deterministic Python (standard library only), and a guard hook limits what each agent may touch.

- [Works with](#works-with) · [Requirements](#requirements) · [Install](#install) · [Use](#use)
- [How it works](#how-it-works) · [Workflow](#workflow) · [Profiles](#profiles) · [Agents](#agents)
- [Approvals](#approvals) · [Failures and retries](#failures-and-retries) · [Quality gates](#quality-gates)
- [Files it writes](#files-it-writes) · [Configure](#configure) · [Security](#security) · [Develop](#develop)

## Works with

| Tool | Role |
|---|---|
| [AISOC](https://www.npmjs.com/package/@manish8200/aisoc) | Protect: keeps secrets, personal data and protected files out of what AI coding tools send to their model |
| AI Orchestra | Build: runs a change through guarded agents and quality gates |
| [Orchestra Review](https://github.com/manish8200/Orchestra-Review) (alpha) | Review: shows the evidence behind a run before a person approves it |

Each tool works on its own.

## Requirements
- Claude Code 2.1.328 or later (required for manifest network metadata; fail-closed PreToolUse requires 2.1.295+)
- Python 3.10+ on `PATH` as `python3` or `python`, or set `ORCHESTRA_PYTHON` to its full path
- `bash` (on Windows, Git for Windows, which Claude Code already uses)
- git, recommended: the scope gate uses it to catch edits outside the approved paths

## Install
In Claude Code:
```
/plugin install ai-orchestra --marketplace manish8200/ai-orchestra
```
Or in two steps: `/plugin marketplace add manish8200/ai-orchestra`, then `/plugin install ai-orchestra@ai-orchestra`. Restart Claude Code if it asks. To update an existing installation after a new release, use `/plugin marketplace update ai-orchestra` and `/plugin update ai-orchestra@ai-orchestra`, then restart/reload when prompted.

Remove it with `/plugin uninstall ai-orchestra@ai-orchestra`. Nothing outside the plugin folder is changed except `.orchestra/` in projects where you ran a workflow.

## Use
```
/ai-orchestra:orchestra Fix the API timeout in the orders endpoint
/ai-orchestra:orchestra deep Implement field-level encryption
/ai-orchestra:orchestra plan-only Design a scalable notification service
/ai-orchestra:orchestra review-only Review the authentication implementation
/ai-orchestra:orchestra status | resume | cancel | report
```
The first word may pick a profile (`quick`, `standard`, `deep`), a read-only mode (`plan-only`, `review-only`) or a control command (`status`, `resume`, `cancel`, `report`); anything else is the requirement.

Control commands act on the latest workflow in the project and take nothing after them:

| Command | What it does |
|---|---|
| `status` | shows the current stage, tasks and pending approvals, then stops |
| `resume` | continues an interrupted or paused workflow from its last checkpoint |
| `cancel` | stops the workflow and marks it cancelled; code changes already made stay in place |
| `report` | prints the detailed report of what was done, why, how and which gates passed |

To pause a running workflow, ask for it in the chat ("pause the workflow"). Use `resume` to continue later.

The workflow stops for your approval before any code is written. Claude Code asks you to confirm the `approve` command, so keep it in a permission mode that asks (not bypass).

From v0.2.0, an interrupted task is marked unknown; never replay it automatically. `status` shows the current operation IDs and approval scopes. A human may authorize one extra retry using the exact scope, and may separately attest that an unknown operation did not complete with reconciliation evidence. Neither approval grants publish or deployment permissions. Run in a credential-free sandbox for sensitive projects. See [retry policy](skills/orchestra/references/retry-policy.md).

Runtime state lives in `<project>/.orchestra/`. Add it to `.gitignore`.

## How it works
Three layers, each with one job:

| Layer | What it is | Job |
|---|---|---|
| Orchestrator | your main Claude Code session following [`SKILL.md`](skills/orchestra/SKILL.md) | reads the code, classifies the request, writes task contracts, calls the subagents, talks to you |
| Deterministic core | [`orchestra_lib.py`](skills/orchestra/scripts/orchestra_lib.py) behind six small helper scripts | state machine, approvals, task graph, result validation, retry decisions, gates, report |
| Guard | a PreToolUse hook ([`hooks/`](hooks)) | checks every tool call an Orchestra agent makes and denies what is out of bounds |

```mermaid
flowchart LR
    U([You]) -- "/ai-orchestra:orchestra ..." --> O[Orchestrator<br/>main session]
    O -- Agent tool --> A[7 orchestra-* subagents]
    A -- every tool call --> G{Guard hook}
    G -- deny --> A
    G -- no objection --> T[(Project files)]
    O -- helper scripts --> L[Deterministic core]
    L <--> S[(.orchestra/)]
```

The model decides what to do; the core decides whether it is allowed and whether the result counts. The skill only runs when you type it (`disable-model-invocation: true`), and only the orchestrator can start agents.

## Workflow
```mermaid
flowchart TD
    A[1 Discovery<br/>classify, pick profile] --> B[2 Plan<br/>planner]
    B --> D[3 Design<br/>architect, DEEP / PLAN_ONLY]
    D --> E[4 Challenge<br/>challenger, max 2 rounds]
    E --> F[[5 Approval<br/>you confirm the plan]]
    F --> G[6 Implement<br/>developer, inside approved scope]
    G --> H[7 Build and test<br/>executor, real exit codes]
    H --> I[8 Validate<br/>QA + senior reviewer on one snapshot]
    H -- failure --> R[Remediation<br/>targeted fix task]
    I -- findings --> R
    R --> G
    I --> J[9 Final gates<br/>verdict]
    J --> K[10 Report<br/>WHAT / WHY / HOW]
```
Steps without an agent in the chosen profile are skipped.

1. **Discovery**: the orchestrator rates complexity and risk; `init` picks the profile, records which files git already shows as changed, and lists the agents allowed in this run.
2. **Plan**: the planner returns requirements, acceptance criteria, a task breakdown with dependencies, risks and open questions.
3. **Design**: the architect compares alternatives and defines contracts, migration and rollback.
4. **Challenge**: the challenger raises objections with evidence. Each is routed back, and can only be resolved with evidence. An unresolved CRITICAL objection blocks coding.
5. **Approval**: you see what changes, why, how, which files, risks and infrastructure impact. Nothing is written until you say yes and confirm the `approve` prompt.
6. **Implement**: developer tasks run inside the approved write scope, up to 3 at a time; tasks that touch overlapping paths are serialized.
7. **Build and test**: the executor runs the build and test commands and reports each exit code.
8. **Validate**: the working tree is hashed, then QA and the senior reviewer check that same snapshot in parallel. Any later code change fails the snapshot gate.
9. **Final gates**: the core computes the verdict from saved state: SUCCESS, PARTIALLY_COMPLETED, BLOCKED or FAILED. The orchestrator may not claim SUCCESS on its own.
10. **Report**: a 150–250 word WHAT / WHY / HOW summary and the path to the event log.

Every move between steps goes through a state machine that rejects illegal moves; coding cannot start without your recorded approval. [docs/WORKFLOW.md](docs/WORKFLOW.md) walks through each step, the state diagram, the task and result contracts, the guard rules and the retry logic.

## Profiles
Picked from the complexity and risk rating; an override may raise the profile but never lowers high-risk work below DEEP.

| Profile | When | Agents |
|---|---|---|
| QUICK | low complexity and low risk | developer, executor |
| STANDARD | otherwise | planner, developer, executor, QA, senior reviewer |
| DEEP | high complexity or high risk | all seven |
| PLAN_ONLY | `plan-only` | planner, architect, challenger; no code changes |
| REVIEW_ONLY | `review-only` | senior reviewer; no code changes |

## Agents
| Agent | Model | Does | Can write |
|---|---|---|---|
| planner | sonnet | requirements, acceptance criteria, task breakdown | nothing |
| architect | opus | design, contracts, migration and rollback | nothing |
| challenger | opus | evidence-based objections to plans and code | nothing |
| developer | sonnet | implements the approved task | files in the task's scope |
| executor | haiku | runs build and test commands, reports exit codes | nothing |
| qa | sonnet | acceptance checks, edge cases, tests | test files in scope |
| senior-reviewer | opus | final review of the validated snapshot | nothing |

Every agent gets a JSON task contract and must answer with one JSON result. The core rejects a result whose task id, agent name, status, changed files or required fields don't fit the task, and flags text that looks like a prompt injection. A rejected result counts as a failed attempt.

## Approvals
- The plan approval is recorded only by the `approve` helper, which is deliberately not pre-allowed, so Claude Code asks you before it runs.
- The state machine refuses to start coding without it.
- Approving the plan does not cover new dependencies, migrations, infrastructure, production, git commits or pushes; the orchestrator is told to ask for those separately.

## Failures and retries
| Failure | Action |
|---|---|
| timeout, rate limit, 5xx, connection reset | retry the same task after backoff (2 s doubling, max 60 s, ±25% jitter) |
| compile error, failed test, security or review finding | targeted fix task for the developer |
| unclear requirement | back to the planner |
| design or business-logic problem | back to the architect |
| runtime crash | executor diagnoses |
| invalid test | QA |
| guard or policy denial, the same failure twice, 3 regular / 5 reasoning retries after the initial attempt, 3 fix rounds | stop and ask you |
| destructive operation | never retried |

## Quality gates
All must pass for SUCCESS: acceptance criteria met, build and tests passed (executor evidence), no open CRITICAL/HIGH security finding (one closes only after a fix and an independent re-check), reviewer approved, no open CRITICAL/HIGH objection, plan approved, no changed file outside the approved scope (checked with git), and no code change after validation. A failed security, approval, scope or objection gate gives BLOCKED; no finished task gives FAILED; anything else PARTIALLY_COMPLETED. Gates a profile doesn't need are skipped and named in the report. See [quality gates](skills/orchestra/references/quality-gates.md) and [an example report](examples/example-report.md).

## Files it writes
```
<project>/.orchestra/
├── state/<workflow-id>/state.json     # workflow state, tasks, results, approvals, gates
├── state/<workflow-id>/events.jsonl   # one line per event: transitions, task starts and ends, approvals
├── checkpoints/<workflow-id>/         # task statuses and a tree hash per stage
├── context/                           # cached module summaries with content hashes
└── scope.json                         # write scope per role, read by the guard
```
Agents cannot read or write `.orchestra/`. Secrets in requirements, decisions and errors are redacted before saving.

## Configure
Optional. Copy [templates/config.json](templates/config.json) to either:
- `~/.claude/orchestra/config.json`: your defaults, every key may be changed
- `<project>/.claude/orchestra/config.json`: per project. Because it ships with the repository, only `limits`, `retry` and `commands` are read from it, and `restricted_paths` / `denied_commands` can only be added to.

Limits default to an initial attempt plus 3 regular retries (developer/executor/QA) or 5 reasoning retries (planner/architect/challenger/senior reviewer), 2 debate rounds, 3 remediation rounds and 3 concurrent agents. Repeated failures stop earlier. Lower legacy limits are retained; config cannot raise the hard retry maxima.

## Security
The guard blocks, for Orchestra agents only: writes outside the task scope, secrets and agent configuration (`.env*`, keys, `.ssh`, `.git`, `.claude`, `.mcp.json`, ...), paths outside the project, network tools, and a denylist of risky commands. It never grants permission; your normal Claude Code permissions still apply. It is a guard, not a sandbox: read [LIMITATIONS](LIMITATIONS.md) before relying on it, and [SECURITY](SECURITY.md) to report a problem.

## Develop
```bash
python3 -I -m unittest discover -s tests
python3 -I examples/sample_workflow.py
claude plugin validate .
claude --plugin-dir .    # try local changes
```
Docs: [WORKFLOW](docs/WORKFLOW.md), [APPROACH](APPROACH.md), [ARCHITECTURE](ARCHITECTURE.md), [LIMITATIONS](LIMITATIONS.md), [CHANGELOG](CHANGELOG.md), [example report](examples/example-report.md).

## License
Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
