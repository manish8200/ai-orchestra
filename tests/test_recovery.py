"""Black-box tests against the actual plugin helper CLI; no provider or external actions."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestra import task, result, SCRIPTS


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name)
        self.env = dict(os.environ, ORCHESTRA_PYTHON=sys.executable)
        self.command = [sys.executable, "-I", str(SCRIPTS / "orchestra_cli.py")]
        self.ok("init", "synthetic fixture")
        self.ok("add-tasks", "-", data=[task("regular"), task("reasoning", "planner", ())])

    def tearDown(self):
        self.tmp.cleanup()

    def args(self, *args, approval=False):
        return self.command + (["--tool", "approve"] if approval else []) + ["--project", str(self.project), *args]

    def run_cli(self, *args, data=None, approval=False):
        return subprocess.run(self.args(*args, approval=approval), input=json.dumps(data) if data is not None else None,
                              capture_output=True, text=True, env=self.env, timeout=20)

    def ok(self, *args, data=None, approval=False):
        p = self.run_cli(*args, data=data, approval=approval)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def assert_blocked(self, *args, data=None, approval=False):
        p = self.run_cli(*args, data=data, approval=approval)
        self.assertNotEqual(p.returncode, 0, p.stdout)
        return p.stderr

    def exhaust(self, tid, count, role):
        for _ in range(count):
            started = self.ok("start", tid)
            wrong_role = "planner" if role == "developer" else "developer"
            # Reject a mismatched result; the attempt counts and is retryable until cap.
            self.assert_blocked("finish", tid, "-", "--operation-id", started["operation_id"],
                                data=result(tid, wrong_role))
        self.assert_blocked("start", tid)
        status = self.ok("status")
        self.assertIn(tid, status["approval_required"])
        return status["approval_required"][tid]

    def test_regular_budget_survives_replayed_trigger_and_approval_claim_is_atomic(self):
        scope = self.exhaust("regular", 4, "developer")
        self.ok("resume")
        self.assert_blocked("start", "regular")
        self.assert_blocked("start", "reasoning")
        scope = self.ok("status")["approval_required"]["regular"]
        self.ok(scope, approval=True)
        with subprocess.Popen(self.args("start", "regular"), stdout=subprocess.PIPE, stderr=subprocess.PIPE) as a, \
             subprocess.Popen(self.args("start", "regular"), stdout=subprocess.PIPE, stderr=subprocess.PIPE) as b:
            a.communicate(timeout=20); b.communicate(timeout=20)
            self.assertEqual(sorted([a.returncode, b.returncode]), [0, 1])
        self.assertEqual(self.ok("show")["tasks"]["regular"]["attempts"], 5)
        self.assert_blocked(scope, approval=True)

    def test_reasoning_budget_and_changed_source_invalidates_approval(self):
        scope = self.exhaust("reasoning", 6, "planner")
        self.ok(scope, approval=True)
        (self.project / "changed.txt").write_text("dummy change")
        self.assert_blocked("start", "reasoning")
        (self.project / "changed.txt").unlink()
        # A checkpoint mutation also invalidates the old approval even if bytes are restored.
        self.ok("checkpoint", "new")
        self.assert_blocked("start", "reasoning")
        self.assertEqual(self.ok("show")["tasks"]["reasoning"]["attempts"], 6)

    def test_crash_unknown_and_reconcile_only_after_user_evidence(self):
        first = self.ok("start", "regular")["operation_id"]
        (self.project / "fake-effect").write_text("one completed dummy effect")
        info = self.ok("resume")
        self.assertEqual(info["interrupted"], ["regular"])
        self.assertEqual(self.ok("status")["operations"]["regular"], first)
        self.assert_blocked("start", "regular")
        self.assert_blocked("finish", "regular", "-", "--operation-id", first, data=result("regular"))
        scope = self.ok("status")["approval_required"]["regular"]
        self.assert_blocked(scope, approval=True)
        self.assertEqual(self.ok("show")["tasks"]["regular"]["attempts"], 1)
        # No-effect reconciliation only after a separate synthetic test supplies evidence.
        (self.project / "fake-effect").unlink()
        scope = self.ok("status")["approval_required"]["regular"]
        self.ok(scope, "--note", "synthetic stub confirms no remaining effect", approval=True)
        second = self.ok("start", "regular")["operation_id"]
        self.assertNotEqual(first, second)
        self.assert_blocked("finish", "regular", "-", "--operation-id", first, data=result("regular"))
        self.ok("finish", "regular", "-", "--operation-id", second, data=result("regular"))
        self.assertEqual(self.ok("show")["tasks"]["regular"]["attempts"], 2)

    def test_valid_failure_at_cap_halts_immediately(self):
        for n in range(4):
            started = self.ok("start", "regular")
            self.ok("finish", "regular", "-", "--operation-id", started["operation_id"],
                    data=result("regular", status="failed", summary="temporary failure"))
            if n < 3:
                failure = self.project / "failure"
                failure.write_text(("connection reset ", "HTTP 429 rate limit", "HTTP 503 temporary unavailable")[n])
                self.assertEqual(self.ok("retry", "regular", "--failure-file", str(failure))["action"],
                                 "retry_technical")
        self.assertIn("regular", self.ok("status")["approval_required"])
        self.assert_blocked("start", "reasoning")

    def test_two_halted_tasks_recover_sequentially(self):
        # Get both simultaneous tasks to one attempt before their separate caps.
        for _ in range(3):
            for tid, wrong in (("regular", "planner"), ("reasoning", "developer")):
                started = self.ok("start", tid)
                self.assert_blocked("finish", tid, "-", "--operation-id", started["operation_id"],
                                    data=result(tid, wrong))
        for _ in range(2):
            started = self.ok("start", "reasoning")
            self.assert_blocked("finish", "reasoning", "-", "--operation-id", started["operation_id"],
                                data=result("reasoning", "developer"))
        a = self.ok("start", "regular")["operation_id"]
        b = self.ok("start", "reasoning")["operation_id"]
        self.assert_blocked("finish", "regular", "-", "--operation-id", a, data=result("regular", "planner"))
        self.assert_blocked("finish", "reasoning", "-", "--operation-id", b, data=result("reasoning", "developer"))
        scopes = self.ok("status")["approval_required"]
        self.assertEqual(set(scopes), {"regular", "reasoning"})
        self.ok(scopes["regular"], approval=True)
        op = self.ok("start", "regular")["operation_id"]
        self.assert_blocked("start", "reasoning")
        self.ok("finish", "regular", "-", "--operation-id", op, data=result("regular"))
        self.ok(self.ok("status")["approval_required"]["reasoning"], approval=True)
        op = self.ok("start", "reasoning")["operation_id"]
        self.ok("finish", "reasoning", "-", "--operation-id", op, data=result("reasoning", "planner"))
        self.assertEqual(self.ok("status")["tasks"], {"done": 2})

    def test_evidence_attribution_and_attempt_identity(self):
        self.ok("add-tasks", "-", data=[task("exe", "executor", ())])
        first = self.ok("start", "exe")["operation_id"]
        ev = {"kind": "test", "command": "synthetic", "exit_code": 0}
        self.ok("finish", "exe", "-", "--operation-id", first,
                data=result("exe", "executor", status="failed", evidence=[ev]))
        failure = self.project / "failure"
        failure.write_text("connection reset")
        self.ok("retry", "exe", "--failure-file", str(failure))
        second = self.ok("start", "exe")["operation_id"]
        self.ok("finish", "exe", "-", "--operation-id", second,
                data=result("exe", "executor", evidence=[]))
        stale = self.ok("gates")
        self.assertFalse(stale["gates"]["tests"]["passed"])
        dev = self.ok("start", "regular")["operation_id"]
        self.ok("finish", "regular", "-", "--operation-id", dev,
                data=result("regular", evidence=[dict(ev, task="exe", operation_id=second)]))
        state = self.ok("show")
        self.assertEqual(state["evidence"][-1]["task"], "regular")
        self.assertEqual(state["evidence"][-1]["operation_id"], dev)
        self.assertFalse(self.ok("gates")["gates"]["tests"]["passed"])

    def test_denied_action_cannot_start_again(self):
        self.ok("start", "regular")
        failure = self.project / "failure.txt"
        failure.write_text("Orchestra guard: path is restricted")
        self.assertEqual(self.ok("retry", "regular", "--failure-file", str(failure))["action"], "escalate")
        self.assert_blocked("start", "regular")
        self.assert_blocked("start", "reasoning")
        self.assertNotEqual(self.ok("gates")["verdict"], "SUCCESS")
        payload = json.dumps({"hook_event_name": "PreToolUse", "agent_type": "ai-orchestra:orchestra-developer",
                              "tool_name": "Read", "tool_input": {"file_path": "dummy.txt"}, "cwd": str(self.project)})
        hook = subprocess.run([sys.executable, "-I", str(SCRIPTS / "guard.py")], input=payload,
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(json.loads(hook.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

if __name__ == "__main__":
    unittest.main()
