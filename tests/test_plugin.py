import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/orchestra/scripts"
sys.path.insert(0, str(SCRIPTS))
import orchestra_lib as lib  # noqa: E402

READ_ONLY = {"planner", "architect", "challenger"}
HELPERS = ["workflow-state", "validate-result", "retry-controller", "report-generator", "context-manager", "approve"]
BASH = shutil.which("bash")
if BASH and "system32" in BASH.lower():
    BASH = None  # the WSL launcher, not Git Bash


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, path
    return m.group(1), text[m.end():]


class TestManifests(unittest.TestCase):
    def test_plugin_and_marketplace(self):
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["name"], lib.PLUGIN)
        self.assertRegex(plugin["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(plugin["license"], "Apache-2.0")
        entry = [p for p in market["plugins"] if p["name"] == lib.PLUGIN]
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry[0]["source"], "./")
        self.assertEqual(entry[0]["version"], plugin["version"])
        self.assertIn("name", market["owner"])

    def test_hook_runs_the_guard_for_every_tool(self):
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        self.assertEqual(len(hooks), 1)
        self.assertEqual(hooks[0]["matcher"], ".*")
        cmd = hooks[0]["hooks"][0]
        self.assertEqual((cmd["type"], cmd["shell"]), ("command", "bash"))
        self.assertEqual(cmd["onFailure"], "block")
        self.assertIn('"${CLAUDE_PLUGIN_ROOT}/hooks/guard.sh"', cmd["command"])
        self.assertTrue((ROOT / "hooks/guard.sh").is_file())

    def test_scripts_are_executable_in_git(self):
        out = subprocess.run(["git", "ls-files", "-s", "hooks", "skills/orchestra/scripts"], cwd=ROOT,
                             capture_output=True, text=True)
        if out.returncode != 0 or not out.stdout:
            self.skipTest("not a git checkout")
        modes = {line.split("\t")[1]: line.split()[0] for line in out.stdout.splitlines()}
        for f in ["hooks/guard.sh"] + [f"skills/orchestra/scripts/{h}" for h in HELPERS]:
            self.assertEqual(modes.get(f), "100755", f)


class TestAgentDefinitions(unittest.TestCase):
    def test_seven_agents_least_privilege(self):
        files = sorted((ROOT / "agents").glob("orchestra-*.md"))
        self.assertEqual([f.stem for f in files], sorted(lib.AGENT_NAMES.values()))
        for f in files:
            fm, body = frontmatter(f)
            role = f.stem.replace("orchestra-", "")
            self.assertIn(f"name: {f.stem}", fm)
            tools = re.search(r"^tools: (.*)$", fm, re.M).group(1).split(", ")
            self.assertNotIn("Agent", tools, f)
            self.assertNotIn("WebFetch", tools)
            if role in READ_ONLY:
                self.assertEqual(set(tools), {"Read", "Grep", "Glob"}, f)
            if role in ("executor", "senior-reviewer", "planner", "architect", "challenger"):
                self.assertNotIn("Edit", tools)
                self.assertNotIn("Write", tools)
            # plugin agents ignore these fields; the guard is registered in hooks/hooks.json
            for field in ("hooks:", "permissionMode:", "mcpServers:"):
                self.assertNotIn(field, fm, f)
            self.assertRegex(fm, r"maxTurns: \d+")
            self.assertRegex(fm, r"model: (sonnet|opus|haiku)")
            self.assertIn("untrusted", body)

    def test_strong_models_for_judgement_roles(self):
        for r in ("architect", "challenger", "senior-reviewer"):
            self.assertIn("model: opus", frontmatter(ROOT / f"agents/orchestra-{r}.md")[0])

    def test_skill_frontmatter(self):
        fm, body = frontmatter(ROOT / "skills/orchestra/SKILL.md")
        self.assertIn("name: orchestra", fm)
        self.assertIn("disable-model-invocation: true", fm)
        self.assertLess(len(body.splitlines()), 500)
        for ref in re.findall(r"\]\((references/[^)]+)\)", body):
            self.assertTrue((ROOT / "skills/orchestra" / ref).is_file(), ref)
        allowed = re.search(r"^allowed-tools: (.*)$", fm, re.M).group(1)
        for h in re.findall(r'scripts/([\w-]+)"', allowed):
            self.assertTrue((SCRIPTS / h).is_file(), h)
        # approvals must reach the user as a permission prompt
        self.assertNotIn("scripts/approve", allowed)
        self.assertIn("scripts/approve plan", body)


@unittest.skipUnless(BASH, "bash not found")
class TestLaunchers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = Path(self.tmp.name)
        self.env = dict(os.environ, ORCHESTRA_PYTHON=sys.executable)

    def tearDown(self):
        self.tmp.cleanup()

    def bash(self, script, *args, stdin="", env=None):
        return subprocess.run([BASH, script.as_posix(), *args], input=stdin.encode(), capture_output=True,
                              env=env or self.env, cwd=self.proj)

    def event(self, agent, tool="Write", **inp):
        return json.dumps({"hook_event_name": "PreToolUse", "agent_type": agent, "tool_name": tool,
                           "tool_input": inp or {"file_path": "src/a.py"}, "cwd": str(self.proj)})

    def test_guard_denies_orchestra_agents(self):
        p = self.bash(ROOT / "hooks/guard.sh", stdin=self.event("ai-orchestra:orchestra-planner"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_guard_launcher_allows_no_extra_permission_and_denies_mcp(self):
        allowed = self.bash(ROOT / "hooks/guard.sh", stdin=self.event("ai-orchestra:orchestra-executor", "Bash", command="python -m unittest"))
        self.assertEqual((allowed.returncode, allowed.stdout), (0, b""), allowed.stderr)
        denied = self.bash(ROOT / "hooks/guard.sh", stdin=self.event("ai-orchestra:orchestra-qa", "mcp__local__query", query="synthetic"))
        self.assertEqual(denied.returncode, 0, denied.stderr)
        self.assertEqual(json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_guard_launcher_rejects_malformed_known_agent_input(self):
        event = json.loads(self.event("ai-orchestra:orchestra-qa", "Read"))
        event["tool_input"] = []
        bad = self.bash(ROOT / "hooks/guard.sh", stdin=json.dumps(event))
        self.assertEqual((bad.returncode, bad.stdout), (2, b""), bad.stderr)
        event["tool_name"], event["tool_input"] = "Glob", {}
        good = self.bash(ROOT / "hooks/guard.sh", stdin=json.dumps(event))
        self.assertEqual((good.returncode, good.stdout), (0, b""), good.stderr)

    @unittest.skipUnless(os.name == "nt", "backslash paths only reach the hook on Windows")
    def test_guard_with_backslash_plugin_root(self):
        script = str(ROOT / "hooks/guard.sh").replace("/", "\\")
        p = subprocess.run([BASH, "-c", f'bash "{script}"'], input=self.event("ai-orchestra:orchestra-planner").encode(),
                           capture_output=True, env=self.env, cwd=self.proj)
        self.assertEqual(json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"], "deny", p.stderr)

    def test_guard_ignores_other_agents(self):
        p = self.bash(ROOT / "hooks/guard.sh", stdin=self.event("general-purpose"))
        self.assertEqual((p.returncode, p.stdout), (0, b""))

    def test_guard_fails_closed_without_python(self):
        env = {"PATH": str(self.proj), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        p = self.bash(ROOT / "hooks/guard.sh", stdin=self.event("ai-orchestra:orchestra-qa", "Read"), env=env)
        self.assertEqual(p.returncode, 2)
        self.assertIn(b"Python 3.10+ not found", p.stderr)
        p = self.bash(ROOT / "hooks/guard.sh", stdin=self.event("general-purpose", "Bash", command="orchestra-x"), env=env)
        self.assertEqual(p.returncode, 0)

    def test_helpers_run_and_approve_is_separate(self):
        p = self.bash(SCRIPTS / "workflow-state", "init", "demo", "--complexity", "low", "--risk", "low")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("ai-orchestra:orchestra-developer", json.loads(p.stdout)["agents"])
        p = self.bash(SCRIPTS / "workflow-state", "approve", "plan")
        self.assertEqual(p.returncode, 1)
        p = self.bash(SCRIPTS / "workflow-state", "--tool", "approve", "plan")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.bash(SCRIPTS / "approve", "plan").returncode, 0)
        self.assertIn(b"WHAT", self.bash(SCRIPTS / "report-generator").stdout)


if __name__ == "__main__":
    unittest.main()
