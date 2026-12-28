"""Command line front end for the Orchestra helpers. Every command prints JSON (or text for reports)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orchestra_lib as lib  # noqa: E402


def out(obj):
    print(json.dumps(obj, indent=2, default=str))


def read_json(arg):
    return json.loads(sys.stdin.read() if arg == "-" else Path(arg).read_text(encoding="utf-8"))


def wf_of(a):
    return lib.Workflow.load(a.project, a.workflow) if a.workflow else lib.Workflow.latest(a.project)


def build_parser():
    p = argparse.ArgumentParser(prog="orchestra")
    p.add_argument("--project", default=".")
    p.add_argument("--workflow")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, *args):
        sp = sub.add_parser(name)
        for a, kw in args:
            sp.add_argument(a, **kw)
        return sp
    s = lambda n, **k: (n, k)  # noqa: E731
    add("init", s("requirement"), s("--profile", default=None), s("--complexity", default="medium"),
        s("--risk", default="medium"), s("--mode", default=None))
    add("show")
    add("status")
    add("transition", s("to"), s("--reason", default=""))
    add("add-tasks", s("file"))
    add("ready")
    add("start", s("task_id"))
    add("finish", s("task_id"), s("file"), s("--operation-id", required=True))
    add("approve", s("scope"), s("--note", default=""))
    add("objection-add", s("file"))
    add("objection-resolve", s("id"), s("--resolution", required=True), s("--evidence", required=True))
    add("finding-resolve", s("task_id"), s("index", type=int), s("--by", required=True),
        s("--resolution", required=True))
    add("debate")
    add("checkpoint", s("name"))
    add("resume")
    add("snapshot", s("label"))
    add("validated")
    add("scope-set", s("role"), s("paths", nargs="+"))
    add("acceptance", s("criteria", nargs="+"))
    add("accept", s("criterion"))
    add("decision", s("text"))
    add("evidence", s("kind"), s("--command", required=True), s("--exit-code", type=int, required=True),
        s("--log", default=""))
    add("unauthorized", s("paths", nargs="+"))
    add("gates")
    add("validate", s("kind", choices=["task", "result"]), s("file"), s("--task", default=None))
    add("retry", s("task_id"), s("--failure-file", required=True), s("--destructive", action="store_true"))
    add("remediate", s("task_id"), s("--failure-file", required=True), s("--route", required=True))
    add("report", s("--detailed", action="store_true"))
    add("ctx-save", s("module"), s("summary"))
    add("ctx-get", s("module"))
    add("ctx-build", s("--modules", nargs="*", default=[]), s("--files", nargs="*", default=[]))
    add("profile", s("--complexity", required=True), s("--risk", required=True), s("--override", default=None),
        s("--mode", default=None))
    return p


def run(a):
    cfg = lib.load_config(a.project)
    c = a.cmd
    if c == "init":
        prof = lib.select_profile(a.complexity, a.risk, a.profile, a.mode)
        wf = lib.Workflow.create(a.project, a.requirement, prof, a.risk, cfg)
        return out({"workflow_id": wf.id, "profile": prof, "agents": lib.agents_for(prof, cfg)})
    if c == "profile":
        prof = lib.select_profile(a.complexity, a.risk, a.override, a.mode)
        return out({"profile": prof, "agents": lib.agents_for(prof, cfg)})
    if c == "validate":
        obj = read_json(a.file)
        if a.kind == "task":
            lib.validate_task(obj, cfg)
            return out({"valid": True})
        task = read_json(a.task) if a.task else None
        res = lib.validate_result(obj, task)
        return out({"valid": True, "injection_flags": res.get("_injection_flags", [])})
    if c in ("ctx-save", "ctx-get", "ctx-build"):
        store = lib.ContextStore(a.project)
        if c == "ctx-save":
            return out(store.save(a.module, a.summary))
        if c == "ctx-get":
            return out(store.get(a.module))
        return out(store.build_task_context(a.modules, a.files))
    wf = wf_of(a)
    if c in ("show", "status"):
        d = wf.data
        if c == "status":
            counts = {}
            for t in d["tasks"].values():
                counts[t["status"]] = counts.get(t["status"], 0) + 1
            return out({"workflow_id": wf.id, "state": d["state"], "profile": d["profile"], "tasks": counts,
                        "counters": d["counters"], "timed_out": wf.timed_out(),
                        "open_objections": sum(not o.get("resolved") for o in d["objections"]),
                        "approval_required": {t["task_id"]: wf.approval_scope(t) for t in d["tasks"].values()
                                              if t["status"] in lib.HALTED_TASK_STATES and wf.approval_scope(t)},
                        "operations": {t["task_id"]: t.get("operation_id") for t in d["tasks"].values()
                                       if t["status"] in ("running", "unknown")}})
        return out({k: v for k, v in d.items() if k != "config"})
    if c == "transition":
        wf.transition(a.to, a.reason)
        return out({"state": wf.state})
    if c == "add-tasks":
        wf.add_tasks(read_json(a.file))
        return out({"ok": True, "tasks": list(wf.data["tasks"])})
    if c == "ready":
        return out({"ready": wf.ready_tasks()})
    if c == "start":
        wf.start_task(a.task_id)
        return out({"task": wf.data["tasks"][a.task_id]["attempts"],
                    "operation_id": wf.data["tasks"][a.task_id]["operation_id"]})
    if c == "finish":
        if wf.data["tasks"][a.task_id].get("operation_id") != a.operation_id:
            raise lib.OrchestraError("operation ID mismatch; stale result not accepted")
        res = wf.finish_task(a.task_id, read_json(a.file))
        return out({"status": wf.data["tasks"][a.task_id]["status"], "injection_flags": res.get("_injection_flags", [])})
    if c == "approve":
        wf.record_approval(a.scope, "user", a.note)
        return out({"ok": True})
    if c == "objection-add":
        wf.add_objection(read_json(a.file))
        return out({"ok": True})
    if c == "objection-resolve":
        wf.resolve_objection(a.id, a.resolution, a.evidence)
        return out({"ok": True})
    if c == "finding-resolve":
        return out({"resolved": wf.resolve_finding(a.task_id, a.index, a.by, a.resolution)})
    if c == "debate":
        return out({"round": wf.next_debate_round()})
    if c == "checkpoint":
        return out({"checkpoint": str(wf.checkpoint(a.name))})
    if c == "resume":
        return out(wf.resume())
    if c == "snapshot":
        return out({"snapshot": wf.snapshot(a.label)})
    if c == "validated":
        wf.data["snapshots"]["validated"] = lib.project_snapshot(wf.project)
        wf.save()
        return out({"validated": wf.data["snapshots"]["validated"]})
    if c == "scope-set":
        f = wf.project / ".orchestra/scope.json"
        cur = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
        for pth in a.paths:
            lib.validate_task({"workflow_id": wf.id, "task_id": "x", "role": a.role, "objective": "x",
                               "allowed_paths": [pth], "acceptance_criteria": [], "allowed_tools": [],
                               "limits": {}, "output_schema": "result"}, cfg)
        cur[a.role] = a.paths
        f.write_text(json.dumps(cur, indent=2))
        return out({"scope": cur})
    if c == "acceptance":
        wf.data["acceptance_criteria"] = a.criteria
        wf.save()
        return out({"ok": True})
    if c == "accept":
        wf.data.setdefault("acceptance_met", []).append(a.criterion)
        wf.save()
        return out({"ok": True})
    if c == "decision":
        wf.data["decisions"].append({"text": lib.redact(a.text), "at": lib.now()})
        wf.save()
        return out({"ok": True})
    if c == "evidence":
        kind = a.kind
        wf.data["evidence"].append({"kind": kind, "command": lib.redact(a.command), "exit_code": a.exit_code, "log": lib.redact(a.log),
                                    "at": lib.now()})
        wf.save()
        return out({"ok": True})
    if c == "unauthorized":
        wf.data["unauthorized_changes"] = sorted(set(wf.data.get("unauthorized_changes", [])) | set(a.paths))
        wf.save()
        return out({"ok": True})
    if c == "gates":
        verdict, gates = lib.evaluate_gates(wf)
        return out({"verdict": verdict, "gates": gates})
    if c == "retry":
        text = Path(a.failure_file).read_text(encoding="utf-8", errors="replace")
        return out(lib.decide_retry(wf, a.task_id, text, a.destructive))
    if c == "remediate":
        text = Path(a.failure_file).read_text(encoding="utf-8", errors="replace")
        return out(lib.remediation_task(wf, a.task_id, text, a.route))
    if c == "report":
        print(lib.report(wf, a.detailed))
        return


# helper name -> subcommand it is fixed to (None: any subcommand except approve)
TOOLS = {"workflow-state": None, "context-manager": None, "retry-controller": None,
         "validate-result": ["validate"], "report-generator": ["report"], "approve": ["approve"]}


def main(argv=None, prefix=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    tool = "workflow-state"
    if argv[:1] == ["--tool"] and len(argv) > 1:
        tool, argv = argv[1], argv[2:]
        if tool not in TOOLS:
            print(json.dumps({"error": f"unknown tool: {tool}"}), file=sys.stderr)
            return 2
        prefix = TOOLS[tool]
    if prefix:
        # global options may precede the subcommand; insert prefix after them
        i = 0
        while i < len(argv) and argv[i] in ("--project", "--workflow"):
            i += 2
        argv[i:i] = prefix
    a = build_parser().parse_args(argv)
    if a.cmd == "approve" and tool != "approve":
        # approval must come from the user: the skill pre-allows the other helpers but not
        # `approve`, so Claude Code asks the user before it runs
        print(json.dumps({"error": "approvals are recorded only with the approve helper"}), file=sys.stderr)
        return 1
    try:
        with lib.project_lock(a.project):
            run(a)
    except (lib.OrchestraError, json.JSONDecodeError, OSError) as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        return 1
    except KeyError as e:
        print(json.dumps({"error": f"unknown id: {e.args[0]}"}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
