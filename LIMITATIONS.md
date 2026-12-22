# Known limitations

- Skill steps are instructions to the main model; the deterministic layer enforces approvals, limits and gates, but a model can still skip calling it. The final verdict must come from `workflow-state gates`.
- The guard is a denylist plus scope check, not a sandbox. It checks shell redirection and `tee` targets, but other shell writes (`sed -i`, `cp`, interpreters) are not parsed; the git-based scope gate catches those at the end, not when they happen.
- Remediation scope: a fix task inherits scope from completed tasks of the target role; review it when work spans modules.
- Resume re-queues interrupted tasks and reports repo drift; external side effects of an interrupted task are not rolled back, check the evidence log first.
- Token and cost budgets are config fields only; nothing enforces them yet, and Claude Code does not document usage in subagent results.
- No YAML config; no Windows-specific handling; Python 3.10+ at /usr/bin/python3 is assumed by the hook command.
- Mocked tests cover the deterministic layer. Live end-to-end behaviour and the multi-agent vs single-agent comparison were not measured in this build.
