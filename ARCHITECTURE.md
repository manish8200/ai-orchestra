# Architecture

```
user ── /orchestra ──> main session (skill) ──Agent──> orchestra-{planner,architect,challenger,developer,executor,qa,senior-reviewer}
                          │                                   │ PreToolUse hook: guard.py
                          └── Bash ──> workflow-state | validate-result | retry-controller | report-generator | context-manager
                                              │
                                              └── <project>/.orchestra/{state,checkpoints,context,scope.json}
```
Modules (`skill/orchestra/scripts/orchestra_lib.py`): state machine and `Workflow` (tasks, dependency graph, scope-aware ready set, approvals, objections, checkpoints, resume), `validate_task/result`, retry (`classify_failure`, `decide_retry`, `remediation_task`, `backoff`), `evaluate_gates`, profiles, `ContextStore`, `guard_decision`, `report`. `orchestra_cli.py` exposes them; the five executables are thin wrappers. Data contracts: `schemas/`.

Agent boundaries: planner, architect, challenger read only; reviewer read plus read-only git; executor runs commands, no edits; developer edits inside `.orchestra/scope.json`; QA edits test files only.

Compatibility matrix (verified against docs on 2026-12-21; the installed CLI version could not be read)

| Capability | Status |
|---|---|
| Skill, subagents, tool allow-lists, maxTurns, per-agent model, frontmatter hooks | Native |
| Parallel subagents, worktree isolation | Native |
| State machine, retries, gates, validation, context hashing, reports | Supporting scripts |
| Hook enforcement of scope and commands | Native hook + script |
| Continuous background QA monitoring | Unavailable; QA reads the event log at checkpoints |
| Per-agent token and cost telemetry | Not documented for subagent results; recorded as null, never invented |
| AISOC hooks | Installed binary present, hooks not enabled; user's choice |
