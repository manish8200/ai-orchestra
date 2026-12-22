import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skill/orchestra/scripts"))
import orchestra_lib as lib  # noqa: E402

READ_ONLY = {"planner", "architect", "challenger"}


def frontmatter(path):
    text = path.read_text()
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, path
    return m.group(1), text[m.end():]


class TestAgentDefinitions(unittest.TestCase):
    def test_seven_agents_with_guard_and_least_privilege(self):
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
            self.assertIn("guard.py", fm)
            self.assertRegex(fm, r"maxTurns: \d+")
            self.assertRegex(fm, r"model: (sonnet|opus|haiku)")
            self.assertIn("untrusted", body)

    def test_strong_models_for_judgement_roles(self):
        for r in ("architect", "challenger", "senior-reviewer"):
            self.assertIn("model: opus", frontmatter(ROOT / f"agents/orchestra-{r}.md")[0])

    def test_skill_frontmatter(self):
        fm, body = frontmatter(ROOT / "skill/orchestra/SKILL.md")
        self.assertIn("name: orchestra", fm)
        self.assertIn("disable-model-invocation: true", fm)
        self.assertLess(len(body.splitlines()), 500)
        for ref in re.findall(r"\]\((references/[^)]+)\)", body):
            self.assertTrue((ROOT / "skill/orchestra" / ref).is_file(), ref)


class TestInstall(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.claude = self.home / ".claude"
        self.claude.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def run_py(self, action, *args):
        return subprocess.run([sys.executable, "-I", str(ROOT / "install.py"), action,
                               "--claude-dir", str(self.claude), *args], capture_output=True, text=True)

    def test_install_preserves_existing_and_uninstalls_cleanly(self):
        (self.claude / "settings.json").write_text('{"a": 1}')
        (self.claude / "agents").mkdir()
        (self.claude / "agents/mine.md").write_text("mine")
        (self.claude / "skills/other").mkdir(parents=True)
        (self.claude / "skills/other/SKILL.md").write_text("other")
        before = {p.relative_to(self.claude) for p in self.claude.rglob("*")}
        self.assertEqual(self.run_py("install").returncode, 0)
        self.assertEqual((self.claude / "settings.json").read_text(), '{"a": 1}')
        agent = (self.claude / "agents/orchestra-developer.md").read_text()
        self.assertIn(str(self.home), agent)
        self.assertNotIn("__HOME__", agent)
        self.assertEqual(self.run_py("uninstall").returncode, 0)
        after = {p.relative_to(self.claude) for p in self.claude.rglob("*")}
        self.assertEqual(before, after)
        self.assertEqual((self.claude / "agents/mine.md").read_text(), "mine")

    def test_refuses_to_overwrite_foreign_file(self):
        (self.claude / "agents").mkdir()
        (self.claude / "agents/orchestra-planner.md").write_text("someone else's")
        p = self.run_py("install")
        self.assertEqual(p.returncode, 1)
        self.assertEqual((self.claude / "agents/orchestra-planner.md").read_text(), "someone else's")
        self.assertFalse((self.claude / "skills/orchestra").exists())

    def test_modified_files_kept_on_uninstall(self):
        self.run_py("install")
        cfg = self.claude / "orchestra/config/config.json"
        cfg.write_text('{"limits": {"max_concurrent_agents": 1}}')
        self.run_py("uninstall")
        self.assertTrue(cfg.exists())
        self.assertFalse((self.claude / "agents/orchestra-qa.md").exists())

    def test_update_keeps_user_config_and_reinstall_is_idempotent(self):
        self.run_py("install")
        cfg = self.claude / "orchestra/config/config.json"
        cfg.write_text('{"limits": {"max_concurrent_agents": 1}}')
        self.assertEqual(self.run_py("install").returncode, 0)
        self.assertIn("max_concurrent_agents\": 1", cfg.read_text())

    def test_dry_run_writes_nothing(self):
        self.assertEqual(self.run_py("install", "--dry-run").returncode, 0)
        self.assertFalse((self.claude / "skills").exists())

    def test_installed_guard_and_cli_work_from_install_location(self):
        self.run_py("install")
        scripts = self.claude / "skills/orchestra/scripts"
        proj = self.home / "proj"
        proj.mkdir()
        ev = {"hook_event_name": "PreToolUse", "agent_type": "orchestra-executor", "tool_name": "Bash",
              "tool_input": {"command": "git push"}, "cwd": str(proj)}
        p = subprocess.run([sys.executable, "-I", str(scripts / "guard.py")], input=json.dumps(ev),
                           capture_output=True, text=True)
        self.assertEqual(json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        p = subprocess.run([sys.executable, "-I", str(scripts / "workflow-state"), "--project", str(proj),
                            "init", "x", "--complexity", "low", "--risk", "low"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
