# AI Orchestra

A multi-agent engineering workflow for Claude Code. `/ai-orchestra:orchestra <requirement>` plans, designs, challenges, implements, builds, tests and independently reviews a change using seven specialized subagents. State, approvals, retries, quality gates and reports are deterministic Python (standard library only), and a guard hook limits what each agent may touch.

## Requirements
- Claude Code 2.1.275 or later
- Python 3.10+ on `PATH` as `python3` or `python`, or set `ORCHESTRA_PYTHON` to its full path
- `bash` (on Windows, Git for Windows, which Claude Code already uses)
- git, recommended: the scope gate uses it to catch edits outside the approved paths

## Install
In Claude Code:
```
/plugin install ai-orchestra --marketplace manish8200/ai-orchestra
```
Or in two steps: `/plugin marketplace add manish8200/ai-orchestra`, then `/plugin install ai-orchestra@ai-orchestra`. Restart Claude Code if it asks.

Remove it with `/plugin uninstall ai-orchestra@ai-orchestra`. Nothing outside the plugin folder is changed except `.orchestra/` in projects where you ran a workflow.

## Use
```
/ai-orchestra:orchestra Fix the API timeout in the orders endpoint
/ai-orchestra:orchestra deep Implement field-level encryption
/ai-orchestra:orchestra plan-only Design a scalable notification service
/ai-orchestra:orchestra review-only Review the authentication implementation
/ai-orchestra:orchestra status | resume | cancel | report
```
Profiles: QUICK, STANDARD, DEEP, REVIEW_ONLY, PLAN_ONLY (see [workflow](skills/orchestra/references/workflow.md)). The workflow stops for your approval before any code is written; Claude Code asks you to confirm the `approve` command, so keep it in a permission mode that asks (not bypass).

Runtime state lives in `<project>/.orchestra/`. Add it to `.gitignore`.

## Agents
| Agent | Does | Can write |
|---|---|---|
| planner | requirements, acceptance criteria, task breakdown | nothing |
| architect | design, contracts, migration and rollback | nothing |
| challenger | evidence-based objections to plans and code | nothing |
| developer | implements the approved task | files in the task's scope |
| executor | runs build and test commands, reports exit codes | nothing |
| qa | acceptance checks, edge cases, tests | test files in scope |
| senior-reviewer | final review of the validated snapshot | nothing |

Models: opus for architect, challenger and reviewer; sonnet for planner, developer and QA; haiku for executor.

## Configure
Optional. Copy [templates/config.json](templates/config.json) to either:
- `~/.claude/orchestra/config.json`: your defaults, every key may be changed
- `<project>/.claude/orchestra/config.json`: per project. Because it ships with the repository, only `limits`, `retry` and `commands` are read from it, and `restricted_paths` / `denied_commands` can only be added to.

Limits default to 3 attempts per task, 2 debate rounds, 3 remediation rounds and 3 concurrent agents.

## Security
The guard blocks, for Orchestra agents only: writes outside the task scope, secrets and agent configuration (`.env*`, keys, `.ssh`, `.git`, `.claude`, `.mcp.json`, ...), paths outside the project, network tools, and a denylist of risky commands. It is a guard, not a sandbox: read [LIMITATIONS](LIMITATIONS.md) before relying on it, and [SECURITY](SECURITY.md) to report a problem.

## Develop
```bash
python3 -I -m unittest discover -s tests
python3 -I examples/sample_workflow.py
claude plugin validate .
claude --plugin-dir .    # try local changes
```
Docs: [APPROACH](APPROACH.md), [ARCHITECTURE](ARCHITECTURE.md), [LIMITATIONS](LIMITATIONS.md), [CHANGELOG](CHANGELOG.md), [example report](examples/example-report.md).

## License
Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
