#!/usr/bin/env python3
"""Install, update or remove AI Orchestra under a Claude config directory (default ~/.claude).

Never overwrites a file it did not install. Uninstall removes only files whose content still
matches what was installed. Settings files are not touched."""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
MANIFEST = "orchestra/install-manifest.json"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def plan(claude):
    home = str(claude.parent)
    items = []
    for f in sorted((SRC / "skill/orchestra").rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            items.append((claude / "skills/orchestra" / f.relative_to(SRC / "skill/orchestra"), f.read_bytes()))
    for f in sorted((SRC / "agents").glob("*.md")):
        items.append((claude / "agents" / f.name, f.read_bytes().replace(b"__HOME__", home.encode())))
    for sub in ("schemas", "templates"):
        for f in sorted((SRC / sub).glob("*")):
            items.append((claude / "orchestra" / sub / f.name, f.read_bytes()))
    items.append((claude / "orchestra/config/config.json", (SRC / "config/config.json").read_bytes()))
    return items


def load_manifest(claude):
    p = claude / MANIFEST
    return json.loads(p.read_text()) if p.is_file() else {"files": {}}


def install(claude, dry=False, force=False):
    man = load_manifest(claude)["files"]
    items = plan(claude)
    conflicts = []
    for path, data in items:
        key = str(path.relative_to(claude))
        if key.endswith("config/config.json") and key in man:
            continue
        if path.exists() and path.read_bytes() != data:
            owned = key in man and man[key] == sha(path.read_bytes())
            if not owned and not (force and key in man):
                conflicts.append(key)
    if conflicts:
        print("Refusing to overwrite files that Orchestra did not install or that you modified:", file=sys.stderr)
        for c in conflicts:
            print(f"  {c}", file=sys.stderr)
        return 1
    new = {}
    for path, data in items:
        key = str(path.relative_to(claude))
        # keep the user's edited config on update
        if key.endswith("config/config.json") and path.exists():
            new[key] = man.get(key, sha(path.read_bytes()))
            continue
        print(("would write " if dry else "write ") + key)
        if not dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            if "/scripts/" in key and not key.endswith(".py"):
                path.chmod(0o755)
        new[key] = sha(data)
    if not dry:
        for d in ("runtime", "logs"):
            (claude / "orchestra" / d).mkdir(parents=True, exist_ok=True)
        (claude / MANIFEST).write_text(json.dumps({"files": new}, indent=2))
    return 0


def uninstall(claude, dry=False, purge=False):
    man = load_manifest(claude)["files"]
    if not man:
        print("nothing installed")
        return 0
    kept = {}
    for key, digest in sorted(man.items()):
        p = claude / key
        if not p.exists():
            continue
        if sha(p.read_bytes()) != digest and not purge:
            print(f"keep (modified) {key}")
            kept[key] = digest
            continue
        print(("would remove " if dry else "remove ") + key)
        if not dry:
            p.unlink()
    if not dry:
        for d in sorted({(claude / k).parent for k in man}, key=lambda x: -len(x.parts)):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        if kept:
            (claude / MANIFEST).write_text(json.dumps({"files": kept}, indent=2))
        else:
            (claude / MANIFEST).unlink(missing_ok=True)
            for d in ("runtime", "logs", ""):
                t = claude / "orchestra" / d
                if t.is_dir() and not any(t.iterdir()):
                    t.rmdir()
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["install", "uninstall"])
    ap.add_argument("--claude-dir", default=str(Path.home() / ".claude"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="overwrite files we installed even if edited")
    ap.add_argument("--purge", action="store_true", help="uninstall: also remove edited files")
    a = ap.parse_args()
    claude = Path(a.claude_dir).expanduser().resolve()
    if a.action == "install":
        return install(claude, a.dry_run, a.force)
    return uninstall(claude, a.dry_run, a.purge)


if __name__ == "__main__":
    sys.exit(main())
