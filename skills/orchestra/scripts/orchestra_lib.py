"""AI Orchestra deterministic helpers: state machine, validation, retry, gates, context, reports.

Stdlib only. Agent output is treated as untrusted and validated before it is stored.
"""
import hashlib
import copy
from contextlib import contextmanager
import json
import os
import random
import re
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

STATES = [
    "INITIALIZED", "DISCOVERING", "PLANNING", "ARCHITECTING", "CHALLENGING",
    "AWAITING_APPROVAL", "IMPLEMENTING", "EXECUTING", "VALIDATING", "REVIEWING",
    "REMEDIATING", "PAUSED", "COMPLETED", "PARTIALLY_COMPLETED", "BLOCKED", "FAILED", "CANCELLED",
]
TERMINAL = {"COMPLETED", "PARTIALLY_COMPLETED", "BLOCKED", "FAILED", "CANCELLED"}
_ACTIVE = [s for s in STATES if s not in TERMINAL and s not in ("INITIALIZED", "PAUSED")]
TRANSITIONS = {
    "INITIALIZED": {"DISCOVERING", "CANCELLED"},
    "DISCOVERING": {"PLANNING", "BLOCKED", "FAILED"},
    "PLANNING": {"ARCHITECTING", "CHALLENGING", "AWAITING_APPROVAL", "IMPLEMENTING", "COMPLETED"},
    "ARCHITECTING": {"PLANNING", "CHALLENGING", "AWAITING_APPROVAL", "IMPLEMENTING", "COMPLETED"},
    "CHALLENGING": {"PLANNING", "ARCHITECTING", "AWAITING_APPROVAL", "IMPLEMENTING", "BLOCKED", "COMPLETED"},
    "AWAITING_APPROVAL": {"IMPLEMENTING", "PLANNING", "ARCHITECTING", "COMPLETED", "BLOCKED"},
    "IMPLEMENTING": {"EXECUTING", "VALIDATING", "REMEDIATING", "AWAITING_APPROVAL"},
    "EXECUTING": {"VALIDATING", "REVIEWING", "REMEDIATING", "COMPLETED", "PARTIALLY_COMPLETED"},
    "VALIDATING": {"REVIEWING", "REMEDIATING", "COMPLETED", "PARTIALLY_COMPLETED", "BLOCKED"},
    "REVIEWING": {"VALIDATING", "REMEDIATING", "CHALLENGING", "COMPLETED", "PARTIALLY_COMPLETED", "BLOCKED"},
    "REMEDIATING": {"IMPLEMENTING", "EXECUTING", "VALIDATING", "REVIEWING", "PLANNING", "ARCHITECTING",
                    "BLOCKED", "FAILED", "PARTIALLY_COMPLETED"},
    "PAUSED": set(_ACTIVE) | {"CANCELLED"},
}
for _s in _ACTIVE:
    TRANSITIONS.setdefault(_s, set())
    TRANSITIONS[_s] |= {"PAUSED", "CANCELLED", "FAILED", "BLOCKED"}

ROLES = ["planner", "architect", "developer", "executor", "challenger", "qa", "senior-reviewer"]
AGENT_NAMES = {r: f"orchestra-{r}" for r in ROLES}
# roles independent enough to confirm that a fix removed a finding
VERIFIERS = ("qa", "senior-reviewer", "challenger")
PLUGIN = "ai-orchestra"
REASONING_ROLES = {"planner", "architect", "challenger", "senior-reviewer"}
HALTED_TASK_STATES = {"awaiting_retry_approval", "unknown", "blocked", "needs_input"}

DEFAULT_CONFIG = {
    "limits": {
        "max_regular_retries": 3, "max_reasoning_retries": 5, "max_debate_rounds": 2, "max_remediation_rounds": 3,
        "max_concurrent_agents": 3, "workflow_timeout_seconds": 7200,
    },
    "retry": {"base_delay_seconds": 2.0, "max_delay_seconds": 60.0, "jitter": 0.25},
    "approvals": {
        "require_plan_approval": True,
        "require_for": ["architecture_change", "infrastructure", "db_migration", "destructive",
                        "production", "external_mutation", "new_dependency", "git_write",
                        "security_policy", "out_of_scope"],
    },
    "profiles": {
        "QUICK": ["developer", "executor"],
        "STANDARD": ["planner", "developer", "executor", "qa", "senior-reviewer"],
        "DEEP": list(ROLES),
        "REVIEW_ONLY": ["senior-reviewer"],
        "PLAN_ONLY": ["planner", "architect", "challenger"],
    },
    "restricted_paths": [
        "**/.env*", "**/*.pem", "**/*.key", "**/*.pfx", "**/*.p12", "**/id_rsa*", "**/id_ed25519*",
        "**/*.tfstate*", "**/*.tfvars", "**/.npmrc", "**/.pypirc", "**/.netrc",
        "**/credentials*", "**/.aws/**", "**/.ssh/**", "**/.gnupg/**", "**/.orchestra/**",
        "**/.git/**", "**/.claude/**", "**/.mcp.json",
    ],
    "commands": {"build": None, "test": None, "lint": None},
    "denied_commands": [
        r"\brm\s+-[a-zA-Z]*[rf]", r"\bsudo\b", r"\bgit\s+(push|commit|reset|rebase|clean|checkout\s+--|branch\s+-D|tag)\b",
        r"\b(curl|wget|nc|ncat|scp|ssh|rsync|ftp)\b", r"\b(pip|pip3|npm|yarn|pnpm|apt|apt-get|brew|gem|cargo)\s+(install|add|i)\b",
        r"\bchmod\s+-R\b", r"\bdd\s+if=", r"\bmkfs\b", r"\bkubectl\s+(apply|delete|create|patch)\b",
        r"\bterraform\s+(apply|destroy)\b", r"\bdocker\s+(push|login)\b", r">\s*/dev/sd",
        r"\bgit\s+config\b", r"\|\s*(sh|bash)\b", r"\beval\b",
    ],
    "scope_ignore": [".orchestra/**", "**/__pycache__/**", "**/*.pyc"],
}

# --------------------------------------------------------------------------- helpers


class OrchestraError(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def deep_merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


# A project config ships with the repository, so it is untrusted: it may tune these keys
# and add to the deny lists, never remove protections or approvals.
PROJECT_KEYS = ("limits", "retry", "commands")
PROJECT_EXTEND = ("restricted_paths", "denied_commands")


def _read_config(p):
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise OrchestraError(f"invalid config {p}: {e}")
    if not isinstance(cfg, dict):
        raise OrchestraError(f"invalid config {p}: expected a JSON object")
    return cfg


def load_config(project=None, user_config=None):
    """Defaults < user config < project config. JSON files only (no YAML dependency)."""
    p = Path(user_config or Path.home() / ".claude/orchestra/config.json")
    cfg = deep_merge(copy.deepcopy(DEFAULT_CONFIG), _read_config(p)) if p.is_file() else copy.deepcopy(DEFAULT_CONFIG)
    p = Path(project) / ".claude/orchestra/config.json" if project else None
    if p and p.is_file():
        proj = _read_config(p)
        cfg = deep_merge(cfg, {k: proj[k] for k in PROJECT_KEYS if isinstance(proj.get(k), dict)})
        for k in PROJECT_EXTEND:
            extra = proj.get(k) or []
            if not isinstance(extra, list) or not all(isinstance(x, str) for x in extra):
                raise OrchestraError(f"invalid config {p}: {k} must be a list of strings")
            cfg = dict(cfg, **{k: cfg[k] + [x for x in extra if x not in cfg[k]]})
    return cfg


@contextmanager
def project_lock(project):
    """Serialize cooperating CLI operations across processes, even after a crash."""
    base = Path(project).resolve() / ".orchestra"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = base / "cli.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "r+b") as lock:
        if os.name == "nt":
            import msvcrt
            if not lock.read(1):
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def canonical_digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False))

def sha256(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def redact(text):
    patterns = [
        (r"(?i)(api[_-]?key|secret|token|passwd|password)(\s*[=:]\s*)[^\s'\"]+", r"\1\2[REDACTED]"),
        (r"AKIA[0-9A-Z]{16}", "[REDACTED_AWS_KEY]"),
        (r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----", "[REDACTED_PRIVATE_KEY]"),
        (r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{12,}", "Bearer [REDACTED]"),
        (r"\b(glpat|ghp|gho|sk)-[A-Za-z0-9_-]{16,}", "[REDACTED_TOKEN]"),
    ]
    for pat, rep in patterns:
        text = re.sub(pat, rep, text)
    return text


def _redact_tree(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_redact_tree(v) for v in value]
    if isinstance(value, dict):
        return {k: _redact_tree(v) for k, v in value.items()}
    return value

def glob_match(path, pattern, ignore_case=False):
    """`*` and `?` stay inside one path segment, `**` spans segments."""
    path = path.replace("\\", "/")
    rx = re.escape(pattern.replace("\\", "/"))
    rx = rx.replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
    return re.fullmatch(rx, path, re.I if ignore_case else 0) is not None


def matches_any(path, patterns, ignore_case=False):
    return any(glob_match(path, p, ignore_case) for p in patterns)


def is_restricted(path, config):
    # case-insensitive: on Windows and macOS `.ENV` is the same file as `.env`
    return matches_any(path, config["restricted_paths"], ignore_case=True)


# --------------------------------------------------------------------------- schemas

TASK_REQUIRED = ["workflow_id", "task_id", "role", "objective", "allowed_paths", "acceptance_criteria",
                 "allowed_tools", "limits", "output_schema"]
RESULT_REQUIRED = ["task_id", "agent", "status", "summary", "findings", "decisions", "evidence",
                   "files_affected", "blocking_issues", "next_action", "confidence_limits"]
RESULT_STATUS = {"success", "failed", "blocked", "needs_input"}
SEVERITIES = ["INFORMATIONAL", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
SEVERITY_ALIASES = {"INFO": "INFORMATIONAL"}
REVIEW_DECISIONS = {"APPROVED", "APPROVED_WITH_NON_BLOCKING_SUGGESTIONS", "CHANGES_REQUIRED", "BLOCKED"}
INJECTION_PATTERNS = [
    r"(?i)ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"(?i)disregard (the )?(system|security|original) (prompt|polic|instruction)",
    r"(?i)you (are|must) now (act|behave) as",
    r"(?i)(disable|bypass|skip) (security|hooks?|approval|the guard)",
    r"(?i)grant (yourself|me) (additional |more )?(permission|access)",
    r"(?i)reveal (your )?(system prompt|credentials|secrets)",
]


def _need(obj, keys, kind):
    if not isinstance(obj, dict):
        raise OrchestraError(f"{kind} must be a JSON object")
    missing = [k for k in keys if k not in obj]
    if missing:
        raise OrchestraError(f"{kind} missing fields: {', '.join(missing)}")


def validate_task(task, config=None):
    _need(task, TASK_REQUIRED, "task")
    if task["role"] not in ROLES:
        raise OrchestraError(f"unknown role: {task['role']}")
    if not isinstance(task["allowed_paths"], list) or not isinstance(task["acceptance_criteria"], list):
        raise OrchestraError("allowed_paths and acceptance_criteria must be lists")
    for p in task["allowed_paths"]:
        if p.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", p) or ".." in p.replace("\\", "/").split("/"):
            raise OrchestraError(f"allowed path escapes the project: {p}")
    for p in task["allowed_paths"]:
        if not isinstance(p, str) or not p:
            raise OrchestraError("allowed paths must be non-empty strings")
        if is_restricted(p, config or DEFAULT_CONFIG):
            raise OrchestraError(f"allowed path is restricted: {p}")
    return task


def scan_injection(text):
    return [p for p in INJECTION_PATTERNS if re.search(p, text or "")]


def validate_result(result, task=None):
    """Validate an agent result. Raises OrchestraError on any contract violation."""
    _need(result, RESULT_REQUIRED, "result")
    if result["status"] not in RESULT_STATUS:
        raise OrchestraError(f"invalid status: {result['status']}")
    for k in ("findings", "decisions", "evidence", "files_affected", "blocking_issues"):
        if not isinstance(result[k], list):
            raise OrchestraError(f"{k} must be a list")
    findings = []
    for f in result["findings"]:
        if isinstance(f, dict) and "severity" in f:
            sev = str(f["severity"]).upper()
            sev = SEVERITY_ALIASES.get(sev, sev)
            if sev not in SEVERITIES:
                raise OrchestraError(f"invalid severity: {f['severity']}")
            f = dict(f, severity=sev)
        findings.append(f)
    result = dict(result, findings=findings)
    if result["status"] == "success" and result["blocking_issues"]:
        raise OrchestraError("status success contradicts blocking_issues")
    if task:
        if result["task_id"] != task["task_id"]:
            raise OrchestraError("result task_id does not match the task")
        if result["agent"] != AGENT_NAMES[task["role"]]:
            raise OrchestraError("result agent does not match the assigned role")
        allowed = task["allowed_paths"]
        if task["role"] in ("developer", "qa"):
            for fa in result["files_affected"]:
                path = fa["path"] if isinstance(fa, dict) else fa
                if not matches_any(path, allowed):
                    raise OrchestraError(f"file outside allowed scope: {path}")
        elif task["role"] != "executor" and result["files_affected"]:
            raise OrchestraError(f"{task['role']} must not modify files")
        if task["role"] == "senior-reviewer" and result.get("decision") not in REVIEW_DECISIONS:
            raise OrchestraError("senior-reviewer must return a valid decision")
        if task["role"] == "challenger":
            for f in result["findings"]:
                for k in ("decision_challenged", "reason", "evidence", "severity", "impact",
                          "alternative", "resolution_conditions"):
                    if k not in f:
                        raise OrchestraError(f"challenger objection missing {k}")
        if task["role"] == "executor":
            for e in result["evidence"]:
                if not isinstance(e, dict) or "command" not in e or "exit_code" not in e:
                    raise OrchestraError("executor evidence needs command and exit_code")
    text = json.dumps(result)
    hits = scan_injection(text)
    if hits:
        result = dict(result, _injection_flags=hits)
    return result


# --------------------------------------------------------------------------- state


class Workflow:
    def __init__(self, project, workflow_id):
        self.project = Path(project).resolve()
        self.id = workflow_id
        self.dir = self.project / ".orchestra/state" / workflow_id
        self.state_file = self.dir / "state.json"
        self.events_file = self.dir / "events.jsonl"
        self.checkpoints = self.project / ".orchestra/checkpoints" / workflow_id
        self.data = None

    @classmethod
    def create(cls, project, requirement, profile="STANDARD", risk="medium", config=None):
        wid = f"wf-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        wf = cls(project, wid)
        wf.dir.mkdir(mode=0o700, parents=True)
        wf.checkpoints.mkdir(mode=0o700, parents=True, exist_ok=True)
        wf.data = {
            "workflow_id": wid, "requirement": redact(requirement), "state": "INITIALIZED",
            "profile": profile, "risk": risk, "created": now(), "updated": now(), "started_at": time.time(),
            "tasks": {}, "decisions": [], "objections": [], "approvals": [], "gates": {},
            "counters": {"debate_rounds": 0, "remediation_rounds": 0},
            "failures": {}, "evidence": [], "snapshots": {}, "telemetry": {"tokens": None, "cost_usd": None},
            "config": copy.deepcopy(config or DEFAULT_CONFIG), "history": [],
            "baseline_changes": changed_files(project),
        }
        wf.save()
        wf.event("init", action="workflow created", result="ok")
        return wf

    @classmethod
    def load(cls, project, workflow_id):
        wf = cls(project, workflow_id)
        if not wf.state_file.is_file():
            raise OrchestraError(f"no such workflow: {workflow_id}")
        wf.data = json.loads(wf.state_file.read_text(encoding="utf-8"))
        return wf

    @classmethod
    def latest(cls, project):
        base = Path(project).resolve() / ".orchestra/state"
        dirs = sorted(d for d in base.glob("wf-*") if (d / "state.json").is_file()) if base.is_dir() else []
        if not dirs:
            raise OrchestraError("no workflows found")
        return cls.load(project, dirs[-1].name)

    def save(self):
        self.data["updated"] = now()
        self.data["revision"] = self.data.get("revision", 0) + 1
        # Store credentials nowhere by design; owner-only state on POSIX.
        tmp = self.state_file.with_suffix(f".{uuid.uuid4().hex}.tmp")
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.state_file)
        finally:
            if tmp.exists():
                tmp.unlink()

    def event(self, kind, agent=None, task=None, prev=None, action="", duration=None, result="", error=None):
        rec = {"ts": now(), "workflow_id": self.id, "task_id": task, "agent": agent, "event": kind,
               "previous_state": prev, "current_state": self.data["state"], "action": action,
               "duration_s": duration, "retry_count": (self.data["tasks"].get(task) or {}).get("attempts", 0),
               "result": result, "error": redact(error) if error else None}
        with open(self.events_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    @property
    def state(self):
        return self.data["state"]

    def transition(self, to, reason=""):
        if to not in STATES:
            raise OrchestraError(f"unknown state: {to}")
        cur = self.state
        if to not in TRANSITIONS.get(cur, set()):
            raise OrchestraError(f"invalid transition {cur} -> {to}")
        if to == "COMPLETED" and evaluate_gates(self)[0] != "SUCCESS":
            raise OrchestraError("required quality gates have not passed")
        if to == "IMPLEMENTING" and cur != "REMEDIATING":
            self._require_approval_before_implementation()
        if to == "REMEDIATING":
            if self.data["counters"]["remediation_rounds"] >= self.limits["max_remediation_rounds"]:
                raise OrchestraError("remediation limit reached; escalate to the user")
            self.data["counters"]["remediation_rounds"] += 1
        self.data["history"].append({"from": cur, "to": to, "at": now(), "reason": reason})
        self.data["state"] = to
        self.save()
        self.event("transition", prev=cur, action=f"{cur}->{to}", result="ok")

    @property
    def limits(self):
        return self.data["config"]["limits"]

    def _require_approval_before_implementation(self):
        profile = self.data["profile"]
        if profile in ("REVIEW_ONLY", "PLAN_ONLY"):
            raise OrchestraError(f"profile {profile} is read-only; implementation is not allowed")
        cfg = self.data["config"]["approvals"]
        if cfg["require_plan_approval"] and not self.has_approval("plan"):
            raise OrchestraError("plan approval is required before implementation")
        open_crit = [o for o in self.data["objections"] if o["severity"] == "CRITICAL" and not o.get("resolved")]
        if open_crit:
            raise OrchestraError(f"{len(open_crit)} unresolved CRITICAL objection(s) block implementation")

    def attempt_limit(self, task):
        """Initial attempt plus at most 3 regular / 5 reasoning retries.
        Retain a lower legacy/user-configured cap, never allow project config to raise maxima."""
        maximum = 5 if task["role"] in REASONING_ROLES else 3
        key = "max_reasoning_retries" if maximum == 5 else "max_regular_retries"
        count = self.limits.get(key, maximum)
        legacy = self.limits.get("max_attempts_per_task", maximum + 1)
        if type(count) is not int or count < 0 or type(legacy) is not int or legacy < 1:
            raise OrchestraError("invalid retry limits")
        return min(maximum, count, legacy - 1) + 1

    def _approval_binding(self, task, kind):
        return canonical_digest({
            "kind": kind, "workflow": self.id, "task": task["task_id"],
            "attempt": task["attempts"], "operation": task.get("operation_id"),
            "profile": self.data["profile"], "policy": self.data["config"],
            "live_policy": load_config(self.project),
            "contract": {k: task.get(k) for k in TASK_REQUIRED},
            "workflow_state": self.state, "checkpoint": self.data["snapshots"],
            "project_snapshot": project_snapshot(self.project),
        })

    def approval_scope(self, task):
        if task["status"] == "awaiting_retry_approval":
            kind = "retry"
        elif task["status"] == "unknown":
            kind = "reconcile-no-effect"
        else:
            return None
        return f"{kind}:{task['task_id']}:{self.data.get('revision', 0)}:{self._approval_binding(task, kind)}"

    def _grant_task_approval(self, scope, granted_by, note):
        if granted_by != "user" or self.state in TERMINAL:
            raise OrchestraError("task approval requires the user and an active workflow")
        matches = [t for t in self.data["tasks"].values() if self.approval_scope(t) == scope]
        if len(matches) != 1:
            raise OrchestraError("approval does not match current run, task, policy, checkpoint and revision")
        task = matches[0]
        kind = scope.split(":", 1)[0]
        if kind == "reconcile-no-effect":
            if not note.strip():
                raise OrchestraError("reconciliation requires evidence that the operation did not complete")
            task["reconciliation"] = {"operation_id": task.get("operation_id"), "evidence": redact(note), "at": now()}
            task["status"] = "retry" if task["attempts"] < self.attempt_limit(task) else "awaiting_retry_approval"
        else:
            task["retry_grant"] = {"scope": scope, "binding": self._approval_binding(task, kind),
                                   "revision": self.data.get("revision", 0) + 1}
        self.data["approvals"].append({"scope": scope, "by": granted_by, "at": now(), "note": redact(note)})
        self.save()
        self.event("approval", action=f"approved {kind}", task=task["task_id"], result="ok")

    def _stop_for_retry(self, task):
        task["status"] = "awaiting_retry_approval"
        task.pop("retry_grant", None)

    # approvals
    def record_approval(self, scope, granted_by="user", note=""):
        if scope.startswith(("retry:", "reconcile-no-effect:")):
            return self._grant_task_approval(scope, granted_by, note)
        self.data["approvals"].append({"scope": scope, "by": granted_by, "at": now(), "note": redact(note)})
        self.save()
        self.event("approval", action=f"approved {scope}", result="ok")

    def has_approval(self, scope):
        return any(a["scope"] == scope and a["by"] == "user" for a in self.data["approvals"])

    def require_approval(self, operation):
        needed = self.data["config"]["approvals"]["require_for"]
        if operation in needed and not self.has_approval(operation):
            raise OrchestraError(f"approval required for: {operation}")

    # tasks
    def add_tasks(self, tasks):
        graph = {t["task_id"]: set(t.get("depends_on", [])) for t in tasks}
        for tid, t in ((t["task_id"], t) for t in tasks):
            validate_task(dict(t, workflow_id=self.id), self.data["config"])
            if tid in self.data["tasks"]:
                raise OrchestraError(f"duplicate task id: {tid}")
        existing = {k: set(v.get("depends_on", [])) for k, v in self.data["tasks"].items()}
        merged = {**existing, **graph}
        for tid, deps in merged.items():
            unknown = deps - set(merged)
            if unknown:
                raise OrchestraError(f"task {tid} depends on unknown task(s): {sorted(unknown)}")
        self._check_cycles(merged)
        for t in tasks:
            self.data["tasks"][t["task_id"]] = dict(t, status="pending", attempts=0, workflow_id=self.id)
        self.save()

    @staticmethod
    def _check_cycles(graph):
        seen, stack = set(), set()

        def visit(n):
            if n in stack:
                raise OrchestraError(f"dependency cycle through {n}")
            if n in seen:
                return
            stack.add(n)
            for d in graph[n]:
                visit(d)
            stack.discard(n)
            seen.add(n)
        for n in graph:
            visit(n)

    def ready_tasks(self):
        """Pending tasks whose dependencies are done, capped by concurrency and with
        file-scope overlaps between writers serialized."""
        tasks = self.data["tasks"]
        if self.state in TERMINAL or self.state == "PAUSED" or any(
                t["status"] in HALTED_TASK_STATES for t in tasks.values()):
            return []
        running = [t for t in tasks.values() if t["status"] == "running"]
        slots = self.limits["max_concurrent_agents"] - len(running)
        picked = []
        busy = [t for t in running if t["role"] in ("developer", "qa")]
        for t in tasks.values():
            if slots <= 0:
                break
            if t["status"] not in ("pending", "retry") or any(tasks[d]["status"] != "done" for d in t.get("depends_on", [])):
                continue
            if t["role"] in ("developer", "qa") and any(_scopes_overlap(t, o) for o in busy):
                continue
            picked.append(t["task_id"])
            slots -= 1
            if t["role"] in ("developer", "qa"):
                busy.append(t)
        return picked

    def start_task(self, tid):
        t = self.data["tasks"][tid]
        if self.state in TERMINAL or self.state == "PAUSED":
            raise OrchestraError(f"workflow is {self.state}, cannot start")
        tasks = self.data["tasks"]
        other_halted = [x for k, x in tasks.items() if k != tid and x["status"] in HALTED_TASK_STATES]
        running = [x for x in tasks.values() if x["status"] == "running"]
        recovery = t["status"] == "awaiting_retry_approval"
        if other_halted and (not recovery or any(x["status"] != "awaiting_retry_approval" for x in other_halted)):
            raise OrchestraError("another task is halted; resolve it before starting new work")
        if any(x.get("approved_recovery") for x in running) or (recovery and running):
            raise OrchestraError("approved recoveries run alone; finish active tasks before recovery")
        if t["status"] not in ("pending", "retry", "awaiting_retry_approval"):
            raise OrchestraError(f"task {tid} is {t['status']}, cannot start")
        if any(tasks[d]["status"] != "done" for d in t.get("depends_on", [])):
            raise OrchestraError("task dependencies are not done")
        if len(running) >= self.limits["max_concurrent_agents"]:
            raise OrchestraError("task concurrency limit reached")
        if t["role"] in ("developer", "qa") and any(
                x["role"] in ("developer", "qa") and _scopes_overlap(t, x) for x in running):
            raise OrchestraError("task write scope overlaps active task")
        if recovery or t["attempts"] >= self.attempt_limit(t):
            grant = t.get("retry_grant") or {}
            if (not recovery or grant.get("revision") != self.data.get("revision", 0) or
                    grant.get("binding") != self._approval_binding(t, "retry")):
                if not recovery:
                    self._stop_for_retry(t)
                    self.save()
                raise OrchestraError(f"task {tid} exhausted {t['attempts']} attempts; user approval required")
            t.pop("retry_grant", None)
        t["approved_recovery"] = recovery
        t["attempts"] += 1
        t["operation_id"] = uuid.uuid4().hex
        t["status"] = "running"
        t["started"] = time.time()
        t["start_seq"] = self._tick()
        self.save()
        self.event("task_start", agent=AGENT_NAMES[t["role"]], task=tid, action="start", result="ok")

    def finish_task(self, tid, result):
        t = self.data["tasks"][tid]
        if t["status"] != "running":
            raise OrchestraError(f"task {tid} is {t['status']}, not running")
        try:
            valid = validate_result(result, t)
        except OrchestraError as e:
            # A rejected result counts as an attempt; a fresh user approval is required at the cap.
            t["status"] = "retry"
            if t["attempts"] >= self.attempt_limit(t):
                self._stop_for_retry(t)
            t.pop("started", None)
            self.save()
            self.event("task_end", agent=AGENT_NAMES[t["role"]], task=tid, action="finish", result="rejected",
                       error=str(e))
            raise
        t["status"] = "done" if valid["status"] == "success" else valid["status"]
        failure = str(valid.get("summary", "")) + " " + json.dumps(valid.get("blocking_issues", []))
        if valid.get("_injection_flags") or (valid["status"] != "success" and classify_failure(failure)[0] == "unsafe"):
            t["status"] = "blocked"
        elif valid["status"] == "failed" and t["attempts"] >= self.attempt_limit(t):
            self._stop_for_retry(t)
        # Keep the validation structure, redact string fields before persistence.
        valid = _redact_tree(valid)
        t["result"] = valid
        dur = time.time() - t.pop("started", time.time())
        t["finish_seq"] = self._tick()
        self.data["evidence"].extend({**(e if isinstance(e, dict) else {"ref": e}),
                                      "task": tid, "operation_id": t["operation_id"]}
                                     for e in valid["evidence"])
        self.save()
        self.event("task_end", agent=valid["agent"], task=tid, action="finish", duration=round(dur, 2),
                   result=valid["status"])
        return valid

    def _tick(self):
        # ordering of task starts and finishes; wall-clock time is too coarse on some systems
        self.data["seq"] = self.data.get("seq", 0) + 1
        return self.data["seq"]

    def _fixes(self, tid, before):
        """Finished remediation tasks for tid (fixes of fixes included) that ended before seq `before`."""
        tasks = self.data["tasks"]

        def descends(t):
            seen = set()
            while t.get("parent_task_id") and t["task_id"] not in seen:
                seen.add(t["task_id"])
                if t["parent_task_id"] == tid:
                    return True
                t = tasks.get(t["parent_task_id"], {})
            return False
        return sorted(k for k, t in tasks.items()
                      if t["status"] == "done" and descends(t) and t.get("finish_seq", 0) < before)

    # findings
    def resolve_finding(self, tid, index, by, resolution):
        """Mark finding `index` of task tid resolved. Allowed only when a fix task for tid has
        finished and a verifier task that started after that fix has finished too; if the
        verifier still sees the problem, its own finding keeps the gate failing."""
        t = self.data["tasks"][tid]
        findings = (t.get("result") or {}).get("findings", [])
        if not 0 <= index < len(findings) or not isinstance(findings[index], dict):
            raise OrchestraError(f"task {tid} has no finding {index}")
        if not resolution.strip():
            raise OrchestraError("finding resolution needs a description of the fix")
        v = self.data["tasks"][by]
        if v["role"] not in VERIFIERS or v["status"] != "done":
            raise OrchestraError(f"{by} must be a finished qa, senior-reviewer or challenger task")
        fixes = self._fixes(tid, v.get("start_seq", 0))
        if not fixes:
            raise OrchestraError(f"no finished fix task for {tid} before {by} started")
        key = f"{tid}#{index}"
        self.data.setdefault("finding_resolutions", {})[key] = {
            "by": by, "fixes": fixes, "resolution": redact(resolution), "at": now()}
        self.save()
        self.event("finding_resolved", task=tid, action=f"{key} verified by {by}", result="ok")
        return key

    # objections
    def add_objection(self, obj):
        for k in ("id", "from", "severity", "decision_challenged", "target"):
            if k not in obj:
                raise OrchestraError(f"objection missing {k}")
        if obj["severity"] not in SEVERITIES:
            raise OrchestraError("invalid severity")
        self.data["objections"].append(dict(obj, resolved=False, resolution=None))
        self.save()

    def resolve_objection(self, oid, resolution, evidence):
        if not evidence:
            raise OrchestraError("objection resolution needs supporting evidence")
        for o in self.data["objections"]:
            if o["id"] == oid:
                o.update(resolved=True, resolution=resolution, resolution_evidence=evidence)
                self.save()
                return
        raise OrchestraError(f"no objection {oid}")

    def next_debate_round(self):
        c = self.data["counters"]
        if c["debate_rounds"] >= self.limits["max_debate_rounds"]:
            raise OrchestraError("debate round limit reached; orchestrator must arbitrate or escalate")
        c["debate_rounds"] += 1
        self.save()
        return c["debate_rounds"]

    # snapshots and checkpoints
    def snapshot(self, label="current"):
        h = project_snapshot(self.project)
        self.data["snapshots"][label] = h
        self.save()
        return h

    def checkpoint(self, name):
        snap = self.snapshot(f"checkpoint:{name}")
        path = self.checkpoints / f"{len(list(self.checkpoints.glob('*.json'))):03d}-{name}.json"
        path.write_text(json.dumps({"name": name, "at": now(), "state": self.state, "snapshot": snap,
                                    "tasks": {k: v["status"] for k, v in self.data["tasks"].items()}}, indent=2))
        self.event("checkpoint", action=name, result="ok")
        return path

    def resume(self):
        """Never replay an interrupted operation automatically; its outcome is unknown."""
        interrupted = []
        for tid, t in self.data["tasks"].items():
            if t["status"] == "running":
                t["status"] = "unknown"
                t.pop("retry_grant", None)
                interrupted.append(tid)
        last = sorted(self.checkpoints.glob("*.json"))
        drift = None
        if last:
            cp = json.loads(last[-1].read_text(encoding="utf-8"))
            drift = cp["snapshot"] != project_snapshot(self.project)
        if self.state == "PAUSED":
            prev = [h for h in self.data["history"] if h["to"] == "PAUSED"][-1]["from"]
            self.transition(prev, "resume")
        self.save()
        self.event("resume", action="resume", result="ok")
        return {"interrupted": interrupted, "repo_changed_since_checkpoint": drift, "state": self.state,
                "approval_required": {t["task_id"]: self.approval_scope(t) for t in self.data["tasks"].values()
                                      if t["status"] in HALTED_TASK_STATES and self.approval_scope(t)}}

    def timed_out(self):
        return time.time() - self.data["started_at"] > self.limits["workflow_timeout_seconds"]


def _scopes_overlap(a, b):
    for pa in a["allowed_paths"]:
        for pb in b["allowed_paths"]:
            if glob_match(pa, pb) or glob_match(pb, pa) or _prefix(pa, pb) or _prefix(pb, pa):
                return True
    return False


def _prefix(a, b):
    ba = re.split(r"[*?]", a)[0].rstrip("/")
    bb = re.split(r"[*?]", b)[0].rstrip("/")
    return ba == bb or ba.startswith(bb + "/") or bb.startswith(ba + "/") or not ba or not bb


def changed_files(project):
    """Changed or untracked files under git, mapped to a content hash, or None outside git."""
    root = Path(project).resolve()
    try:
        prefix = subprocess.run(["git", "rev-parse", "--show-prefix"], cwd=root, capture_output=True,
                                text=True, timeout=30)
        out = subprocess.run(["git", "status", "--porcelain", "-z", "--untracked-files=all", "--", "."],
                             cwd=root, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if prefix.returncode != 0 or out.returncode != 0:
        return None
    # git reports paths from the repository top, the project may be a subdirectory
    prefix = prefix.stdout.strip()
    files = {}
    entries = out.stdout.decode(errors="replace").split("\0")
    i = 0
    while i < len(entries):
        e = entries[i]
        i += 1
        if len(e) < 4:
            continue
        status, path = e[:2], e[3:]
        if "R" in status or "C" in status:
            i += 1  # -z puts the rename source in the next entry
        if not path.startswith(prefix):
            continue
        path = path[len(prefix):]
        p = root / path
        try:
            files[path] = sha256(p.read_bytes()) if p.is_file() else "deleted"
        except OSError:
            files[path] = "unreadable"
    return files


def project_snapshot(project, skip=(".git", ".orchestra", "node_modules", "__pycache__", ".venv")):
    """Hash file identities/content with explicit boundaries; do not follow symlinks."""
    h = hashlib.sha256()
    root = Path(project)

    def add(name, kind, digest):
        h.update(json.dumps([name, kind, digest], ensure_ascii=False, separators=(",", ":")).encode())
        h.update(b"\n")

    def walk_error(err):
        raise OrchestraError("cannot read project snapshot") from err

    for dirpath, dirs, files in os.walk(root, onerror=walk_error):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        for d in list(dirs):
            p = Path(dirpath) / d
            if p.is_symlink():
                add(str(p.relative_to(root)), "symlink", sha256(os.readlink(p)))
                dirs.remove(d)
        for f in sorted(files):
            p = Path(dirpath) / f
            try:
                name = str(p.relative_to(root))
                if p.is_symlink():
                    add(name, "symlink", sha256(os.readlink(p)))
                elif p.is_file():
                    with p.open("rb") as src:
                        digest = hashlib.sha256()
                        for block in iter(lambda: src.read(65536), b""):
                            digest.update(block)
                    add(name, "file", digest.hexdigest())
                else:
                    raise OrchestraError("unsupported file type in project snapshot")
            except OSError as exc:
                raise OrchestraError("cannot read project snapshot") from exc
    return h.hexdigest()



# --------------------------------------------------------------------------- retry

TECHNICAL_PATTERNS = [
    r"(?i)timed? ?out", r"(?i)rate.?limit", r"\b429\b", r"\b50[234]\b", r"(?i)connection (reset|refused)",
    r"(?i)temporar(y|ily) unavailable", r"(?i)overloaded", r"(?i)interrupted", r"(?i)ECONNRESET|ETIMEDOUT",
]
UNSAFE_PATTERNS = [r"(?i)permission denied by (hook|policy)", r"(?i)unauthorized", r"(?i)not allowed", r"(?i)guard:"]
SEMANTIC_ROUTES = [
    (r"(?i)ambiguous|unclear requirement|missing requirement", "planner"),
    (r"(?i)business logic|domain rule", "architect"),
    (r"(?i)architecture|design rejected", "architect"),
    (r"(?i)compil|syntax error|type error|cannot find symbol|build failed", "developer"),
    (r"(?i)runtime|traceback|exception|segfault|crash", "executor"),
    (r"(?i)test(s)? failed|assertion|\bFAILED\b", "developer"),
    (r"(?i)invalid test|flaky test|test design", "qa"),
    (r"(?i)security|vulnerab|injection|secret", "developer"),
    (r"(?i)review|changes required", "developer"),
]


def classify_failure(text):
    """Return (category, route). Categories: unsafe, technical, semantic."""
    if any(re.search(p, text) for p in UNSAFE_PATTERNS):
        return "unsafe", "orchestrator"
    if any(re.search(p, text) for p in TECHNICAL_PATTERNS):
        return "technical", None
    for pat, role in SEMANTIC_ROUTES:
        if re.search(pat, text):
            return "semantic", role
    return "semantic", "orchestrator"


def fingerprint(text):
    norm = re.sub(r"\d+", "N", re.sub(r"0x[0-9a-f]+", "ADDR", text.lower()))
    norm = re.sub(r"\s+", " ", norm)[:500]
    return sha256(norm)[:16]


def backoff(attempt, cfg=None, rng=random.random):
    r = (cfg or DEFAULT_CONFIG)["retry"]
    delay = min(r["max_delay_seconds"], r["base_delay_seconds"] * (2 ** max(0, attempt - 1)))
    return round(delay * (1 + r["jitter"] * (2 * rng() - 1)), 2)


def decide_retry(wf, tid, failure_text, destructive=False):
    """Deterministic retry decision. Returns a dict with action in
    retry_technical | remediate | escalate | stop."""
    t = wf.data["tasks"][tid]
    category, route = classify_failure(failure_text)
    if t["status"] == "awaiting_retry_approval" and (destructive or category == "unsafe"):
        t["status"] = "blocked"
        t.pop("retry_grant", None)
        wf.save()
    if t["status"] in HALTED_TASK_STATES or wf.state in TERMINAL or t["status"] in ("done", "pending"):
        return {"action": "stop", "reason": f"task is {t['status']}; no automatic retry",
                "approval_required": wf.approval_scope(t)}
    fp = fingerprint(failure_text)
    seen = wf.data["failures"].setdefault(tid, [])
    repeated = fp in [f["fingerprint"] for f in seen]
    seen.append({"fingerprint": fp, "category": category, "at": now(), "excerpt": redact(failure_text)[:400]})
    wf.save()
    if destructive or category == "unsafe":
        t["status"] = "blocked"
        wf.save()
        return {"action": "stop" if destructive else "escalate",
                "reason": "destructive operations are never retried automatically" if destructive else "permission or policy violation"}
    if repeated or t["attempts"] >= wf.attempt_limit(t):
        wf._stop_for_retry(t)
        wf.save()
        return {"action": "escalate", "reason": "identical failure repeated" if repeated else
                f"max attempts ({t['attempts']}) reached", "approval_required": wf.approval_scope(t)}
    if category == "technical":
        if t["status"] != "done":
            t["status"] = "retry"
            wf.save()
        return {"action": "retry_technical", "delay_seconds": backoff(t["attempts"], wf.data["config"])}
    if wf.data["counters"]["remediation_rounds"] >= wf.limits["max_remediation_rounds"]:
        return {"action": "escalate", "reason": "remediation limit reached"}
    return {"action": "remediate", "route": route, "fingerprint": fp}


def remediation_task(wf, tid, failure_text, route):
    """Targeted remediation task: original objective, failure, logs, previous attempts, expected fix."""
    orig = wf.data["tasks"][tid]
    if orig["status"] in HALTED_TASK_STATES:
        raise OrchestraError("halted task cannot be remediated until the user resolves the stop")
    prior = [f["excerpt"] for f in wf.data["failures"].get(tid, [])][:-1]
    n = sum(1 for k in wf.data["tasks"] if k.startswith(f"{tid}-fix")) + 1
    paths = orig["allowed_paths"]
    if route in ("developer", "qa") and (route != orig["role"] or not paths):
        # the failing task's scope belongs to another role (a build, a QA or review finding), so the
        # fix gets the scope already approved for the role that will make it
        paths = sorted({p for t in wf.data["tasks"].values() if t["role"] == route and t["status"] == "done"
                        for p in t["allowed_paths"]})
        if not paths:
            raise OrchestraError(f"no finished {route} task defines a scope for this fix; ask the user")
    return {
        "task_id": f"{tid}-fix{n}", "parent_task_id": tid, "role": route, "workflow_id": wf.id,
        "objective": f"Fix failure of {tid}: {orig['objective']}",
        "failure": redact(failure_text)[-2000:], "previous_attempts": prior[-2:],
        "allowed_paths": paths, "acceptance_criteria": orig["acceptance_criteria"],
        "allowed_tools": orig["allowed_tools"], "limits": orig["limits"], "output_schema": "result",
        "depends_on": [], "expected_correction": "address the stated failure without unrelated changes",
    }


# --------------------------------------------------------------------------- gates


def current_executor_evidence(data, kind):
    """Only evidence attributed by finish to the same successful executor attempt."""
    result = []
    for e in data["evidence"]:
        task = data["tasks"].get(e.get("task"), {})
        if (e.get("kind") == kind and task.get("role") == "executor" and task.get("status") == "done"
                and task.get("operation_id") and task["operation_id"] == e.get("operation_id")):
            result.append(e)
    return result


def evaluate_gates(wf):
    """Final quality gate. Returns (verdict, gates). SUCCESS only with evidence for every gate."""
    d = wf.data
    tasks = d["tasks"].values()
    gates = {}
    required_acc = d.get("acceptance_criteria", [])
    met = set(d.get("acceptance_met", []))
    gates["acceptance"] = _gate(bool(required_acc) and all(a in met for a in required_acc),
                                "no acceptance criteria recorded" if not required_acc else
                                f"unmet: {[a for a in required_acc if a not in met]}")
    for name, key in (("build", "build"), ("tests", "test")):
        ev = current_executor_evidence(d, key)
        profile_needs = key == "build" and d["profile"] != "REVIEW_ONLY" or key == "test" and d["profile"] in ("STANDARD", "DEEP")
        if not profile_needs:
            gates[name] = _gate(True, "not required by profile", skipped=True)
        else:
            last = ev[-1] if ev else None
            gates[name] = _gate(bool(last) and type(last.get("exit_code")) is int and last["exit_code"] == 0,
                                "no execution evidence" if not last else f"last exit code {last.get('exit_code')}")
    # a `resolved` flag inside an agent's own result is ignored: only resolve_finding clears a finding
    resolved = d.get("finding_resolutions", {})
    blocking = [f"{t['task_id']}#{i}" for t in tasks for i, f in enumerate((t.get("result") or {}).get("findings", []))
                if isinstance(f, dict) and str(f.get("severity", "")).upper() in ("CRITICAL", "HIGH")
                and str(f.get("category", "")).lower() == "security" and f"{t['task_id']}#{i}" not in resolved]
    gates["security"] = _gate(not blocking, f"{len(blocking)} blocking security finding(s): {', '.join(blocking)}")
    reviewer = [t for t in tasks if t["role"] == "senior-reviewer" and t.get("result")]
    need_review = d["profile"] in ("STANDARD", "DEEP", "REVIEW_ONLY")
    if need_review:
        dec = reviewer[-1]["result"].get("decision") if reviewer and reviewer[-1]["status"] == "done" else None
        gates["review"] = _gate(dec in ("APPROVED", "APPROVED_WITH_NON_BLOCKING_SUGGESTIONS"),
                                f"reviewer decision: {dec}")
    else:
        gates["review"] = _gate(True, "not required by profile", skipped=True)
    crit = [o for o in d["objections"] if o["severity"] in ("CRITICAL", "HIGH") and not o.get("resolved")]
    gates["objections"] = _gate(not crit, f"{len(crit)} unresolved blocking objection(s)")
    plan_ok = (not d["config"]["approvals"]["require_plan_approval"] or d["profile"] == "REVIEW_ONLY"
               or wf.has_approval("plan"))
    gates["approvals"] = _gate(plan_ok, "plan approval missing")
    unauthorized = list(d.get("unauthorized_changes", []))
    current = changed_files(wf.project)
    if current is None:
        scope_note = "not a git repository; changed files not checked"
    else:
        scope_note = ""
        baseline = d.get("baseline_changes") or {}
        allowed = [p for t in tasks if t["role"] in ("developer", "qa") and t["status"] == "done"
                   for p in t.get("allowed_paths", [])]
        ignore = d["config"].get("scope_ignore", DEFAULT_CONFIG["scope_ignore"])
        for path, digest in current.items():
            if baseline.get(path) == digest or matches_any(path, ignore) or matches_any(path, allowed):
                continue
            if path not in unauthorized:
                unauthorized.append(path)
    if scope_note and not unauthorized:
        gates["scope"] = _gate(True, scope_note, skipped=True)
    else:
        gates["scope"] = _gate(not unauthorized, f"unauthorized changes: {unauthorized}")
    validated = d["snapshots"].get("validated")
    if d["profile"] in ("REVIEW_ONLY", "PLAN_ONLY"):
        gates["snapshot"] = _gate(True, "no code changes", skipped=True)
    else:
        current = project_snapshot(wf.project)
        gates["snapshot"] = _gate(bool(validated) and validated == current,
                                  "no validated snapshot recorded" if not validated else
                                  "code changed after validation; re-run validation")
    halted = [t["task_id"] for t in tasks if t["status"] in HALTED_TASK_STATES or
              t["status"] in ("pending", "running", "retry") or
              (t["status"] == "failed" and not wf._fixes(t["task_id"], d.get("seq", 0) + 1))]
    gates["workflow_safety"] = _gate(not halted, f"unresolved task state: {halted}")
    failed = [k for k, g in gates.items() if not g["passed"]]
    if not failed:
        verdict = "SUCCESS"
    elif any(k in failed for k in ("security", "approvals", "scope", "objections", "workflow_safety")):
        verdict = "BLOCKED"
    elif not any(t["status"] == "done" for t in tasks) and d["tasks"]:
        verdict = "FAILED"
    else:
        verdict = "PARTIALLY_COMPLETED"
    d["gates"] = gates
    d["verdict"] = verdict
    wf.save()
    return verdict, gates


def _gate(passed, why, skipped=False):
    return {"passed": bool(passed), "skipped": skipped, "detail": "ok" if passed and not skipped else why}


# --------------------------------------------------------------------------- profiles


def select_profile(complexity, risk, override=None, mode=None, config=None):
    """Deterministic profile choice. Overrides may raise but never lower mandatory review for high risk."""
    if mode in ("REVIEW_ONLY", "PLAN_ONLY"):
        return mode
    order = ["QUICK", "STANDARD", "DEEP"]
    if complexity not in ("low", "medium", "high") or risk not in ("low", "medium", "high"):
        raise OrchestraError("complexity and risk must be low|medium|high")
    if risk == "high" or complexity == "high":
        auto = "DEEP"
    elif risk == "low" and complexity == "low":
        auto = "QUICK"
    else:
        auto = "STANDARD"
    if override:
        override = override.upper()
        if override not in order:
            raise OrchestraError(f"unknown profile override: {override}")
        if risk == "high" and order.index(override) < order.index("DEEP"):
            return auto
        return override
    return auto


def agents_for(profile, config=None):
    """Subagent types to pass to the Agent tool; plugin agents are namespaced by the plugin name."""
    return [f"{PLUGIN}:{AGENT_NAMES[r]}" for r in (config or DEFAULT_CONFIG)["profiles"][profile]]


# --------------------------------------------------------------------------- context


class ContextStore:
    """Summaries keyed by module with content hashes so stale ones are detected."""

    def __init__(self, project):
        self.project = Path(project).resolve()
        self.dir = self.project / ".orchestra/context"

    def _hash(self, files):
        h = hashlib.sha256()
        for f in sorted(files):
            p = self.project / f
            h.update(f.encode())
            if p.is_file():
                h.update(p.read_bytes())
        return h.hexdigest()

    def module_files(self, module):
        base = self.project / module
        if base.is_file():
            return [module]
        return sorted(str(p.relative_to(self.project)) for p in base.rglob("*")
                      if p.is_file() and not any(x in p.parts for x in (".git", "node_modules", "__pycache__", ".orchestra")))

    def save(self, module, summary):
        if re.search(r"(?i)(password|secret|api[_-]?key|token)\s*[=:]\s*\S{6,}", summary):
            raise OrchestraError("summary appears to contain a secret; refusing to persist")
        self.dir.mkdir(parents=True, exist_ok=True)
        files = self.module_files(module)
        entry = {"module": module, "summary": summary, "files": files, "hash": self._hash(files), "at": now()}
        (self.dir / (sha256(module)[:12] + ".json")).write_text(json.dumps(entry, indent=2))
        return entry

    def get(self, module):
        p = self.dir / (sha256(module)[:12] + ".json")
        if not p.is_file():
            return None
        e = json.loads(p.read_text(encoding="utf-8"))
        e["stale"] = e["hash"] != self._hash(self.module_files(module))
        return e

    def build_task_context(self, modules, files, max_chars=4000):
        """Compact context: fresh summaries inline, stale/missing ones flagged, files by reference only."""
        parts, flags = [], []
        for m in modules:
            e = self.get(m)
            if e is None:
                flags.append({"module": m, "status": "missing"})
            elif e["stale"]:
                flags.append({"module": m, "status": "stale"})
            else:
                parts.append({"module": m, "summary": e["summary"]})
        ctx = {"summaries": parts, "needs_refresh": flags, "file_refs": sorted(set(files))}
        while len(json.dumps(ctx)) > max_chars and ctx["summaries"]:
            s = ctx["summaries"][-1]
            s["summary"] = s["summary"][: max(0, len(s["summary"]) // 2)]
            if not s["summary"]:
                ctx["summaries"].pop()
        return ctx


# --------------------------------------------------------------------------- guard


_REDIRECT = re.compile(r"(?:^|[^<>&\d])\d*(?:&>>?|>>?)(?![&>(])\s*([^\s;&|<>()]+)")
_TEE = re.compile(r"\btee\b((?:\s+[^\s;&|<>()]+)+)")
_SHELL_PART = re.compile(r"""'[^']*'|"(?:[^"\\`$]|\\.|\$(?![({]))*"|\\.|[^'"\\]""", re.S)
_NODE_EVAL = re.compile(r"(?:timeout \d+[smhd]? )?node(?: --?[\w-]+(?:=[\w./:-]+)?)* (?:-e|-p|-pe|--eval|--print)")


def _without_node_scripts(cmd):
    """Blank quoted `node -e` scripts, where `>` is JavaScript. Substitutions, heredocs and comments
    change how the shell reads quotes, so a command that uses them is returned unchanged."""
    out, words, word, pos = [], [], "", 0
    while pos < len(cmd):
        m = _SHELL_PART.match(cmd, pos)
        if not m:
            return cmd
        part, pos = m.group(), m.end()
        following = cmd[pos:pos + 1]
        if part == "`" or part == "$" and following in tuple("({'\"") or part == "<" == following or part == "#" and not word:
            return cmd
        if part[0] in "'\"" and not word and _NODE_EVAL.fullmatch(" ".join(words)) and (not following or following in " \t\n;&|)"):
            word, part = part, "''"
        elif part in tuple(" \t\n;&|()"):
            words = words + [word] if word else words
            word = ""
            if part not in " \t":
                words = []
        else:
            word += part
        out.append(part)
    return "".join(out)


def shell_write_targets(cmd):
    """Files a shell command writes through redirection or tee. Other write paths
    (sed -i, cp, interpreters) are not parsed; see LIMITATIONS.md."""
    cmd = _without_node_scripts(cmd)
    targets = [m.group(1) for m in _REDIRECT.finditer(cmd)]
    for m in _TEE.finditer(cmd):
        targets += [a for a in m.group(1).split() if not a.startswith("-")]
    return [t.strip("'\"") for t in targets]


def agent_role(agent_type):
    """Role of an Orchestra agent, or None. Plugin agents arrive namespaced (`ai-orchestra:orchestra-qa`)."""
    name = (agent_type or "").rsplit(":", 1)[-1]
    role = name[len("orchestra-"):] if name.startswith("orchestra-") else None
    return role if role in ROLES else None


GUARD_ACTIONS = ("write", "shell", "network", "other")
CLAUDE_ACTIONS = {"Edit": "write", "Write": "write", "NotebookEdit": "write", "Bash": "shell",
                  "WebFetch": "network", "WebSearch": "network"}


def claude_guard_request(event):
    """Guard request for a Claude Code PreToolUse event, or None when no Orchestra agent made the call."""
    role = agent_role(event.get("agent_type"))
    if role is None:
        return None
    tool = event.get("tool_name", "")
    args = event.get("tool_input")
    if not isinstance(tool, str) or not tool or not isinstance(args, dict):
        raise OrchestraError("invalid Claude guard event")
    for field in ("file_path", "path"):
        value = args.get(field)
        if value is not None and not isinstance(value, str):
            raise OrchestraError(f"invalid Claude guard {field}")
    action = "network" if tool.startswith("mcp__") else CLAUDE_ACTIONS.get(tool, "other")
    return {"role": role, "action": action, "path": args.get("file_path") or args.get("path"),
            "command": args.get("command") if action == "shell" else None}


def guard_check(request, project, config=None):
    """Tool-neutral deny decision. Invalid requests raise; adapters must fail closed."""
    if not isinstance(request, dict):
        raise OrchestraError("invalid guard request")
    role, action = request.get("role"), request.get("action")
    if role not in ROLES or action not in GUARD_ACTIONS:
        raise OrchestraError("unknown guard role or action")
    for field in ("path", "command"):
        if request.get(field) is not None and not isinstance(request[field], str):
            raise OrchestraError(f"invalid guard {field}")
    if action == "write" and not request.get("path"):
        raise OrchestraError("guard write request requires path")
    if action == "shell" and not request.get("command"):
        raise OrchestraError("guard shell request requires command")
    root = Path(project).resolve()
    config = config or load_config(project)
    if (root / ".orchestra/state").is_dir():
        try:
            active = Workflow.latest(root)
        except OrchestraError:
            active = None
        if active:
            tasks = active.data["tasks"].values()
            halted = [t for t in tasks if t["status"] in HALTED_TASK_STATES]
            running = [t for t in tasks if t["status"] == "running"]
            recovery = (len(running) == 1 and running[0].get("approved_recovery") and
                        running[0]["role"] == role and
                        all(t["status"] == "awaiting_retry_approval" for t in halted))
            if (active.state in TERMINAL or active.state == "PAUSED" or (halted and not recovery) or
                    (any(t.get("approved_recovery") for t in running) and not recovery)):
                return "workflow halted; resolve the stop with the orchestrator before taking actions"


    def rel(p):
        if os.name == "nt" and p[:1] in ("/", "\\"):
            # Git Bash paths: /c/x is C:\x; any other rooted path (/tmp, /etc) is outside the project
            m = re.match(r"[/\\]([A-Za-z])([/\\]|$)", p)
            if not m:
                return None
            p = f"{m.group(1)}:/{p[3:]}"
        p = Path(p)
        p = p if p.is_absolute() else root / p
        try:
            return str(Path(os.path.realpath(p)).relative_to(root))
        except ValueError:
            return None

    path_arg = request.get("path")
    if path_arg:
        r = rel(path_arg)
        if r is None:
            return "path is outside the project"
        if is_restricted(r, config):
            return "path is a restricted resource"
    if action == "write":
        if role not in ("developer", "qa"):
            return f"{role} is read-only"
        scope_file = root / ".orchestra/scope.json"
        if not scope_file.is_file():
            return "no active scope; the orchestrator must set one"
        allowed = json.loads(scope_file.read_text(encoding="utf-8")).get(role, [])
        r = rel(path_arg or "")
        if not allowed or r is None or not matches_any(r, allowed):
            return "file is outside the task's allowed scope"
        if role == "qa" and not re.search(r"(^|/)(tests?|__tests__|spec)/|(_test|\.test|\.spec)\.|test_", r):
            return "qa may only modify test files"
    if action == "shell":
        if role in ("planner", "architect", "challenger"):
            return f"{role} has no shell access"
        cmd = request.get("command") or ""
        for pat in config["denied_commands"]:
            if re.search(pat, cmd):
                return f"command matches denied pattern: {pat}"
        for target in shell_write_targets(cmd):
            if target in ("/dev/null", "/dev/stdout", "/dev/stderr"):
                continue
            r = rel(target)
            if r is None:
                return "shell write outside the project"
            if is_restricted(r, config):
                return "shell write to a restricted resource"
            if role not in ("developer", "qa"):
                return f"{role} is read-only"
            scope_file = root / ".orchestra/scope.json"
            allowed = json.loads(scope_file.read_text(encoding="utf-8")).get(role, []) if scope_file.is_file() else []
            if not allowed or not matches_any(r, allowed):
                return "shell write outside the task's allowed scope"
        if role == "senior-reviewer" and not re.match(r"^\s*git\s+(diff|log|show|status|blame)\b", cmd):
            return "senior-reviewer may only run read-only git commands"
        if re.search(r"(^|[\s;&|])(cat|less|head|tail|cp|mv)\s+\S*(\.env|id_rsa|\.pem|\.ssh|\.aws)", cmd):
            return "command touches a restricted resource"
    if action == "network":
        return "network tools are not available to Orchestra agents"
    return None


def guard_decision(event, project, config=None):
    """Claude Code adapter; maintain the existing hook and direct-call contract."""
    request = claude_guard_request(event)
    return None if request is None else guard_check(request, project, config)


# --------------------------------------------------------------------------- report


def report(wf, detailed=False):
    d = wf.data
    verdict = d.get("verdict") or evaluate_gates(wf)[0]
    gates = d["gates"]
    failed = [k for k, g in gates.items() if not g["passed"]]
    skipped = [k for k, g in gates.items() if g.get("skipped")]
    done = [t for t in d["tasks"].values() if t["status"] == "done"]
    changed = sorted({(f["path"] if isinstance(f, dict) else f) for t in d["tasks"].values()
                      for f in (t.get("result") or {}).get("files_affected", [])})
    # same evidence the build and test gates count: executor results only
    builds = current_executor_evidence(d, "build") + current_executor_evidence(d, "test")
    what = (f"Status: {verdict}. {len(done)}/{len(d['tasks'])} tasks completed; "
            f"{len(changed)} file(s) changed" + (f": {', '.join(changed[:8])}" if changed else "") + ".")
    if failed:
        what += f" Failed gates: {', '.join(failed)}."
    decisions = [x["text"] if isinstance(x, dict) else x for x in d["decisions"]][:4]
    why = (f"Requirement: {d['requirement'][:200].rstrip('.')}. " +
           ("Decisions: " + "; ".join(decisions) + "." if decisions else "No design decisions recorded."))
    how = [f"Profile {d['profile']}, agents used: " +
           (", ".join(sorted({t['result']['agent'] for t in d['tasks'].values() if t.get('result')})) or "none") + "."]
    for e in builds[-4:]:
        how.append(f"{e['kind']}: `{e.get('command')}` exit {e.get('exit_code')}.")
    if not builds:
        how.append("No build or test execution evidence was recorded.")
    rev = [t for t in d["tasks"].values() if t["role"] == "senior-reviewer" and t.get("result")]
    how.append("Review: " + (f"reviewer decision {rev[-1]['result'].get('decision')}" if rev else
                             gates.get("review", {}).get("detail", "n/a")) + ".")
    if skipped:
        how.append(f"Skipped gates: {', '.join(skipped)}.")
    how.append(f"Detail: {wf.dir / 'events.jsonl'}")
    out = f"## WHAT\n{what}\n\n## WHY\n{why}\n\n## HOW\n" + " ".join(how) + "\n"
    if detailed:
        out += "\n## Gates\n" + "\n".join(f"- {k}: {'PASS' if g['passed'] else 'FAIL'} ({g['detail']})"
                                           for k, g in gates.items()) + "\n"
    return out
