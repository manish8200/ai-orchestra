# Retry policy

Technical and semantic failures retain their existing classification, routing, and exponential backoff. Regular roles (developer, executor, QA) have initial + 3 retries; reasoning roles (planner, architect, challenger, senior reviewer) have initial + 5 retries. Legacy lower attempt caps remain respected; config cannot increase those hard maxima. An identical repeated failure escalates earlier; permission/policy violations and destructive operations are not retried.

At exhaustion or repeated failure the task is durably halted. The status output contains the exact retry approval scope. Ask the human; do not invoke the approve helper without their explicit permission. The grant is bound to the run, task, policy, attempt, operation, checkpoint, source snapshot, and state revision, and permits exactly one start. Any state write or source change invalidates it. A later failure requires fresh approval and the counter is not reset.

On resume, interrupted tasks are marked unknown, not retried. Reconcile the recorded operation ID using independent evidence. Only if no effect completed and the user agrees, use the exact reconcile-no-effect approval scope with a nonempty evidence note; otherwise stop. This is a conservative stop mechanism, not an external transaction broker or exactly-once guarantee.
