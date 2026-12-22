# Retry policy

Technical (timeouts, 429/5xx, connection resets, temporary unavailability): same task again after exponential backoff with jitter (base 2s, cap 60s, ±25%).
Semantic (compile errors, failed tests, rejected design, security or review findings): a targeted remediation task routed by `classify_failure`: ambiguity→planner, business/architecture→architect, compile/tests/security/review→developer, runtime→executor to diagnose, invalid test→qa.
Always escalate: policy/permission violations, an identical failure fingerprint seen before, attempts ≥ 3, remediation rounds ≥ 3. Destructive operations are never retried. Limits are configurable in `config.json`. Before re-running a task with external side effects, check the evidence log so it is not duplicated.
