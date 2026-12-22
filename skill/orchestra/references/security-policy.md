# Security policy

Layers: (1) AISOC hooks, if installed, are independent and untouched; (2) Orchestra's per-agent PreToolUse guard (`guard.py`) in each agent's frontmatter; (3) agent tool allow-lists; (4) prompt rules, which are not a boundary.
The guard denies: writes by read-only roles; developer/qa writes outside `.orchestra/scope.json` (qa: test files only), including shell redirection and `tee` targets; restricted paths (.env, keys, credentials, .ssh, .aws, .orchestra); paths outside the project (symlinks resolved); shell for planner/architect/challenger; non-git-read shell for the reviewer; commands matching the denylist (rm -rf, sudo, git commit/push/reset, network tools, package installs, kubectl apply, terraform apply, ...); network tools. It fails closed on internal errors and never returns "allow".
Needs explicit user approval first: architecture changes, infrastructure, risky DB migrations, destructive operations, production, external mutations, new dependencies, git commits/pushes, security policy changes, out-of-scope changes. Approval of a plan is not approval of these.
Limitation: hooks block only what they recognize; shell denylists are not a complete sandbox.
