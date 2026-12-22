# AI Orchestra

A multi-agent engineering workflow for Claude Code: `/orchestra <requirement>` plans, designs, challenges, implements, builds, tests and independently reviews a change using seven real subagents. State, retries, quality gates, context and reports are deterministic Python (stdlib only), not prompt promises.

## Install
```bash
./install.sh --dry-run     # preview
./install.sh               # installs under ~/.claude (skill, 7 agents, config, schemas, templates)
./uninstall.sh             # removes only unmodified files it installed
```
Existing files are never overwritten (the installer aborts listing conflicts). `settings.json` is never touched. Restart Claude Code so it picks up the new skill and agents.

## Use
```
/orchestra Fix the API timeout in the orders endpoint
/orchestra deep Implement field-level encryption
/orchestra plan-only Design a scalable notification service
/orchestra review-only Review the authentication implementation
/orchestra status | resume | cancel | report
```
Profiles: QUICK, STANDARD, DEEP, REVIEW_ONLY, PLAN_ONLY (see `skill/orchestra/references/workflow.md`). The plan needs your approval before any code is written.

## Configure
User defaults: `~/.claude/orchestra/config/config.json`. Per project: `<project>/.claude/orchestra/config.json` (see `templates/`). JSON, not YAML, to stay dependency-free. Limits default to 3 attempts, 2 debate rounds, 3 remediation rounds, 3 concurrent agents. Models are set in each agent's frontmatter (`model:`): opus for architect, challenger and reviewer, sonnet for planner, developer and QA, haiku for executor.
Runtime state lives in `<project>/.orchestra/` (add it to `.gitignore`).

## AISOC
Independent of Orchestra. Check with `aisoc claude-code status`; to turn on its hooks run `aisoc claude-code install` yourself. Orchestra never changes AISOC or its policy.

## Develop
```bash
python3 -I -m unittest discover -s tests
python3 -I examples/sample_workflow.py
```
Docs: [APPROACH](APPROACH.md), [ARCHITECTURE](ARCHITECTURE.md), [LIMITATIONS](LIMITATIONS.md), [example report](examples/example-report.md).
