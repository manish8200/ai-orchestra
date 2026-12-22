# Workflow and states

States: INITIALIZED, DISCOVERING, PLANNING, ARCHITECTING, CHALLENGING, AWAITING_APPROVAL, IMPLEMENTING, EXECUTING, VALIDATING, REVIEWING, REMEDIATING, PAUSED, COMPLETED, PARTIALLY_COMPLETED, BLOCKED, FAILED, CANCELLED.
Terminal: COMPLETED, PARTIALLY_COMPLETED, BLOCKED, FAILED, CANCELLED. Every active state may move to PAUSED, CANCELLED, FAILED or BLOCKED. The legal transitions are in `orchestra_lib.TRANSITIONS`; the tool rejects anything else.

Enforced in code, not in prose:
- IMPLEMENTING (from anywhere but REMEDIATING) needs a recorded user approval of the plan and no unresolved CRITICAL objection, and is refused for REVIEW_ONLY / PLAN_ONLY.
- REMEDIATING is refused after the remediation limit.
- Debate rounds and task attempts are capped.
- State is saved atomically after each change; events are appended to `events.jsonl`; checkpoints store a content hash of the working tree.

Profiles: QUICK (developer, executor), STANDARD (planner, developer, executor, qa, senior-reviewer; add architect/challenger when design choices exist), DEEP (all seven), REVIEW_ONLY (senior-reviewer), PLAN_ONLY (planner, architect, challenger).
