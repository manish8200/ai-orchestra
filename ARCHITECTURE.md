# Architecture

```
user ── /ai-orchestra:orchestra ──> main session (skill) ──Agent──> ai-orchestra:orchestra-{planner,architect,challenger,developer,executor,qa,senior-reviewer}
                                       │                                        │
                                       │                    plugin PreToolUse hook: hooks/guard.sh ──> guard.py (orchestra agents only)
                                       └── Bash ──> workflow-state | validate-result | retry-controller | report-generator | context-manager
                                       └── Bash (asks the user) ──> approve
                                                         │
                                                         └── <project>/.orchestra/{state,checkpoints,context,scope.json}
```
Modules (`skills/orchestra/scripts/orchestra_lib.py`): state machine and `Workflow` (tasks, dependency graph, scope-aware ready set, approvals, objections, checkpoints, resume), `validate_task/result`, retry (`classify_failure`, `decide_retry`, `remediation_task`, `backoff`), `evaluate_gates`, profiles, `ContextStore`, `guard_decision`, `report`. `orchestra_cli.py` exposes them; the six helpers are bash wrappers that find Python 3.10+ (`_python.sh`) and fix which subcommands they may run. Data contracts: `schemas/`.

Agent boundaries: planner, architect, challenger read only; reviewer read plus read-only git; executor runs commands, no edits; developer edits inside `.orchestra/scope.json`; QA edits test files only.

Compatibility matrix (checked against the Claude Code docs and `claude plugin validate` 2.1.354 on 2026-12-22)

| Capability | Status |
|---|---|
| Plugin skill, subagents, tool allow-lists, maxTurns, per-agent model | Native |
| Plugin hooks firing inside subagents with `agent_type` | Native |
| Hooks in plugin agent frontmatter | Ignored by Claude Code; the guard is a plugin-level hook instead |
| Parallel subagents, worktree isolation | Native |
| State machine, retries, gates, validation, context hashing, reports | Supporting scripts |
| Hook enforcement of scope and commands | Native hook + script |
| Continuous background QA monitoring | Unavailable; QA reads the event log at checkpoints |
| Per-agent token and cost telemetry | Not documented for subagent results; recorded as null, never invented |
| Other hooks the user has installed | Independent; never changed |
