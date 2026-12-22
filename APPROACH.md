# Approach

Goal: real specialized subagents coordinated by a deterministic core, native Claude Code features first.

Decisions
- **Orchestrator = the main session running the `orchestra` skill.** Docs confirm subagents can nest (3 levels by default), but a single coordinator keeps authority, approvals and state in one place, and child agents have no Agent tool.
- **Deterministic helpers for everything that must not depend on a model:** state transitions, approvals, attempt/debate/remediation limits, schema validation, retry classification and backoff, failure fingerprinting, gate evaluation, snapshot hashing, report text.
- **Enforcement by hooks, not prose:** the plugin registers one PreToolUse guard. It returns at once for other agents and fails closed for Orchestra agents (scope, restricted paths, denied commands, network). Plugin agents cannot carry their own hooks.
- **Approvals need the user:** the `approve` helper is the only way to record one and is left out of the skill's pre-allowed tools, so Claude Code asks the user before it runs.
- **Repository config is untrusted:** a project config may tune limits and add protections, never remove them.
- **Compact context:** agents get a task contract with path references; module summaries are cached with content hashes and flagged stale on change.
- **JSON config:** no YAML parser in the standard library, and no dependencies.

Self-challenge
- A 7-agent run costs several times a single agent. Profiles keep QUICK for small work and make DEEP opt-in or risk-driven.
- Prompt-level behaviour (the skill steps) is not testable offline; only the deterministic layer is covered by tests. Whether multi-agent beats a single-agent baseline in quality, tokens and time is **not measured**; `LIMITATIONS.md` lists what a fair comparison needs.
