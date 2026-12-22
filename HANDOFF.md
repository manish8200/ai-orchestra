# Handoff (2026-12-21)

Status: Phases 1-5 built and installed on the original machine. 84 mocked tests pass. Nothing committed or pushed yet.

Resume on a new machine
1. Copy or clone this repo (it is local-only until committed/pushed).
2. `python3 -I -m unittest discover -s tests` (Python 3.10+, no dependencies).
3. `./install.sh --dry-run`, then `./install.sh`; restart Claude Code so the skill and agents register. Hook command assumes `/usr/bin/python3`.
4. Optional: `aisoc claude-code install` (independent of Orchestra; edits settings.json, so the user decides).

Next steps
- Live e2e run done 2026-12-21 (orchestrator driven by hand from SKILL.md, STANDARD profile, ~/orchestra-e2e): guard fired in every subagent, verdict SUCCESS. Nine issues it found are fixed (profile override, agent name, inline contracts, shell write targets, git-based scope gate, security gate case, executor exit codes, report). Still untested live: typing `/orchestra` itself, architect/challenger, retry/remediation, resume, parallel agents.
- Measure multi-agent vs single-agent baseline (quality, tokens, time) on the sample repo.
- Decide on budget enforcement (config fields exist, nothing enforces them) and per-agent token telemetry (not exposed by docs).
- Commit when the user asks (no AI attribution; plain messages).

Known gaps: see LIMITATIONS.md. Design: ARCHITECTURE.md, APPROACH.md.
