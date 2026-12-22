"""PreToolUse hook for Orchestra subagents. Adds restrictions only; it never returns "allow".
Any internal error exits 2 (fail closed)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orchestra_lib as lib  # noqa: E402


def main(stdin=None, stdout=None):
    stdout = stdout or sys.stdout
    try:
        # Claude Code sends UTF-8; the Windows console code page would garble non-ASCII paths
        event = json.loads(stdin.read() if stdin else sys.stdin.buffer.read().decode("utf-8"))
        if event.get("hook_event_name") == "PreToolUse":
            reason = lib.guard_decision(event, event.get("cwd") or ".")
            if reason:
                json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                  "permissionDecisionReason": f"Orchestra guard: {reason}"}}, stdout)
        return 0
    except Exception as e:
        print(f"Orchestra guard could not evaluate this action: {type(e).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
