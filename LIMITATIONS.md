# Known limitations

- **Not live-tested as a plugin yet.** The deterministic layer, the hook launcher and the helper wrappers are covered by tests on Windows, and `claude plugin validate` passes. A real `/ai-orchestra:orchestra` run through an installed plugin has not been done; the guard accepts both `orchestra-qa` and `ai-orchestra:orchestra-qa` as the agent type because the docs do not show which form plugin agents report.
- Skill steps are instructions to the main model. The deterministic layer enforces approvals, limits and gates, but a model can still skip calling it. The final verdict must come from `workflow-state gates`.
- Approvals rely on Claude Code's permission prompt for the `approve` helper. In a permission mode that runs commands without asking (bypass, or a rule that allows all Bash), the model could record an approval on its own.
- Acceptance results (`accept`) and the executor's reported exit codes are agent statements; the gates check that they exist and are consistent, not that they are true.
- The guard is a denylist plus scope check, not a sandbox. It checks shell redirection and `tee` targets, but other shell writes (`sed -i`, `cp`, interpreters) are not parsed; the git-based scope gate catches those at the end, not when they happen. Reads through the shell (for example a script that opens `.env`) are not blocked; Grep and Glob do not take a restricted-path argument, so they rely on ripgrep skipping git-ignored files.
- The plugin hook runs for every tool call in every session. For calls that do not mention an Orchestra agent it is one `bash` start with no Python; calls that do also start Python twice (version check, then guard).
- If `bash` itself cannot start, Claude Code treats the hook error as non-blocking and the guard is skipped. If Python 3.10+ is missing, Orchestra agent tools are blocked (fail closed).
- Closing a security finding with `finding-resolve` proves that a fix task and a later re-check both finished; it relies on the re-checking agent reporting the problem again if it is still there.
- `approvals.require_for` lists operations that need their own approval (new dependencies, migrations, git writes, production, ...), but no helper checks it; asking for them is an instruction to the orchestrator.
- A PLAN_ONLY run writes no code, but the build gate still expects executor evidence, so its best verdict is PARTIALLY_COMPLETED.
- Remediation scope: a fix sent to another role gets the union of the scopes of that role's finished tasks, which can be wider than the finding needs when work spans modules; review it before adding the task.
- Resume re-queues interrupted tasks and reports repo drift; external side effects of an interrupted task are not rolled back, check the evidence log first.
- No token or cost budgets: Claude Code does not report usage in subagent results. `workflow_timeout_seconds` is reported by `status`, not enforced.
- Windows: the guard maps Git Bash paths (`/c/x`) to drive paths and treats other rooted paths (`/tmp`) as outside the project. The symlink-escape test needs Developer Mode or admin rights and is skipped otherwise.
- Whether the multi-agent workflow beats a single agent on quality, tokens and time has not been measured.
