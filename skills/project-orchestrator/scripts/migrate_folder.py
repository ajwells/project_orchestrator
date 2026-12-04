#!/usr/bin/env python3
"""Move a project from before the rename (planner -> project-orchestrator) once. Standard library only.

  py migrate_folder.py --repo . [--dry-run]

What it does (safe to run again; it only changes what still has the old names):
  - moves <repo>/.planner/ to <repo>/.orchestrator/ (stop the page server first, so no file is held open)
  - inside it: planner.html -> orchestrator.html (a fresh copy of the Tracker), and the
    `pages:` / `feedback:` paths in project.md, and old paths in waiting requests (queue/, events/)
  - <repo>/.claude/settings.local.json and settings.json: hook and status line commands that run
    planner.py (or serve_board.py / build_round.py from the old skill folder) now run this skill's
    scripts/orchestrator.py etc.; `--planner .planner` arguments become `--orchestrator .orchestrator`
  - <repo>/.gitignore: lines that name .planner

Then restart the server and waiter with `--orchestrator .orchestrator` and commit (git add -A .planner .orchestrator).
"""
import argparse
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "..", "assets", "tracker.html")
OLD, NEW = ".planner", ".orchestrator"
NEW_NAMES = {"planner.py": "orchestrator.py"}

# a script path from the old skill: .../planner.py, or a script inside a folder whose path names planner
SCRIPT_RE = re.compile(r"(?P<q>[\"'])(?P<qpath>[^\"']*[\\/])(?P<qfile>planner\.py|serve_board\.py|build_round\.py)(?P=q)"
                       r"|(?<![^\s=])(?P<path>[^\s\"']*[\\/])(?P<file>planner\.py|serve_board\.py|build_round\.py)(?![\w.])")


def fix_command(s):
    def one(m):
        q = m.group("q") or ""
        path, f = (m.group("qpath"), m.group("qfile")) if q else (m.group("path"), m.group("file"))
        if f != "planner.py" and "planner" not in path.lower():
            return m.group(0)
        return q + os.path.join(HERE, NEW_NAMES.get(f, f)) + q
    s = SCRIPT_RE.sub(one, s)
    s = re.sub(r"--planner\b", "--orchestrator", s)
    s = re.sub(r"(?<![\w])\.planner\b", NEW, s)
    return s


def walk_strings(v, fn):
    if isinstance(v, str):
        return fn(v)
    if isinstance(v, list):
        return [walk_strings(x, fn) for x in v]
    if isinstance(v, dict):
        return {k: walk_strings(x, fn) for k, x in v.items()}
    return v


def main():
    ap = argparse.ArgumentParser(description="move a project's .planner folder to .orchestrator, once")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--dry-run", action="store_true", help="print what it would do, change nothing")
    a = ap.parse_args()
    repo = os.path.abspath(a.repo)
    old, new = os.path.join(repo, OLD), os.path.join(repo, NEW)
    did = []

    def do(msg, fn):
        did.append(msg)
        print(("  would " if a.dry_run else "  ") + msg)
        if not a.dry_run:
            fn()

    # 1. the folder
    if os.path.isdir(old):
        if os.path.isdir(new) and os.listdir(new):
            sys.exit(f"both {OLD} and {NEW} exist in {repo}: move what you need by hand, then delete {OLD}")
        if os.path.isdir(new):
            os.rmdir(new)
        do(f"move {OLD}/ -> {NEW}/", lambda: os.rename(old, new))
    elif not os.path.isdir(new):
        sys.exit(f"no {OLD}/ or {NEW}/ in {repo}: nothing to move")
    root = new if os.path.isdir(new) else old  # (dry run: still the old one)

    # 2. inside it
    ph = os.path.join(root, "planner.html")
    if os.path.isfile(ph):
        def page():
            os.remove(ph)
            if os.path.isfile(PAGE):
                shutil.copyfile(PAGE, os.path.join(root, "orchestrator.html"))
        do(f"{NEW}/planner.html -> {NEW}/orchestrator.html (a fresh copy of the Tracker)", page)
    pm = os.path.join(root, "project.md")
    if os.path.isfile(pm):
        with open(pm, encoding="utf-8", newline="") as f:
            text = f.read()
        m = re.match(r"---\r?\n.*?\r?\n---", text, re.S)
        if m:
            head = re.sub(r"(?<![\w])\.planner\b", NEW, m.group(0))
            if head != m.group(0):
                def wr(t=head + text[m.end():]):
                    with open(pm, "w", encoding="utf-8", newline="") as f:
                        f.write(t)
                do(f"paths in {NEW}/project.md's header", wr)
    for sub in ("queue", "events"):
        d = os.path.join(root, sub)
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            p = os.path.join(d, n)
            if not n.endswith(".json") or not os.path.isfile(p):
                continue
            with open(p, encoding="utf-8") as f:
                t = f.read()
            t2 = re.sub(r"([\\/])\.planner\b", r"\1" + NEW, t)
            if t2 != t:
                def wr(p=p, t2=t2):
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(t2)
                do(f"paths in {NEW}/{sub}/{n}", wr)

    # 3. Claude Code settings: hooks and the status line
    for name in ("settings.local.json", "settings.json"):
        p = os.path.join(repo, ".claude", name)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8") as f:
            raw = f.read()
        try:
            cfg = json.loads(raw)
        except ValueError:
            print(f"  skipped .claude/{name}: not valid JSON")
            continue
        out = walk_strings(cfg, fix_command)
        if out != cfg:
            def wr(p=p, out=out):
                with open(p, "w", encoding="utf-8", newline="\n") as f:
                    json.dump(out, f, indent=2)
                    f.write("\n")
            do(f"hook / status line commands in .claude/{name} -> {os.path.join(HERE, 'orchestrator.py')}", wr)

    # 4. the repo's .gitignore
    gi = os.path.join(repo, ".gitignore")
    if os.path.isfile(gi):
        with open(gi, encoding="utf-8", newline="") as f:
            t = f.read()
        t2 = re.sub(r"(?<![\w])\.planner\b", NEW, t)
        if t2 != t:
            def wr():
                with open(gi, "w", encoding="utf-8", newline="") as f:
                    f.write(t2)
            do(".gitignore lines that name .planner", wr)

    if not did:
        print("nothing to change: already moved")
    elif not a.dry_run:
        print(f"\nDone. Restart the page server and waiter with --orchestrator {NEW} "
              f"(the Tracker is now at /orchestrator), then commit: git add -A {OLD} {NEW}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
