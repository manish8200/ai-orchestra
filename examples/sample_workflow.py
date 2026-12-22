#!/usr/bin/env python3
"""Scripted (mock-agent) run of a whole workflow on a throwaway copy of tests/sample-repo.
Real commands (python -m unittest) are executed; only the agents' JSON results are canned.
Prints the final report."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/orchestra/scripts"))
import orchestra_lib as lib  # noqa: E402


def res(tid, role, **kw):
    base = {"task_id": tid, "agent": lib.AGENT_NAMES[role], "status": "success", "summary": "done",
            "findings": [], "decisions": [], "evidence": [], "files_affected": [], "blocking_issues": [],
            "next_action": "none", "confidence_limits": "mock agent"}
    return dict(base, **kw)


def task(tid, role, paths, deps=()):
    return {"task_id": tid, "role": role, "objective": f"{role} work", "allowed_paths": paths,
            "acceptance_criteria": ["subtract(5, 3) == 2"], "allowed_tools": ["Read"], "limits": {},
            "output_schema": "result", "depends_on": list(deps)}


def run_tests(proj):
    p = subprocess.run([sys.executable, "-m", "unittest", "-q"], cwd=proj, capture_output=True, text=True)
    return p.returncode, p.stderr[-300:]


def main():
    proj = Path(tempfile.mkdtemp()) / "repo"
    shutil.copytree(ROOT / "tests/sample-repo", proj)
    wf = lib.Workflow.create(proj, "Add subtract(a, b) to calc.py with a test", "STANDARD")
    for s in ("DISCOVERING", "PLANNING"):
        wf.transition(s)
    wf.data["acceptance_criteria"] = ["subtract(5, 3) == 2"]
    wf.data["decisions"].append({"text": "add subtract next to add; no new module"})
    wf.add_tasks([task("plan", "planner", []), task("dev", "developer", ["calc.py", "test_calc.py"], ["plan"]),
                  task("build", "executor", [], ["dev"]), task("qa", "qa", ["test_calc.py"], ["build"]),
                  task("rev", "senior-reviewer", [], ["build"])])
    wf.start_task("plan"); wf.finish_task("plan", res("plan", "planner"))
    wf.transition("AWAITING_APPROVAL"); wf.record_approval("plan", note="approved in sample")
    wf.transition("IMPLEMENTING")
    wf.start_task("dev")
    with open(proj / "calc.py", "a") as f:
        f.write("\n\ndef subtract(a, b):\n    return a - b\n")
    t = (proj / "test_calc.py").read_text().replace("\n\nif __name__", "\n    def test_subtract(self):\n        self.assertEqual(subtract(5, 3), 2)\n\n\nif __name__")
    (proj / "test_calc.py").write_text(t.replace("import add", "import add, subtract"))
    wf.finish_task("dev", res("dev", "developer", files_affected=["calc.py", "test_calc.py"]))
    wf.checkpoint("implemented")
    wf.transition("EXECUTING"); wf.start_task("build")
    code, tail = run_tests(proj)
    ev = {"kind": "test", "command": "python -m unittest -q", "exit_code": code}
    wf.finish_task("build", res("build", "executor", evidence=[dict(ev, kind="test"), {"kind": "build", "command": "python -m py_compile calc.py", "exit_code": 0}],
                                status="success" if code == 0 else "failed", blocking_issues=[] if code == 0 else [tail]))
    wf.transition("VALIDATING")
    wf.data["snapshots"]["validated"] = lib.project_snapshot(proj)
    wf.start_task("qa"); wf.finish_task("qa", res("qa", "qa"))
    wf.start_task("rev"); wf.finish_task("rev", res("rev", "senior-reviewer", decision="APPROVED"))
    wf.data["acceptance_met"] = ["subtract(5, 3) == 2"] if code == 0 else []
    verdict, _ = lib.evaluate_gates(wf)
    wf.transition("REVIEWING"); wf.transition("COMPLETED" if verdict == "SUCCESS" else "PARTIALLY_COMPLETED")
    print(lib.report(wf, detailed=True))
    return 0 if verdict == "SUCCESS" else 1


if __name__ == "__main__":
    sys.exit(main())
