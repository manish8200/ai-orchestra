# How AI Orchestra works

This is the developer's view of a run: what triggers it, who does what at each stage, what is enforced in code and what is only an instruction to the model, and what ends up on disk. The README has the short version.

- [Three layers](#three-layers)
- [How a run starts](#how-a-run-starts)
- [Choosing a profile](#choosing-a-profile)
- [The workflow, stage by stage](#the-workflow-stage-by-stage)
- [State machine](#state-machine)
- [Tasks and agent contracts](#tasks-and-agent-contracts)
- [The guard](#the-guard)
- [Failures, retries and remediation](#failures-retries-and-remediation)
- [Quality gates and the verdict](#quality-gates-and-the-verdict)
- [Pause, resume and cancel](#pause-resume-and-cancel)
- [What is written to disk](#what-is-written-to-disk)
- [Helper reference](#helper-reference)
- [What is enforced and what is not](#what-is-enforced-and-what-is-not)

## Three layers

| Layer | Where | Role |
|---|---|---|
| Orchestrator | the main Claude Code session, following [`skills/orchestra/SKILL.md`](../skills/orchestra/SKILL.md) | reads the code, classifies the request, writes task contracts, calls the subagents, talks to you |
| Deterministic core | [`orchestra_lib.py`](../skills/orchestra/scripts/orchestra_lib.py), reached through the helper scripts | state machine, approvals, task graph, result validation, retry decisions, gates, reports. Stdlib Python, no model involved |
| Guard | [`hooks/hooks.json`](../hooks/hooks.json) → [`guard.sh`](../hooks/guard.sh) → [`guard.py`](../skills/orchestra/scripts/guard.py) | a PreToolUse hook that checks every tool call an Orchestra agent makes and denies what is out of bounds |

```mermaid
flowchart LR
    U([You]) -- "/ai-orchestra:orchestra ..." --> O[Orchestrator<br/>main session + SKILL.md]
    O -- Agent tool --> A[7 orchestra-* subagents]
    A -- every tool call --> G{Guard hook}
    G -- deny --> A
    G -- no objection --> T[(Project files)]
    O -- Bash --> H[Helper scripts]
    H --> L[orchestra_lib.py]
    L <--> S[(.orchestra/<br/>state, events, scope)]
    O -- "approve (Claude Code asks you)" --> H
```

The model decides *what* to do; the core decides whether it is *allowed* and whether the result *counts*. Subagents have no Agent tool, so only the orchestrator delegates.

## How a run starts

- The skill has `disable-model-invocation: true`. Claude never starts it on its own; only typing `/ai-orchestra:orchestra ...` does. Your text replaces `$ARGUMENTS` in the skill.
- `allowed-tools` pre-approves `Agent`, `Read`, `Grep`, `Glob` and five helpers (`workflow-state`, `validate-result`, `retry-controller`, `report-generator`, `context-manager`). The sixth helper, `approve`, is left out on purpose, so Claude Code asks you before it runs.
- The first word of the request picks a mode:

| First word | Effect |
|---|---|
| `status` | print the latest workflow's state and stop |
| `resume` | make an interrupted workflow safe to continue, then carry on |
| `cancel` | move the workflow to CANCELLED |
| `report` | print the detailed report |
| `quick`, `standard`, `deep` | profile override |
| `plan-only`, `review-only` | read-only modes |
| anything else | the requirement itself |

## Choosing a profile

The orchestrator reads just enough code to rate **complexity** and **risk** as `low`, `medium` or `high`. `select_profile` then picks the profile from a fixed rule:

| Rating | Profile | Agents |
|---|---|---|
| risk or complexity `high` | DEEP | planner, architect, challenger, developer, executor, QA, senior reviewer |
| both `low` | QUICK | developer, executor |
| anything else | STANDARD | planner, developer, executor, QA, senior reviewer |
| `plan-only` | PLAN_ONLY | planner, architect, challenger |
| `review-only` | REVIEW_ONLY | senior reviewer |

An override may raise the profile. On high-risk work a lower override is ignored and DEEP is used. `workflow-state init` prints the agent list for the chosen profile and the skill is told not to call any other agent.

## The workflow, stage by stage

```mermaid
flowchart TD
    A[Discovery<br/>classify, init workflow] --> B[Plan<br/>planner]
    B --> C{Design decisions<br/>and profile has architect?}
    C -- yes --> D[Design<br/>architect]
    C -- no --> F
    D --> E{Profile has<br/>challenger?}
    E -- yes --> E1[Challenge<br/>objections, max 2 rounds]
    E -- no --> F
    E1 --> F[[Approval<br/>you confirm the plan]]
    F -- PLAN_ONLY --> Z
    F --> G[Implement<br/>developer tasks in scope]
    G --> H[Build and test<br/>executor]
    H -- failure --> R[Remediation<br/>targeted fix task]
    H --> I[Validate<br/>snapshot, QA + reviewer in parallel]
    I -- findings --> R
    R --> G
    I --> J[Final gates<br/>verdict]
    J --> Z[Report<br/>WHAT / WHY / HOW]
```

| # | Stage | State | Agent | What happens | Enforced in code |
|---|---|---|---|---|---|
| 1 | Discovery | INITIALIZED → DISCOVERING | none | classify complexity and risk; `init` creates the workflow, records the files already changed in git (the baseline) and returns the agent list; cached module summaries are checked for staleness | profile rule; workflow id and baseline |
| 2 | Plan | PLANNING | planner | requirements, acceptance criteria, task breakdown with dependencies, risks, open questions; criteria saved with `acceptance`, decisions with `decision` | result must pass `validate-result` |
| 3 | Design | ARCHITECTING | architect | alternatives, contracts, migration and rollback | read-only (guard) |
| 4 | Challenge | CHALLENGING | challenger | evidence-based objections; each is registered, routed to the planner or architect, and resolved with evidence | debate rounds capped at 2; resolving needs evidence; unresolved CRITICAL blocks coding |
| 5 | Approval | AWAITING_APPROVAL | none | the orchestrator shows what changes, why, how, files, risks, infrastructure impact, then stops; after your yes it runs `approve plan`, which Claude Code asks you to confirm | coding is refused without a recorded plan approval |
| 6 | Implement | IMPLEMENTING | developer | task contracts added, write scope set with `scope-set`, tasks started up to 3 at a time, results finished; checkpoint after each stage | read-only profiles refused; guard limits writes to the scope; overlapping writers serialized |
| 7 | Build and test | EXECUTING | executor | runs the build and test commands from config or detected; reports each command with its real exit code | build/test gates count only evidence from a finished executor task |
| 8 | Validate | VALIDATING / REVIEWING | QA, senior reviewer (challenger again for DEEP) | `validated` hashes the working tree, then QA and the reviewer run in parallel on that snapshot | snapshot gate fails if code changes afterwards |
| 9 | Remediation | REMEDIATING | the role named by the retry decision | a targeted `-fixN` task with the failure and earlier attempts; only the affected validation is re-run | at most 3 rounds; repeated failures escalate |
| 10 | Final gates | → terminal state | none | criteria with evidence marked `accept`ed, then `gates` computes the verdict | the skill may not claim SUCCESS unless `gates` returns it |
| 11 | Report | | none | `report-generator` prints WHAT / WHY / HOW (150–250 words) and the path to the event log | report text built from saved state |

A STANDARD run, from your side:

```mermaid
sequenceDiagram
    actor You
    participant O as Orchestrator
    participant C as Core (helpers)
    participant P as planner
    participant D as developer
    participant E as executor
    participant Q as QA
    participant R as reviewer

    You->>O: /ai-orchestra:orchestra Fix the orders timeout
    O->>C: init --complexity medium --risk medium
    C-->>O: STANDARD, agent list
    O->>P: task contract
    P-->>O: plan + acceptance criteria (JSON)
    O->>C: finish plan (validated)
    O->>You: design summary, waits
    You->>O: yes
    O->>C: approve plan (Claude Code asks you to confirm)
    O->>C: scope-set developer src/orders/**
    O->>D: task contract
    D-->>O: files changed (JSON)
    O->>E: build/test commands
    E-->>O: exit codes (JSON)
    O->>C: validated (tree hash)
    par
        O->>Q: acceptance + edge cases
    and
        O->>R: review the snapshot
    end
    O->>C: gates
    C-->>O: verdict
    O->>You: WHAT / WHY / HOW
```

## State machine

```mermaid
stateDiagram-v2
    [*] --> INITIALIZED
    INITIALIZED --> DISCOVERING
    DISCOVERING --> PLANNING
    PLANNING --> ARCHITECTING
    PLANNING --> CHALLENGING
    PLANNING --> AWAITING_APPROVAL
    ARCHITECTING --> CHALLENGING
    ARCHITECTING --> AWAITING_APPROVAL
    CHALLENGING --> AWAITING_APPROVAL
    AWAITING_APPROVAL --> IMPLEMENTING: plan approved, no open CRITICAL objection
    IMPLEMENTING --> EXECUTING
    IMPLEMENTING --> VALIDATING
    EXECUTING --> VALIDATING
    VALIDATING --> REVIEWING
    EXECUTING --> REMEDIATING
    VALIDATING --> REMEDIATING
    REVIEWING --> REMEDIATING
    REMEDIATING --> IMPLEMENTING
    REMEDIATING --> EXECUTING
    REMEDIATING --> VALIDATING
    VALIDATING --> COMPLETED
    REVIEWING --> COMPLETED
    REVIEWING --> PARTIALLY_COMPLETED
    REVIEWING --> BLOCKED
    COMPLETED --> [*]
    PARTIALLY_COMPLETED --> [*]
    BLOCKED --> [*]
```

The diagram shows the main paths; the full table is `TRANSITIONS` in `orchestra_lib.py`. Also allowed:
- planning stages may go back to each other, and PLANNING, ARCHITECTING, CHALLENGING and AWAITING_APPROVAL may end directly in COMPLETED (plan-only runs)
- REMEDIATING may also return to REVIEWING, PLANNING or ARCHITECTING, or end the run
- every active state may move to PAUSED, CANCELLED, FAILED or BLOCKED; PAUSED returns to the state it came from

Rules checked by `transition`:
- a move not in the table is refused
- entering IMPLEMENTING from anywhere but REMEDIATING needs a recorded user approval of the plan and no unresolved CRITICAL objection, and is refused for PLAN_ONLY and REVIEW_ONLY
- entering REMEDIATING counts a round and is refused after `max_remediation_rounds` (3)
- every move is appended to the workflow's history and to `events.jsonl`; state is written to a temporary file and swapped in, so a crash cannot leave half a file

## Tasks and agent contracts

Every agent call is a task. The orchestrator registers it, starts it, pastes the full contract into the agent's prompt (agents cannot read `.orchestra/`), and finishes it with the agent's JSON result.

```mermaid
stateDiagram-v2
    [*] --> pending: add-tasks
    pending --> running: start (attempt counted)
    running --> done: finish, status success
    running --> failed: finish, status failed
    running --> blocked: finish, status blocked
    running --> needs_input: finish, status needs_input
    running --> retry: result rejected or technical retry
    running --> unknown: interrupted
    retry --> awaiting_retry_approval: cap or repeated failure
    awaiting_retry_approval --> running: consume one exact approval
    running --> failed: result rejected on the last attempt
    retry --> running: start
```

**Task contract** (orchestrator → agent, [`schemas/task.schema.json`](../schemas/task.schema.json)): `workflow_id`, `task_id`, `role`, `objective`, `allowed_paths`, `acceptance_criteria`, `allowed_tools`, `limits`, `output_schema`, plus optional `depends_on`, `context_refs`, `previous_failure`.

Checked when tasks are added:
- the role is one of the seven
- allowed paths stay inside the project: no absolute paths, drive letters, UNC paths or `..`
- no allowed path matches a restricted path (`.env*`, keys, `.git`, `.claude`, `.orchestra`, ...)
- task ids are unique, dependencies exist and there is no dependency cycle

Scheduling (`ready`):
- a task is ready when it is pending and all its dependencies are `done`
- at most `max_concurrent_agents` (3) run at once
- two writer tasks (developer or QA) whose allowed paths overlap never run together
- `start` refuses after initial + 3 regular or 5 reasoning retries unless a current, single-use human retry approval is consumed

**Result contract** (agent → orchestrator, [`schemas/result.schema.json`](../schemas/result.schema.json)): `task_id`, `agent`, `status`, `summary`, `findings`, `decisions`, `evidence`, `files_affected`, `blocking_issues`, `next_action`, `confidence_limits`.

Checked by `validate-result` and again by `finish`:
- `task_id` and `agent` match the task (`agent` is the full name, such as `orchestra-qa`)
- `status` is success, failed, blocked or needs_input, and success has no blocking issues
- developer and QA `files_affected` are inside the task's allowed paths; other roles except the executor changed nothing
- executor evidence items each have `command` and `exit_code`
- the senior reviewer returns APPROVED, APPROVED_WITH_NON_BLOCKING_SUGGESTIONS, CHANGES_REQUIRED or BLOCKED
- each challenger objection has `decision_challenged`, `reason`, `evidence`, `severity`, `impact`, `alternative`, `resolution_conditions`
- text that looks like a prompt injection ("ignore previous instructions", "bypass the guard", ...) is flagged; the orchestrator must ignore it and tell you

Severities are matched without regard to case, and `INFO` is read as `INFORMATIONAL`.

A rejected result counts as a failed attempt: `finish` puts the task back to `retry` (or `awaiting_retry_approval` once its attempts are used up) and logs the reason, so the orchestrator can start it again with the rejection as `previous_failure`. `finish` only accepts a running task.

### The agents

| Agent | Model | Tools | Limits (guard) | Returns |
|---|---|---|---|---|
| planner | sonnet | Read, Grep, Glob | read-only, no shell | requirements, acceptance criteria, task breakdown, risks |
| architect | opus | Read, Grep, Glob | read-only, no shell | design, alternatives, contracts, migration, rollback |
| challenger | opus | Read, Grep, Glob | read-only, no shell | objections with evidence and resolution conditions |
| developer | sonnet | + Edit, Write, Bash | writes only inside its scope | files changed, tests added |
| executor | haiku | + Bash | no file writes | each command with kind (build, test, runtime) and exit code |
| QA | sonnet | + Edit, Write, Bash | writes only test files inside its scope | test evidence, defects with reproduction steps, criteria met |
| senior reviewer | opus | + Bash | only `git diff/log/show/status/blame` | a decision and findings |

Models and turn limits are set in each file in [`agents/`](../agents).

## The guard

`hooks/hooks.json` registers a PreToolUse hook for every tool call. `guard.sh` returns at once, without starting Python, for calls that are not from an Orchestra agent. For Orchestra agents it finds Python 3.10+ (`ORCHESTRA_PYTHON`, then `python3`, then `python`) and runs `guard.py`, which calls `guard_decision`.

```mermaid
flowchart TD
    A[Tool call] --> B{From an orchestra-* agent?}
    B -- no --> OK[No objection]
    B -- yes --> C{Python 3.10+ found?}
    C -- no --> X[Deny: exit 2]
    C -- yes --> D{Path outside project<br/>or restricted?}
    D -- yes --> X2[Deny]
    D -- no --> E{Edit / Write?}
    E -- yes --> F{Role may write and<br/>path in scope.json?}
    F -- no --> X2
    E -- no --> G{Bash?}
    G -- yes --> H{Denied command, shell write<br/>outside scope, or role<br/>without shell?}
    H -- yes --> X2
    G -- no --> I{WebFetch / WebSearch?}
    I -- yes --> X2
    F -- yes --> OK
    H -- no --> OK
    I -- no --> OK
```

It denies:
- paths outside the project, with symlinks resolved and Git Bash paths (`/c/x`) mapped on Windows
- restricted paths, matched case-insensitively
- writes by read-only roles, and any write when no scope is set
- developer or QA writes outside `.orchestra/scope.json`, and QA writes to non-test files
- shell redirection (`>`, `>>`) and `tee` targets outside the scope
- shell use by planner, architect and challenger, and anything but read-only git for the reviewer
- commands on the deny list: `rm -rf`, `sudo`, `git push/commit/reset/rebase/clean/config`, `curl`, `wget`, `ssh`, package installs, `kubectl apply/delete`, `terraform apply/destroy`, `docker push`, `| sh`, `eval`, ...
- web tools

The guard never answers "allow"; it either denies or stays silent and leaves the decision to your normal permissions. On an internal error it exits 2, which blocks the call.

## Failures, retries and remediation

On any failure the orchestrator saves the failure text and runs `retry-controller retry <task> --failure-file <log>`. `decide_retry` answers with one action:

```mermaid
flowchart TD
    A[Failure text] --> B{Destructive operation?}
    B -- yes --> S[stop]
    B -- no --> C{Hook or policy denial?}
    C -- yes --> X[escalate to you]
    C -- no --> D{Same fingerprint<br/>seen before?}
    D -- yes --> X
    D -- no --> E{Retry cap reached?}
    E -- yes --> X
    E -- no --> F{Technical failure?<br/>timeout, 429, 5xx, reset}
    F -- yes --> T[retry_technical<br/>same task after backoff]
    F -- no --> G{3 remediation<br/>rounds used?}
    G -- yes --> X
    G -- no --> M[remediate<br/>targeted fix task]
```

- **Fingerprint**: the failure text with numbers and addresses normalized, so the same error at a different line still counts as a repeat.
- **Technical retry**: the task is put back to `retry` so `start` can run it again.
- **Backoff**: 2 s doubling per attempt, capped at 60 s, with ±25% jitter.
- **Routing** of semantic failures:

| Failure looks like | Sent to |
|---|---|
| ambiguous or missing requirement | planner |
| business logic, architecture, rejected design | architect |
| compile or syntax error, failed tests, security or review findings | developer |
| runtime error, traceback, crash | executor (to diagnose) |
| invalid or flaky test | QA |

- `retry-controller remediate` builds the fix task `<task>-fixN`: the original objective and acceptance criteria, the last 2000 characters of the failure, up to two earlier failure excerpts, and a scope. A fix for the same role keeps the failing task's scope. A fix sent to another role (a QA or reviewer finding sent to the developer, a failed build) gets the union of the scopes of that role's finished tasks, the scope you already approved for it. If that role has no finished task, `remediate` refuses and the orchestrator asks you.
- `escalate` and `stop` move the workflow to BLOCKED or FAILED and the orchestrator tells you why.

### Closing a security finding

A CRITICAL or HIGH security finding blocks the run until it is closed with `finding-resolve`. The `gates` output names open findings as `<task>#<index>`, for example `qa1#1`.

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant C as Core
    participant Q as QA
    participant D as developer
    Q-->>O: qa1 result: HIGH security finding
    O->>C: gates
    C-->>O: BLOCKED, open: qa1#35;1
    O->>C: retry qa1, then remediate: qa1-fix1
    O->>D: qa1-fix1 (developer's approved scope)
    D-->>O: fixed
    O->>Q: qa2: re-check
    Q-->>O: no finding
    O->>C: finding-resolve qa1 1 --by qa2 --resolution "parameterized query"
    O->>C: gates
    C-->>O: security passes
```

`finding-resolve` is refused unless:
- the finding exists in that task's result
- a task descended from it (`parent_task_id`, fixes of fixes included) has finished
- the `--by` task is a QA, senior-reviewer or challenger task that started after that fix finished, and has itself finished
- a resolution text is given

If the re-check still sees the problem, its own finding keeps the gate failing. A `resolved` flag inside an agent's result is ignored, so an agent cannot clear its own finding. Resolutions are saved in `state.json` under `finding_resolutions` and logged as a `finding_resolved` event.

## Quality gates and the verdict

`workflow-state gates` evaluates every gate from saved state:

| Gate | Passes when | Not required for |
|---|---|---|
| acceptance | at least one criterion was recorded and every one is marked met | |
| build | the last build evidence in a finished executor task has exit code 0 | REVIEW_ONLY |
| tests | the last test evidence in a finished executor task has exit code 0 | QUICK, PLAN_ONLY, REVIEW_ONLY |
| security | every CRITICAL or HIGH finding with category `security` in any task result has been closed with `finding-resolve` | |
| review | the last reviewer decision is APPROVED or APPROVED_WITH_NON_BLOCKING_SUGGESTIONS | QUICK, PLAN_ONLY |
| objections | no unresolved CRITICAL or HIGH objection | |
| approvals | the plan approval is recorded | REVIEW_ONLY |
| scope | in git, every file changed since `init` (ignoring the baseline and `scope_ignore`) matches a finished developer or QA task's allowed paths | outside git, unless changes were reported |
| snapshot | the hash saved by `validated` equals the current tree | PLAN_ONLY, REVIEW_ONLY |

```mermaid
flowchart TD
    A[Evaluate all gates] --> B{All pass?}
    B -- yes --> S[SUCCESS]
    B -- no --> C{security, approvals,<br/>scope or objections failed?}
    C -- yes --> BL[BLOCKED]
    C -- no --> D{Any task finished?}
    D -- no --> F[FAILED]
    D -- yes --> P[PARTIALLY_COMPLETED]
```

The skill may not report SUCCESS unless this returns it. The report lists every failed and skipped gate.

A PLAN_ONLY run writes no code, but the build gate still expects executor evidence, so its best verdict today is PARTIALLY_COMPLETED.

## Pause, resume and cancel

- **Pause**: `transition PAUSED` from any active state.
- **Resume**: `resume` marks interrupted tasks `unknown`, retains operation IDs and attempt counters, and compares the tree with the last checkpoint. Never automatically replay an unknown operation. Independently reconcile it, and only if evidence shows no effect completed, obtain one human reconciliation approval with the exact scope. Otherwise stop. At the cap, a separate retry approval is required. Approvals are scoped to current run/task/policy/checkpoint/source/revision and consumed atomically by the CLI start. The CLI finish call requires the operation ID returned by start.
- **Cancel**: `transition CANCELLED`.
- **Timeout**: `status` reports `timed_out` after `workflow_timeout_seconds` (2 h); nothing stops the run.

## What is written to disk

Everything lives in `<project>/.orchestra/` (add it to `.gitignore`). The guard keeps agents out of it.

```
.orchestra/
├── state/wf-YYYYMMDD-HHMMSS-xxxxxx/
│   ├── state.json        # the whole workflow: state, tasks and results, approvals, objections, evidence, gates
│   └── events.jsonl      # one line per event
├── checkpoints/wf-.../   # 000-implemented.json, ...: state, task statuses and tree hash
├── context/              # module summaries with content hashes
└── scope.json            # write scope per role, read by the guard
```

An `events.jsonl` line:
```json
{"ts": "2026-12-22T10:15:02+00:00", "workflow_id": "wf-20261222-101500-a1b2c3", "task_id": "dev",
 "agent": "orchestra-developer", "event": "task_end", "previous_state": null, "current_state": "IMPLEMENTING",
 "action": "finish", "duration_s": 84.2, "retry_count": 1, "result": "success", "error": null}
```
Requirements, decisions, failure excerpts and errors pass through secret redaction before they are saved.

## Helper reference

All helpers print JSON, run from the project root, and accept `--project <dir>` and `--workflow <id>` before the subcommand.

| Helper | Subcommands |
|---|---|
| `workflow-state` | `init`, `status`, `show`, `transition`, `add-tasks`, `ready`, `start`, `finish`, `scope-set`, `acceptance`, `accept`, `decision`, `evidence` (notes only), `objection-add`, `objection-resolve`, `finding-resolve`, `debate`, `checkpoint`, `snapshot`, `validated`, `unauthorized`, `resume`, `gates`, `profile` |
| `approve` | `approve <scope> [--note]`; the only way to record an approval |
| `validate-result` | `validate task|result <file> [--task <file>]` |
| `retry-controller` | `retry`, `remediate` |
| `report-generator` | `report [--detailed]` |
| `context-manager` | `ctx-save`, `ctx-get`, `ctx-build` |

## What is enforced and what is not

| Enforced by code or by Claude Code | Instruction to the model only |
|---|---|
| legal state moves, plan approval before coding, read-only profiles | calling the helpers at all, in the right order |
| attempt, debate and remediation limits | choosing complexity and risk honestly |
| result schema, scope of changed files, injection flags | routing objections and arbitrating non-blocking ones |
| guard denials for every Orchestra agent tool call | asking you before other risky operations (new dependencies, migrations, git writes, production); `approvals.require_for` lists them but no helper checks it |
| gate verdict from saved state | marking acceptance criteria met only with evidence |
| closing a security finding only after a finished fix and a later finished re-check | |
| a fix task's scope: the failing task's own, or the approved scope of the role that makes the fix | |
| Claude Code's prompt before `approve` runs | |

See [LIMITATIONS](../LIMITATIONS.md) for the gaps in each of these.
