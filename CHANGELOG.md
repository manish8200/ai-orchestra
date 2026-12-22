# Changelog

## 0.1.0 (unreleased)

First public release, packaged as a Claude Code plugin with its own marketplace.

- Seven subagents (planner, architect, challenger, developer, executor, QA, senior reviewer) coordinated by the `orchestra` skill, with deterministic state, retries, quality gates, context summaries and reports.
- Guard as a plugin PreToolUse hook: acts only on Orchestra agents, finds Python 3.10+ itself, fails closed when it cannot run.
- Approvals are recorded only by the `approve` helper, which Claude Code asks the user to confirm.
- Build and test gates count only evidence from a finished executor task.
- A repository's config may tune limits, retry and commands and add protections; it cannot remove any.
- `.git`, `.claude` and `.mcp.json` are restricted; restricted paths match case-insensitively; `*` in a scope no longer crosses directories.
- Security findings can be closed with `workflow-state finding-resolve`, only after a finished fix task and a later finished QA, reviewer or challenger re-check; agents can no longer clear a finding by setting `resolved` in their own result.
- A fix task sent to another role (for example a QA security finding sent to the developer) gets the scope already approved for that role instead of the failing task's scope; with no such scope, `remediate` refuses.
- Documentation: workflow walkthrough in the README and a detailed [docs/WORKFLOW.md](docs/WORKFLOW.md).
- Windows support: Git Bash and backslash paths, UTF-8 hook input, LF line endings.
