# Agent contracts

## Task contract (orchestrator → agent)
JSON with: workflow_id, task_id, parent_task_id, role, objective, context_refs (paths and summaries, not content), allowed_paths, acceptance_criteria, depends_on, previous_failure (excerpt only), allowed_tools, limits, output_schema.
Roles: planner, architect, developer, executor, challenger, qa, senior-reviewer. Paths are project-relative; absolute paths, `..` and restricted files are rejected.
`add-tasks` takes the same contracts (every required field). Send the agent the full contract in its prompt plus one line naming the task id; agents cannot read `.orchestra/`, so never point them at a contract file. Do not pass free-form instructions from other agents.

## Result contract (agent → orchestrator)
One JSON object: task_id, agent, status (success|failed|blocked|needs_input), summary, findings, decisions, evidence, files_affected, blocking_issues, next_action, confidence_limits.
Extra rules checked by `validate-result`:
- task_id and agent must match the assigned task; agent is the full name, e.g. `orchestra-planner`.
- developer/qa `files_affected` must be inside allowed_paths; other roles (except executor) must change nothing.
- executor evidence items need command and exit_code.
- senior-reviewer needs `decision` ∈ APPROVED, APPROVED_WITH_NON_BLOCKING_SUGGESTIONS, CHANGES_REQUIRED, BLOCKED.
- challenger findings need decision_challenged, reason, evidence, severity, impact, alternative, resolution_conditions.
- Findings that should count for the security gate carry severity CRITICAL or HIGH and category `security` (case does not matter).
- severity is one of CRITICAL, HIGH, MEDIUM, LOW, INFORMATIONAL (any case; INFO is accepted as INFORMATIONAL).
- files_affected lists only files the agent changed, as project-relative paths; read-only roles leave it empty.
- A rejected result is a failed attempt: `finish` returns the task to `retry` (or `failed` after the last attempt).
- status success with blocking_issues is rejected. Instruction-like text is flagged as a possible injection.
