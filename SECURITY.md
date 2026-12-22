# Security Policy

AI Orchestra limits what its subagents may do in your repository, so security reports are welcome and handled with priority.

## Reporting a vulnerability

Please **do not** open a public issue for a vulnerability.

Report it privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**. Include:

- the plugin version (`.claude-plugin/plugin.json`), your Claude Code version, OS and Python version;
- the smallest hook input, task contract or config that reproduces the problem (**use fake secrets only**);
- what you expected and what happened.

You should receive an acknowledgement within 7 days. Please allow a reasonable period for a fix before public disclosure.

## In scope

- An Orchestra agent writing outside its task scope, outside the project, or to a restricted path through a route the guard claims to check (Write, Edit, NotebookEdit, shell redirection, `tee`).
- The guard allowing an action for an Orchestra agent because of an internal error (fail-open).
- A repository's `.claude/orchestra/config.json` removing or weakening a protection, or turning off an approval.
- A workflow reaching SUCCESS without the plan approval, review or executor evidence its profile requires.
- Secrets from hook input, agent results or failure logs written unredacted to `.orchestra/` state or events.
- Path aliasing (symlinks, case, `..`, Windows or Git Bash path forms) that escapes the scope or restricted-path checks.

## Out of scope / documented limitations

The guard is not a sandbox. Shell writes other than redirection and `tee`, reads through the shell, and approvals recorded in a permission mode that does not ask are documented in [LIMITATIONS.md](LIMITATIONS.md).
