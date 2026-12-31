# Changelog

## 0.2.2

- The guard no longer reads `=>` or `>` inside a quoted `node -e` script as a shell write, which blocked read-only checks in JavaScript projects. Redirects outside the script are still checked.

## 0.2.1

- Restore the Claude Code guard adapter and tool-neutral shared rule evaluator, retaining role, scope, halted-workflow, retry/recovery and network restrictions.
- Reject malformed known-agent tool requests and retain fail-closed behavior.
- Add adapter, core and real hook-launcher regression coverage.

## 0.2.0

- Durable regular/reasoning retry ceilings; exact one-attempt retry approvals, serialized CLI mutations and operation IDs.
- Unknown interrupted outcomes halt until explicit human reconciliation.
- CLI finish requires the operation ID returned by start to reject stale results.
- Fail-closed PreToolUse hook setting (requires Claude Code 2.1.295+); halted tasks and invalid executor/reviewer evidence cannot yield a successful gate. Evidence is attributed to the actual task and current operation, not an agent-supplied ID.
- Local tests cover deterministic helpers and hook launchers; live Claude behavior and OS-level isolation remain unverified.

## 0.1.2 (2026-12-28)

- Plugin description rewritten to match the directory summary.

## 0.1.1 (2026-12-23)

- Plugin icon at `.claude-plugin/icon.png` for the plugin directory listing.

## 0.1.0 (2026-12-23)

First public release, packaged as a Claude Code plugin with its own marketplace.

- Seven subagents (planner, architect, challenger, developer, executor, QA, senior reviewer) coordinated by the `orchestra` skill, with deterministic state, retries, quality gates, context summaries and reports.
- Guard as a plugin PreToolUse hook: acts only on Orchestra agents, finds Python 3.10+ itself, fails closed when it cannot run.
- Approvals are recorded only by the `approve` helper, which Claude Code asks the user to confirm.
- Build and test gates count only evidence from a finished executor task.
- A repository's config may tune limits, retry and commands and add protections; it cannot remove any.
- `.git`, `.claude` and `.mcp.json` are restricted; restricted paths match case-insensitively; `*` in a scope no longer crosses directories.
- Security findings can be closed with `workflow-state finding-resolve`, only after a finished fix task and a later finished QA, reviewer or challenger re-check; agents can no longer clear a finding by setting `resolved` in their own result.
- A fix task sent to another role (for example a QA security finding sent to the developer) gets the scope already approved for that role instead of the failing task's scope; with no such scope, `remediate` refuses.
- A rejected agent result now counts as a failed attempt and returns the task to `retry`, and a technical retry does the same; before, the task stayed `running` and could not be started again.
- Finding severities are matched without regard to case and accept `INFO`, which the QA and reviewer prompts use.
- Agent prompts say `files_affected` lists only changed files, as project-relative paths.
- The report lists the executor's build and test evidence, the same evidence the gates use, instead of the last four runs from any agent.
- Documentation: workflow walkthrough in the README and a detailed [docs/WORKFLOW.md](docs/WORKFLOW.md).
- Windows support: Git Bash and backslash paths, UTF-8 hook input, LF line endings.
