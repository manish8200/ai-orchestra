# Quality gates

Evaluated by `workflow-state gates`: acceptance (every recorded criterion met), build and tests (last recorded exit code 0, required by profile), security (no unresolved CRITICAL/HIGH security finding), review (reviewer decision APPROVED*), objections (none unresolved CRITICAL/HIGH), approvals (plan approved), scope (no unauthorized changes: in git, every file changed since `init` must match a completed developer/qa task's allowed paths, ignoring `scope_ignore`; outside git only changes reported with `unauthorized` count), snapshot (validated hash equals the current tree hash).
SUCCESS needs every gate to pass. Failed approvals/security/scope/objections → BLOCKED; no completed work → FAILED; otherwise PARTIALLY_COMPLETED. Skipped gates are listed in the report.
