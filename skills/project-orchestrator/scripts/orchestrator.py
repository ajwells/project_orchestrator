#!/usr/bin/env python3
"""Set up and inspect a repo's .orchestrator folder (standard library only).

  py orchestrator.py init --repo PATH --name "Project name"
  py orchestrator.py seed --repo PATH [--plan FILE]   the first plan's big pieces -> parent items with their tasks,
                                      TODO / FIXME -> inbox (safe to rerun)
  py orchestrator.py session-start --repo PATH   what a new Claude session should know (used by the hook)
  py orchestrator.py hook --repo PATH      install that as a SessionStart hook in <repo>/.claude/settings.local.json
                                      (plus a status line that saves the usage % for the page, and the
                                      hooks that show open permission prompts on it: `attention`)
  py orchestrator.py decide --repo PATH --title "..." [--area A --why W --alternative X --supersedes D-004]
  py orchestrator.py log-round --repo PATH --feedback .orchestrator/feedback/<board>-<time>.md   answers -> decisions
  py orchestrator.py usage --repo PATH     the status line: saves rate_limits and the context % to .orchestrator/status/usage.json
  py orchestrator.py plan-feature --repo PATH --item FEAT-020 --area bugs --build "..." [--split]   an approved plan:
                                      one piece -> the feature planned; --split -> a parent with its tasks
  py orchestrator.py areas-migrate --repo PATH [--dry-run]   one-off: T0..T6 -> closed M1, an area on every item

Creates (never overwrites existing files):

  .orchestrator/
    project.md          name of the project
    orchestrator.html        the Tracker page; open it in Chrome / Edge and pick
                        this folder to use it without any server
    areas/              one file per area (bugs.md …): areas never close, every item names one (area: bugs)
    items/              one file per bug / feature / task (BUG-014.md …); a big feature is a parent
                        (status: split) and its tasks name it (part_of: FEAT-020)
    decisions/          one file per decision (T4)
    queue/  status/  events/   requests to Claude and Claude's live status
    rounds/  feedback/  round pages and the answers sent from them

seed --plan takes the first plan's big pieces of work as JSON (see seed below) and writes
each as a parent item in its area, with its tasks as child items. There are no milestones
(D-125): an old project's milestones/ and plan-changes/ are read-only history.

Every file is Markdown with a small header:

    ---
    id: BUG-014
    status: inbox
    area: bugs
    ---
    ## Repro
    ...
"""
import argparse
import base64
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "..", "assets", "tracker.html")
DIRS = ["areas", "items", "decisions", "explain", "chat", "review", "queue", "status", "events", "rounds", "feedback"]


def header(fields, body=""):
    lines = ["---"] + [f"{k}: {v}" for k, v in fields.items() if v not in (None, "")] + ["---", ""]
    return "\n".join(lines) + body


def write_new(path, text):
    if os.path.exists(path):
        print(f"  kept     {path}")
        return
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"  created  {path}")


def init(args):
    root = os.path.join(os.path.abspath(args.repo), ".orchestrator")
    os.makedirs(root, exist_ok=True)
    for d in DIRS:
        os.makedirs(os.path.join(root, d), exist_ok=True)
    write_new(os.path.join(root, "project.md"), header({"name": args.name}))
    # The page is a copy so the folder works on its own; refresh it on every init.
    shutil.copyfile(PAGE, os.path.join(root, "orchestrator.html"))
    print(f"  updated  {os.path.join(root, 'orchestrator.html')}")
    gi = os.path.join(root, ".gitignore")
    write_new(gi, "# live state, not history\nstatus/\nevents/\nworktrees/\nfeedback/events/\nfeedback/status/\n")
    print(f"\nOpen the Tracker:\n  with the server: py serve_board.py serve --dir <pages> --out <feedback> --orchestrator \"{root}\"  then /orchestrator"
          f"\n  without a server: open {os.path.join(root, 'orchestrator.html')} in Chrome or Edge and pick the .orchestrator folder")


# ---------- seed: the first plan's big pieces -> parent items with tasks, TODO / FIXME comments -> inbox ----------
import re
import subprocess
from datetime import datetime

TODO_RE = re.compile(r"(?:^|\s)(?:#|//|/\*|<!--|--)\s*(TODO|FIXME)\b[:\s]*(.*?)\s*(?:\*/|-->)?\s*$")
CODE_EXT = {".py", ".js", ".ts", ".tsx", ".jsx", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".java", ".go", ".rs",
            ".html", ".css", ".sh", ".ps1", ".cmake", ".yaml", ".yml", ".toml", ".sql", ".lua", ".rb", ".kt", ".swift"}
PREFIX = {"bug": "BUG", "feature": "FEAT", "task": "TASK"}


def read_doc(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = re.match(r"^---\r?\n(.*?)\r?\n---[ \t]*\r?\n?(.*)$", text, re.S)
    if not m:
        return None, text
    h = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.strip().startswith("#"):
            k, v = line.split(":", 1)
            h[k.strip()] = v.strip()
    return h, m.group(2)


def bullets(body, heading):
    m = re.search(r"^##\s+" + heading + r"\s*$(.*?)(?=^##\s|\Z)", body, re.M | re.S | re.I)
    return [re.sub(r"^\s*[-*]\s+", "", l) for l in (m.group(1).splitlines() if m else []) if re.match(r"^\s*[-*]\s+", l)]


def repo_files(repo):
    try:
        out = subprocess.run(["git", "-C", repo, "ls-files"], capture_output=True, text=True, check=True).stdout
        files = [l for l in out.splitlines() if l]
        if files:
            return files
    except Exception:
        pass
    found = []
    for d, dirs, files in os.walk(repo):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "build", "dist", "__pycache__")]
        found += [os.path.relpath(os.path.join(d, f), repo).replace("\\", "/") for f in files]
    return found


def seed(args):
    repo = os.path.abspath(args.repo)
    root = os.path.join(repo, ".orchestrator")
    items_dir = os.path.join(root, "items")
    if not os.path.isdir(items_dir):
        sys.exit("no .orchestrator/items here: run init first")
    existing, used, planned, by_key = set(), {}, 0, {}
    for f in os.listdir(items_dir):
        if f.endswith(".md"):
            h, b = read_doc(os.path.join(items_dir, f))
            if h:
                existing.add(h.get("seed", ""))
                by_key[h.get("seed", "")] = h.get("id")
                pre, _, n = h.get("id", "").partition("-")
                if n.isdigit():
                    used[pre] = max(used.get(pre, 0), int(n))
                if h.get("status") == "planned":
                    planned += 1
    now = datetime.now()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    made = []
    plan = {}
    if args.plan:
        with open(args.plan, encoding="utf-8") as f:
            plan = json.load(f)
        plan = {"pieces": plan} if isinstance(plan, list) else plan
        for i, a in enumerate(plan.get("areas") or []):   # the areas the plan names (areas never close)
            os.makedirs(os.path.join(root, "areas"), exist_ok=True)
            what = "".join(f"- {w}\n" for w in (a.get("what") or []))
            write_new(os.path.join(root, "areas", f"{a['id']}.md"),
                      header({"id": a["id"], "name": a.get("name") or a["id"], "order": i}, "## What's in it\n" + what if what else ""))
    known = areas_of(root)   # FEAT-016: every item has an area: the piece's `area`, else `other`
    fallback = "other" if "other" in known else ""

    def make(kind, title, status, source, key, body="", area="", extra=None):
        nonlocal planned
        if key in existing:
            return by_key.get(key)
        pre = PREFIX[kind]
        used[pre] = used.get(pre, 0) + 1
        iid = f"{pre}-{used[pre]:03d}"
        area = area if area and (not known or area in known) else fallback
        h = {"id": iid, "type": kind, "title": " ".join(title.split())[:200], "status": status, "area": area,
             "source": source, "created": now.strftime("%Y-%m-%d"), "seed": key, **(extra or {})}
        if status == "planned":
            planned += 1
            h["rank"] = planned
        hist = f"\n## History\n- {stamp} created by seeding ({source})\n"
        write_new(os.path.join(items_dir, f"{iid}.md"), header(h, body + hist))
        existing.add(key)
        by_key[key] = iid
        made.append((iid, status))
        return iid

    # D-125 / D-127: each big piece of the first plan is a parent item in its area (status: split, holding its
    # "Done when"), and its build lines are its tasks (part_of: the parent). A piece with no tasks is one piece of
    # work: a planned feature. No milestone is written.
    for p in plan.get("pieces") or []:
        title, tasks = p.get("title") or p.get("name") or "", [t for t in (p.get("tasks") or p.get("builds") or []) if str(t).strip()]
        if not title:
            continue
        body = (f"## What it is\n{p['what']}\n\n" if p.get("what") else "") + \
               ("## Done when\n" + "".join(f"- {d}\n" for d in p.get("done") or []) + "\n" if p.get("done") else "")
        fid = make("feature", title, "split" if tasks else "planned", "plan", f"piece:{title}", body, p.get("area", ""))
        kids = []
        for t in tasks:
            short = re.sub(r"\s*\([A-Z]+-\d+\)\s*$", "", t.split(": ", 1)[0]) if ": " in t else t
            kids.append(make("task", short, "planned", "plan", f"piece:{title}:{t}", f"## What it is\n{t}\n",
                             p.get("area", ""), {"part_of": fid} if fid else {}))
        kids = [k for k in kids if k]
        if fid and kids and (fid, "split") in made:   # a new parent names its tasks
            fp = os.path.join(items_dir, f"{fid}.md")
            with open(fp, encoding="utf-8") as f:
                ft = f.read()
            with open(fp, "w", encoding="utf-8", newline="\n") as f:
                f.write(set_field(ft, "tasks", ", ".join(kids)))
    if not args.no_todos:
        for rel in repo_files(repo):
            if rel.startswith(".orchestrator/") or os.path.splitext(rel)[1].lower() not in CODE_EXT:
                continue
            try:
                with open(os.path.join(repo, rel), encoding="utf-8") as f:
                    lines = f.readlines()
            except (UnicodeDecodeError, OSError):
                continue
            for n, line in enumerate(lines, 1):
                m = TODO_RE.search(line)
                if m:
                    text = m.group(2) or f"{m.group(1)} in {rel}"
                    make("bug" if m.group(1) == "FIXME" else "task", text, "inbox", "code",
                         f"code:{rel}:{text}", f"\n## Where\n- {rel}:{n}\n")
    print(f"\nseeded {sum(1 for m in made if m[1] == 'split')} parent(s), {sum(1 for m in made if m[1] == 'planned')} planned, "
          f"{sum(1 for m in made if m[1] == 'inbox')} inbox items")


# ---------- editing item files ----------
def set_field(text, key, value):
    """Set (or add) one header field in an item file's text."""
    m = re.match(r"^(---\r?\n)(.*?)(\r?\n---)", text, re.S)
    head = m.group(2)
    if re.search(rf"^{re.escape(key)}:.*$", head, re.M):
        head = re.sub(rf"^{re.escape(key)}:.*$", lambda _: f"{key}: {value}", head, count=1, flags=re.M)
    else:
        head += f"\n{key}: {value}"
    return m.group(1) + head + m.group(3) + text[m.end():]


def add_history(text, line):
    return text.rstrip("\n") + f"\n- {line}\n"


def drop_field(text, key):
    """Remove a header field (no-op when it isn't there)."""
    m = re.match(r"^(---\r?\n)(.*?)(\r?\n---)", text, re.S)
    if not m:
        return text
    head = re.sub(rf"^{re.escape(key)}:.*(\r?\n|$)", "", m.group(2), count=1, flags=re.M).rstrip("\r\n")
    return m.group(1) + head + m.group(3) + text[m.end():]


# BUG-024: files kept per item, by ID (a file <ID>.<ext>, or a folder <ID>/)
ITEM_FILES = ["items/{}.md", "chat/{}.md", "explain/{}.md", "review/{}.md", "status/steps/{}.json", "shots/{}"]
REF_FIELDS = ["related", "part_of", "tasks", "suggest_dup", "merged_into", "base"]


def retype(args):
    """BUG-024: an item whose type changed gets the next ID of its new type (BUG-023 -> FEAT-015). Moves its files,
    sets `was:` and a history line, and points other items' fields and text, open plan changes and queued events at
    the new ID. History lines stay as written. An item with a branch, or doing / done / verified, keeps its ID."""
    repo = os.path.abspath(args.repo)
    root = os.path.join(repo, ".orchestrator")
    old = args.item
    path = os.path.join(root, "items", f"{old}.md")
    if not os.path.isfile(path):
        sys.exit(f"no item {old}")
    h, _ = read_doc(path)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    text = drop_field(text, "renaming")
    pre = PREFIX.get(h.get("type", ""))
    if not pre or old.startswith(pre + "-"):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"{old}: its ID already matches its type ({h.get('type')}); nothing to rename")
        return 0
    if h.get("branch") or h.get("status") in ("doing", "done", "verified"):
        text = add_history(text, f"{datetime.now().strftime('%Y-%m-%d %H:%M')} kept its ID: it has a branch or work under way (type is {h.get('type')})")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"{old}: kept its ID (it has a branch or is {h.get('status')})")
        return 0
    used = [int(m.group(1)) for n in os.listdir(os.path.join(root, "items"))
            for m in [re.match(rf"^{pre}-(\d+)\.md$", n)] if m]
    num = max(used + [0]) + 1
    new = f"{pre}-{num:03d}"
    while os.path.exists(os.path.join(root, "items", f"{new}.md")):
        num += 1
        new = f"{pre}-{num:03d}"
    text = set_field(text, "id", new)
    text = set_field(text, "was", old if not h.get("was") else f"{h['was']}, {old}")
    text = add_history(text, f"{datetime.now().strftime('%Y-%m-%d %H:%M')} renamed from {old} (type -> {h.get('type')})")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    moved = []
    for pat in ITEM_FILES:
        a, b = os.path.join(root, pat.format(old)), os.path.join(root, pat.format(new))
        if os.path.exists(a):
            os.replace(a, b)
            moved.append(pat.format(new))
    chat = os.path.join(root, "chat", f"{new}.md")
    if os.path.isfile(chat):
        with open(chat, encoding="utf-8") as fh:
            c = fh.read()
        with open(chat, "w", encoding="utf-8") as fh:
            fh.write(set_field(c, "id", new))
    word = re.compile(rf"(?<![\w-]){re.escape(old)}(?![\w-]|-discover)")
    def swap(t):
        """the old ID -> the new one, outside ## History (what happened then stays as written)"""
        m = re.search(r"^##\s+History\s*$", t, re.M)
        return word.sub(new, t[:m.start()]) + t[m.start():] if m else word.sub(new, t)
    touched = []
    for sub_dir in ("items", "plan-changes", "queue"):
        d = os.path.join(root, sub_dir)
        if not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            p = os.path.join(d, n)
            if not os.path.isfile(p) or n in ("CHANGELOG.md", f"{new}.md") or not n.endswith((".md", ".json")):
                continue
            with open(p, encoding="utf-8") as fh:
                t = fh.read()
            if sub_dir == "plan-changes":
                ph, _ = read_doc(p)
                if not ph or ph.get("status") != "proposed":
                    continue
            u = swap(t)
            if u != t:
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(u)
                touched.append(f"{sub_dir}/{n}")
    print(f"{old} -> {new}")
    for m in moved:
        print(f"  moved    {m}")
    for t in touched:
        print(f"  updated  {t}")
    return 0


def split_list(v):
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def read_headers(root, sub):
    """[header] of the .md files directly in .orchestrator/<sub> (not its subfolders), by order then id."""
    d = os.path.join(root, sub)
    out = []
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        p = os.path.join(d, f)
        if f.endswith(".md") and os.path.isfile(p):
            h, _ = read_doc(p)
            if h and h.get("id"):
                out.append(h)
    num = lambda v: int(v) if str(v or "").lstrip("-").isdigit() else 0
    return sorted(out, key=lambda h: (num(h.get("order")), h["id"]))


def areas_of(root):
    """FEAT-016: the area ids (areas/*.md), in order. Empty when the project has no areas yet."""
    return [h["id"] for h in read_headers(root, "areas")]


def closed_ms(h):
    """FEAT-016: a milestone closes once (`status: closed`). Milestones are history now (D-125): read, never written."""
    return (h.get("status") or "").strip().lower() in ("closed", "done")


def check_area(root, area):
    known = areas_of(root)
    if known and area not in known:
        sys.exit(f"no area {area} (areas: {', '.join(known)})")


def plan_feature(args):
    """BUG-023 / D-127: a feature whose plan page you approved, planned straight away in its area. Safe to rerun.
    - one piece (the default): the feature itself is planned (a rank), with the round's build lines as its
      `## What gets built` checklist;
    - `--split` (a big feature): the feature becomes a parent (`status: split`, `tasks:`), holding its "Done when", and
      each build line becomes a planned child task in the same area (`part_of:` the feature). The parent is never started:
      it closes when its last task is verified.
    No milestone and no plan change (D-125): those are retired."""
    repo = os.path.abspath(args.repo)
    root = os.path.join(repo, ".orchestrator")
    items_dir = os.path.join(root, "items")
    fp = os.path.join(items_dir, f"{args.item}.md")
    if not os.path.isfile(fp):
        sys.exit(f"no item {args.item}")
    fh, _ = read_doc(fp)
    if args.area:
        check_area(root, args.area)
    with open(fp, encoding="utf-8") as f:
        ft = f.read()
    before = ft
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    # the area: the one given, else the one it has, else triage's suggestion (it leaves triage now)
    area = args.area or fh.get("area") or (fh.get("suggest_area") if fh.get("suggest_area") in (areas_of(root) or [fh.get("suggest_area")]) else "")
    if not area:
        sys.exit("give --area: every item belongs to an area")
    if area != fh.get("area"):
        ft = set_field(ft, "area", area)
    lines = [" ".join(b.split()) for b in (args.build or []) if b.strip()]
    if args.split and not lines:
        sys.exit("--split needs the tasks: one --build line each")
    # every item file once: ranks, the seed keys already made (a rerun makes nothing twice), the highest TASK number
    ranks, keys, top = [], {}, 0
    for fn in os.listdir(items_dir):
        if fn.endswith(".md"):
            h, _ = read_doc(os.path.join(items_dir, fn))
            if not h:
                continue
            if h.get("status") == "planned" and str(h.get("rank", "")).isdigit():
                ranks.append(int(h["rank"]))
            if h.get("seed"):
                keys[h["seed"]] = h.get("id")
            m = re.match(r"^TASK-(\d+)$", h.get("id", ""))
            top = max(top, int(m.group(1))) if m else top
    rank = max(ranks + [0])
    tasks = []
    if args.split:
        old = split_list(fh.get("tasks"))
        for l in lines:
            key = f"plan:{args.item}:{l}"
            if key in keys:
                tasks.append(keys[key])
                continue
            top += 1
            rank += 1
            tid = f"TASK-{top:03d}"
            short = re.sub(r"\s*\([A-Z]+-\d+\)\s*$", "", l.split(": ", 1)[0]) if ": " in l else l   # the title: the part before ": "
            th = {"id": tid, "type": "task", "title": " ".join(short.split())[:200], "status": "planned", "area": area,
                  "part_of": args.item, "rank": rank, "source": f"plan:{args.item}", "created": stamp.split(" ")[0], "seed": key}
            body = f"## What it is\n{l}\n\n## Why\nPart of {args.item} ({fh.get('title', '')}).\n"
            write_new(os.path.join(items_dir, f"{tid}.md"), header(th, body + f"\n## History\n- {stamp} made from {args.item}'s plan"
                                                                     f"{(' (round ' + args.round + ')') if args.round else ''}, which you approved\n"))
            tasks.append(tid)
        all_tasks = list(dict.fromkeys(old + tasks))
        if all_tasks != old:
            ft = set_field(ft, "tasks", ", ".join(all_tasks))
        if fh.get("status") in ("inbox", "later", "planned"):
            ft = set_field(ft, "status", "split")
            ft = drop_field(ft, "rank")
            ft = drop_field(ft, "queued")
    elif fh.get("status") in ("inbox", "later"):
        ft = set_field(ft, "status", "planned")
        if "rank" not in fh:
            ft = set_field(ft, "rank", str(rank + 1))
    for k in ("suggest_area", "suggest_links", "suggest_priority", "suggest_type", "suggest_dup", "suggest_why"):
        ft = drop_field(ft, k)
    if lines and not re.search(r"^## (What gets built|Tasks)\s*$", ft, re.M):
        src_ = f"From round {args.round}:\n" if args.round else ""
        block = (f"## Tasks\n{src_}" + "".join(f"- {t}: {l}\n" for t, l in zip(tasks, lines)) if args.split
                 else f"## What gets built\n{src_}" + "".join(f"- [ ] {l}\n" for l in lines)) + "\n"
        ft = ft.replace("\n## History", "\n" + block + "## History", 1) if "\n## History" in ft else ft.rstrip("\n") + "\n\n" + block
    if ft != before:
        what = (f"a parent with {len(tasks)} task(s) ({', '.join(tasks)})" if args.split
                else f"{len(lines)} build line(s) as its checklist" if lines else "one piece")
        ft = add_history(ft, f"{stamp} planned through {('round ' + args.round) if args.round else 'its discovery round'} (you approved the plan): "
                             f"area {area}, {what}")
        with open(fp, "w", encoding="utf-8", newline="\n") as f:
            f.write(ft)
        print(f"  updated  {fp}")
    else:
        print(f"  kept     {args.item} is already planned like this")
    return 0


def js_literal(text):
    """FEAT-019: a round page's ROUND data is a JS object literal (often written as JSON, sometimes by hand):
    unquoted keys, 'single' or `backtick` strings (no ${}), trailing commas and comments. Turn it into Python."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'`":
            q, j, buf = c, i + 1, []
            while j < n and text[j] != q:
                if text[j] == "\\" and j + 1 < n:
                    nxt = text[j + 1]
                    if q != '"' and nxt in "'`":
                        buf.append(nxt)
                    else:
                        buf.append(text[j:j + 2])
                    j += 2
                    continue
                ch = text[j]
                if ch == '"':
                    buf.append('\\"')
                elif ch == "\n":
                    buf.append("\\n")
                elif ch == "\r":
                    pass
                elif ch == "\t":
                    buf.append("\\t")
                else:
                    buf.append(ch)
                j += 1
            out.append('"' + "".join(buf) + '"')
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif c.isalpha() or c in "_$":
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            word = text[i:j]
            k = j
            while k < n and text[k] in " \t\r\n":
                k += 1
            if k < n and text[k] == ":" and word not in ("true", "false", "null"):
                out.append('"' + word + '"')
            else:
                out.append({"undefined": "null"}.get(word, word))
            i = j
        elif c in "]}":
            k = len(out) - 1
            while k >= 0 and out[k].strip() == "":
                k -= 1
            if k >= 0 and out[k] == ",":
                del out[k]
            out.append(c)
            i += 1
        else:
            out.append(c)
            i += 1
    return json.loads("".join(out))


def round_data(page):
    """The ROUND object of a round or plan page (the part between the ROUND DATA marker and the renderer)."""
    with open(page, encoding="utf-8") as f:
        s = f.read()
    a, b = s.find("/* ---- ROUND DATA"), s.find("/* ---- generic round renderer")
    if a < 0 or b < 0:
        sys.exit(f"{page} has no ROUND DATA block")
    d = s[a:b]
    i = d.find("const ROUND")
    if i < 0:
        sys.exit(f"{page}: no `const ROUND =` in its data")
    t = d[d.index("=", i) + 1:]
    t = t[t.index("{"):t.rindex("}") + 1]
    try:
        return js_literal(t)
    except ValueError as e:
        sys.exit(f"{page}: couldn't read its ROUND data ({e})")


def save_plan(args):
    """FEAT-019: the Plan tab is one living plan. Approving a plan page saves what it showed to plans/<ID>.json
    (decisions, the result, the lines, the tickets); --project saves the project's own plan (vision, defaults,
    risks, requirements) to plans/project.json. Safe to rerun: the newest approved page wins."""
    repo = os.path.abspath(args.repo)
    root = os.path.join(repo, ".orchestrator")
    R = round_data(args.page)
    os.makedirs(os.path.join(root, "plans"), exist_ok=True)
    stamp = args.approved or datetime.now().strftime("%Y-%m-%d %H:%M")
    page = os.path.basename(args.page)
    if args.project:
        P = R.get("plan") or {}
        if not P.get("vision"):
            sys.exit(f"{args.page} has no plan.vision: is it the project's plan page?")
        doc = {"kind": "project", "approved": stamp, "page": page, "title": P.get("root") or R.get("project") or "",
               "vision": P.get("vision", ""), "defaults": P.get("defaults") or [], "risks": P.get("risks") or [],
               "requirements": P.get("tree") or []}
        out = os.path.join(root, "plans", "project.json")
        old = None
        if os.path.isfile(out):
            try:
                old = json.load(open(out, encoding="utf-8"))
            except ValueError:
                old = None
        if old and old.get("page") != page:   # FEAT-025: a revision; the old version goes to History
            ch = plan_changes(old, doc)
            versions = old.pop("versions", []) or []
            old["replaced"] = stamp
            old["summary"] = args.summary or summarize_changes(ch)
            doc["versions"] = [old] + versions
            apply_revision(root, ch, stamp, page)
        elif old:
            doc["versions"] = old.get("versions") or []
    else:
        fp = os.path.join(root, "items", f"{args.item}.md")
        if not os.path.isfile(fp):
            sys.exit(f"no item {args.item}")
        h, _ = read_doc(fp)
        T = R.get("thePlan") or {}
        if not T:
            sys.exit(f"{args.page} has no thePlan: is it a plan page?")
        doc = {"kind": "feature", "id": args.item, "title": (h or {}).get("title", ""), "area": (h or {}).get("area", ""),
               "approved": stamp, "page": page, "label": R.get("label", ""),
               "heard": ((R.get("playback") or {}).get("items") or []),
               "decisions": T.get("decisions") or [], "example": T.get("example") or None,
               "lines": T.get("lines") or [], "tickets": T.get("tickets") or []}
        out = os.path.join(root, "plans", f"{args.item}.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"  saved    {out}")
    return 0


def plan_rows(p):
    """FEAT-025: every line of a project plan as {id: (section, text)}: the vision, defaults, risks, requirements."""
    rows = {"vision": ("vision", p.get("vision") or "")}
    for r in p.get("defaults") or []:
        rows[r[0]] = ("defaults", r[1])
    for r in p.get("risks") or []:
        rows[r[0]] = ("risks", r[1] + (f" → {r[2]}" if len(r) > 2 and r[2] else ""))
    for g in p.get("requirements") or []:
        for r in g.get("items") or []:
            rows[r[0]] = ("requirements", r[1])
    return rows


def plan_changes(old, new):
    a, b = plan_rows(old), plan_rows(new)
    return {"added": [(k, b[k]) for k in b if k not in a],
            "dropped": [(k, a[k]) for k in a if k not in b],
            "changed": [(k, a[k], b[k]) for k in b if k in a and a[k][1] != b[k][1]]}


def summarize_changes(ch):
    parts = []
    if any(k == "vision" for k, *_ in ch["changed"]):
        parts.append("the vision reworded")
    for key, word in (("changed", "changed"), ("added", "added"), ("dropped", "dropped")):
        ids = [x[0] for x in ch[key] if x[0] != "vision"]
        if ids:
            parts.append(f"{len(ids)} {word} ({', '.join(ids[:6])}{'…' if len(ids) > 6 else ''})")
    return "; ".join(parts) or "no line changed"


def new_item(root, type_, title, body, extra=None):
    """FEAT-025: the next free <PREFIX>-NNN.md in items/, status inbox (claimed with O_EXCL like decisions)."""
    pre = {"feature": "FEAT", "bug": "BUG", "task": "TASK"}[type_]
    d = os.path.join(root, "items")
    n = max([int(m.group(1)) for f in os.listdir(d) for m in [re.match(rf"^{pre}-(\d+)\.md$", f)] if m], default=0) + 1
    while True:
        iid = f"{pre}-{n:03d}"
        path = os.path.join(d, iid + ".md")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            n += 1
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    head = {"id": iid, "type": type_, "title": one_line(title, 160), "status": "inbox", "source": "plan revision",
            "created": now[:10], **(extra or {})}
    text = "---\n" + "".join(f"{k}: {v}\n" for k, v in head.items()) + "---\n\n" + body.strip() + f"\n\n## History\n- {now} {extra and extra.get('links') and 'added by the plan revision' or 'created'}\n"
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return iid


def apply_revision(root, ch, stamp, page):
    """FEAT-025: what approving a revised project plan does besides saving it: each change becomes a decision, each
    new requirement an inbox item, and every open item linked to a changed or dropped requirement gets a note."""
    sec = {"defaults": "default", "risks": "risk", "requirements": "requirement", "vision": "vision"}
    for k, (s, t) in ch["added"]:
        write_decision(root, f"Plan revision: add {sec[s]} {k}", t, f"from the revised plan page {page}", source="you", made=stamp)
        if s == "requirements":
            iid = new_item(root, "feature", t, f"## What it's for\n- New requirement {k} from the plan revision ({page}).", {"links": k})
            print(f"  inbox    {iid} for {k}")
    for k, (s, t) in ch["dropped"]:
        write_decision(root, f"Plan revision: drop {sec[s]} {k}", f"Dropped: {t}", f"from the revised plan page {page}", source="you", made=stamp)
    for k, (s, a), (_, b) in ch["changed"]:
        write_decision(root, f"Plan revision: change {sec[s]} {k}", b, f"from the revised plan page {page}", [f"before: {a}"], source="you", made=stamp)
    touched = {k: "dropped" for k, _ in ch["dropped"]}
    touched.update({k: "changed" for k, *_ in ch["changed"] if k != "vision"})
    if not touched:
        return
    open_st = {"inbox", "planned", "doing", "done", "later", "split"}
    d = os.path.join(root, "items")
    for f in sorted(os.listdir(d)):
        if not f.endswith(".md"):
            continue
        fp = os.path.join(d, f)
        h, _ = read_doc(fp)
        if not h or h.get("status") not in open_st:
            continue
        links = [x.strip() for x in str(h.get("links") or "").split(",")]
        hit = [k for k in touched if k in links]
        if hit:
            text = open(fp, encoding="utf-8").read()
            text = with_history(text, f"{stamp} the plan revision ({page}) " + ", ".join(f"{touched[k]} {k}" for k in hit) + ": check this item still fits")
            open(fp, "w", encoding="utf-8", newline="\n").write(text)
            print(f"  noted    {h.get('id')} ({', '.join(hit)})")


def revise_round(args):
    """FEAT-025: the round data for "Revise the plan": every line of plans/project.json as a revise question
    (keep / change / drop, add under each section). --suggest is a JSON file {row id: {act, to, why}} with Claude's
    suggested edits, which start applied on the page."""
    root = os.path.join(os.path.abspath(args.repo), ".orchestrator")
    pj = os.path.join(root, "plans", "project.json")
    if not os.path.isfile(pj):
        sys.exit("no plans/project.json: approve a project plan first (save-plan --project)")
    p = json.load(open(pj, encoding="utf-8"))
    sg = json.load(open(args.suggest, encoding="utf-8")) if args.suggest else {}
    row = lambda i, t: {"id": i, "text": t, **({"suggest": sg[i]} if i in sg else {})}
    secs = [{"key": "vision", "title": "Vision", "rows": [row("vision", p.get("vision") or "")], "add": False},
            {"key": "defaults", "title": "Defaults", "rows": [row(r[0], r[1]) for r in p.get("defaults") or []], "addLabel": "Add a default, one per line"},
            {"key": "risks", "title": "Risks", "rows": [row(r[0], r[1] + (f" → {r[2]}" if len(r) > 2 and r[2] else "")) for r in p.get("risks") or []], "addLabel": "Add a risk, one per line"}]
    for g in p.get("requirements") or []:
        secs.append({"key": g.get("id"), "title": f"{g.get('id')} · {g.get('title', '')}", "rows": [row(r[0], r[1]) for r in g.get("items") or []],
                     "addLabel": f"Add a requirement to {g.get('id')}, one per line"})
    secs.append({"key": "newgroup", "title": "A new requirement group", "rows": [], "addLabel": "Name it on the first line, then one requirement per line"})
    n = sum(len(x["rows"]) for x in secs)
    R = {"id": args.id, "project": f"{p.get('title') or 'The project'} · plan revision", "label": f"Revise the plan (approved {p.get('approved', '')[:10]}): {n} lines",
         "timeline": {"stages": [{"name": "Revise", "note": "today's plan", "rounds": [{"id": args.id, "page": args.id + ".html", "topic": "Keep, change, drop, add"}]},
                                 {"name": "Plan", "note": "you approve it", "rounds": []}]},
         "playback": {"title": "What a revision does (tick ✓ or ✕)", "items": [
             "This round starts from the plan as it is today; every line is here. Mark only what should change.",
             f"{len(sg)} line(s) start with my suggested edit applied, each with why. Undo any you don't want." if sg else "I have no suggested edits this time; everything starts as keep.",
             "Next I show the revised plan for you to approve. Approving keeps the old version in History, logs each change as a decision, and adds new requirements to the inbox."],
             "confidence": 80, "gaps": "Only what you mark here."},
         "questions": [{"id": "rev", "type": "revise", "title": "Today's plan: keep, change or drop each line; add under any section",
                        "why": "Anything you leave on keep stays word for word.", "sections": secs}],
         "nextOptions": [["plan", "Show me the revised plan", "The new plan page, with what changed marked, for you to approve."],
                         ["ask", "Ask me more", "If something needs talking through first."]],
         "missed": "Anything else about the plan?"}
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write("const ROUND = " + json.dumps(R, ensure_ascii=False, indent=1) + ";\n")
    print(f"  wrote    {args.out} ({n} lines, {len(sg)} suggested)")
    return 0


def heading(h, ids):
    """BUG-018 / D-127: a parent (a feature split into tasks: status split, or an older feature whose `tasks:` exist)
    is only their heading: never started, its tasks are the work; it closes with its last task."""
    if h.get("type") != "feature":
        return False
    return h.get("status") == "split" or any(t.strip() in ids for t in (h.get("tasks") or "").split(",") if t.strip())


def plan_change(args):
    """Retired (D-125): plan changes (PC-NNN, a diff of the milestone files) are gone with the milestones. A big
    feature's approved plan is `plan-feature --split`: a parent item with its tasks. Old plan changes stay as history."""
    sys.exit("plan-change is retired: milestones are gone (D-125). Plan a big feature with "
             "`orchestrator.py plan-feature --item <ID> --area <area> --split --build \"...\"` (a parent with its tasks).")


# ---------- areas-migrate (old projects only): the first build's T0–T6 become one closed milestone M1, every item gets an area ----------
# History, kept for a project made before areas (FEAT-016). New projects have no milestones (D-125).
# FEAT-016 (D-086, D-100): T0–T6 fold into M1 "First build" (closed, their names and lines kept inside it); their files
# move to milestones/archive/, which neither the page nor seed reads. The area an item gets, first match wins: the
# one it has; triage's suggest_area; the T milestone in links:, then in suggest_links: (MIGRATE_AREA); its title
# (AREA_GUESS); a bug -> bugs; else other. Areas the project doesn't have are skipped.
MIGRATE_AREA = {"T0": "other", "T1": "triage", "T2": "branches", "T3": "bugs", "T4": "other", "T5": "features", "T6": "other"}
AREA_GUESS = [
    ("features", r"discover|plan page|plan change|propose the plan|backlog|\bsplit"),
    ("bugs", r"investigat|propose a fix|evidence|verif|test failure|failing test|dropped log"),
    ("triage", r"triage|inbox|needs you|quick.add"),
    ("branches", r"branch|worktree|\bmerge|\bqueue|up next|\bstart|\bstop\b|parallel|cancel"),
]


def migrate_area(h, known):
    """(area, why) for an item with no area: (see above)."""
    ok = lambda a: a in known
    if ok(h.get("suggest_area", "")):
        return h["suggest_area"], "triage's suggestion"
    for field in ("links", "suggest_links"):
        for l in split_list(h.get(field)):
            if ok(MIGRATE_AREA.get(l, "")):
                return MIGRATE_AREA[l], f"it was in {l}" if field == "links" else f"triage suggested {l}"
    title = (h.get("title") or "").lower()
    for a, rx in AREA_GUESS:
        if ok(a) and re.search(rx, title):
            return a, "from its title"
    if h.get("type") == "bug" and ok("bugs"):
        return "bugs", "a bug"
    return ("other" if ok("other") else known[-1]), "nothing more specific"


def with_history(text, line):
    if not re.search(r"^## History\s*$", text, re.M):
        text = text.rstrip("\n") + "\n\n## History\n"
    return add_history(text, line)


def areas_migrate(args):
    """FEAT-016: a one-off move to areas and M IDs. Folds the T milestones (ids matching --fold) into one closed
    milestone (--into M1, --name "First build") that keeps their names and lines, moves their files to
    milestones/archive/, rewrites links: / suggest_links: T0..T6 -> M1 on items and open plan changes, and gives every
    item with no area: one (a history line on each item changed). --dry-run prints what it would do. Safe to rerun."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # like log-round: → and – in the lines
    except Exception:
        pass
    repo = os.path.abspath(args.repo)
    root = os.path.join(repo, ".orchestrator")
    md, arch =os.path.join(root, "milestones"), os.path.join(root, "milestones", "archive")
    if not os.path.isdir(md):
        sys.exit(f"no {md}")
    known = areas_of(root)
    if not known:
        sys.exit("no areas yet (.orchestrator/areas/*.md): add the area files first")
    dry, into = args.dry_run, args.into
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    rx = re.compile(args.fold)
    did = []

    def act(what, path=None, text=None):
        did.append(what)
        print(("  would " if dry else "  ") + what)
        if path and text is not None and not dry:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

    # 1. the milestones being folded: still in milestones/ (live) or already archived by an earlier run
    src, live = {}, []
    for d in (arch, md):
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            p = os.path.join(d, f)
            if f.endswith(".md") and os.path.isfile(p):
                h, body = read_doc(p)
                if h and h.get("id") and rx.match(h["id"]) and h["id"] != into:
                    src[h["id"]] = (h, body)
                    if d == md:
                        live.append((h["id"], p))
    target = os.path.join(md, f"{into}.md")
    th, tbody = read_doc(target) if os.path.isfile(target) else (None, "")
    if th is not None and not (th or {}).get("folded") and src:
        sys.exit(f"{into} already exists and isn't a fold of {', '.join(src)}: pick another --into")
    num = lambda v: int(v) if str(v or "").lstrip("-").isdigit() else 0
    order = sorted(src, key=lambda i: (num(src[i][0].get("order")), i))
    fold = set(order) | set(split_list((th or {}).get("folded")))
    if order:
        span = order[0] if len(order) == 1 else f"{order[0]}–{order[-1]}"
        mh = {"id": into, "name": (th or {}).get("name") or args.name,
              "order": (th or {}).get("order") or str(min(num(src[i][0].get("order")) for i in order)),
              "status": "closed", "closed": (th or {}).get("closed") or stamp[:10], "folded": ", ".join(order)}
        body = (f"## Done when\n- The first build's {len(order)} parts, {span}, were built and verified (each one's own lines are below)\n\n"
                f"## What it held\n{span} folded into this one closed milestone when areas came in (FEAT-016). It never reopens:\n"
                f"new small work goes to an area, big work to a new milestone. Their files are kept in milestones/archive/.\n")
        for i in order:
            h, b = src[i]
            body += f"\n### {i} {h.get('name', '')}\n"
            for head, label in (("Done when", "Done when"), ("What gets built", "What got built")):
                lines = bullets(b, head)
                if lines:
                    body += f"{label}:\n" + "".join(f"- {l}\n" for l in lines)
        text = header(mh, body)
        if th is None or open(target, encoding="utf-8").read() != text:
            act(f"{'write' if th is None else 'update'} milestones/{into}.md ({mh['name']}, closed, holding {span})", target, text)
    for i, p in live:
        act(f"move milestones/{i}.md -> milestones/archive/{i}.md")
        if not dry:
            os.makedirs(arch, exist_ok=True)
            os.replace(p, os.path.join(arch, f"{i}.md"))

    swap = lambda v: ", ".join(dict.fromkeys(into if l in fold else l for l in split_list(v)))

    # 2. items: links T* -> M1, and an area for each item without one
    tally = {}
    for f in sorted(os.listdir(os.path.join(root, "items"))):
        p = os.path.join(root, "items", f)
        if not f.endswith(".md") or not os.path.isfile(p):
            continue
        h, _ = read_doc(p)
        if not h or not h.get("id"):
            continue
        with open(p, encoding="utf-8") as fh:
            text = fh.read()
        changes = []
        # open work doesn't join the closed milestone (it would reopen it): its area holds it instead
        still_open = h.get("status") not in ("done", "verified", "dismissed", "merged")
        for k in ("links", "suggest_links"):
            if h.get(k) and swap(h[k]) != ", ".join(split_list(h[k])):
                new = ", ".join(l for l in split_list(h[k]) if l not in fold) if still_open else swap(h[k])
                text = set_field(text, k, new) if new else drop_field(text, k)
                changes.append(f"{k} {h[k]} → {new or f'none ({into} is closed; its area holds it)'}")
        if not h.get("area"):
            a, why = migrate_area(h, known)
            text = set_field(text, "area", a)
            changes.append(f"area → {a} ({why})")
            tally[a] = tally.get(a, 0) + 1
        if changes:
            act(f"{h['id']}: " + "; ".join(changes), p,
                with_history(text, f"{stamp} Claude moved it to areas and M IDs (areas-migrate): " + "; ".join(changes)))

    # 3. open plan changes: their links; a diff of a folded milestone no longer applies
    pcd = os.path.join(root, "plan-changes")
    for f in sorted(os.listdir(pcd)) if os.path.isdir(pcd) else []:
        p = os.path.join(pcd, f)
        if not re.match(r"^PC-\d+\.md$", f):
            continue
        h, body = read_doc(p)
        if not h or h.get("status") != "proposed":
            continue
        with open(p, encoding="utf-8") as fh:
            text = fh.read()
        if h.get("links") and swap(h["links"]) != ", ".join(split_list(h["links"])):
            act(f"{h.get('id', f)}: links {h['links']} → {swap(h['links'])}", p,
                with_history(set_field(text, "links", swap(h["links"])), f"{stamp} links {h['links']} → {swap(h['links'])} (areas-migrate)"))
        stale = sorted({m for m in re.findall(r"milestones/([^/\s]+)\.md", body) if m in fold})
        if stale:
            print(f"  note: {h.get('id', f)} (proposed) changes {', '.join('milestones/' + m + '.md' for m in stale)}, now folded into {into}: redo its diff against an open milestone or plan it into an area")
    if tally:
        print("  areas given: " + ", ".join(f"{a} {n}" for a, n in sorted(tally.items(), key=lambda x: known.index(x[0]) if x[0] in known else 99)))
    print(("\ndry run: nothing written; " if dry else "\n") + (f"{len(did)} change(s)" if did else "nothing to do: already moved"))
    return 0


# ---------- session start: what a new Claude session should know ----------
def items(root):
    out = []
    d = os.path.join(root, "items")
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.endswith(".md"):
            h, body = read_doc(os.path.join(d, f))
            if h and h.get("id"):
                out.append((h, body))
    return out


def replace_retry(tmp, path, wait=2.0):
    """os.replace, retried for up to `wait` s while Windows refuses it because another process has
    `path` open (the page server reading it, a hook) (BUG-016). Removes `tmp` if it finally fails.
    (The same as in serve_board.py: the scripts are standalone.)"""
    end = time.time() + wait
    while True:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if time.time() >= end:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            time.sleep(0.002)


def unique_tmp(path):
    """A temp name no other writer uses (BUG-016: they all shared `<path>.tmp`)."""
    return f"{path}.{os.getpid()}.{os.urandom(4).hex()}.tmp"


def write_atomic(path, text):
    tmp = unique_tmp(path)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    replace_retry(tmp, path)


STATUS_LOCK_STALE = 5.0  # s: a lock older than this was left by a crashed writer; take it over


def _status_lock(lock):
    """Take <orchestrator>/status/claude.lock (created exclusively). True when taken; False if it couldn't
    be had within ~10 s (the update then goes ahead without it rather than block forever)."""
    end = time.time() + 2 * STATUS_LOCK_STALE
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, str(os.getpid()).encode())
            finally:
                os.close(fd)
            return True
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > STATUS_LOCK_STALE:
                    os.remove(lock)
                    continue
            except OSError:
                pass
        except OSError:  # e.g. Windows: the lock is being deleted right now
            pass
        if time.time() >= end:
            return False
        time.sleep(0.001)


def update_status(planner, change):
    """BUG-016: the one way every writer updates <orchestrator>/status/claude.json (as in serve_board.py).
    Under a short lock (status/claude.lock): read the file, `change(st)` it in place (return False to
    leave it as it was), write it to a unique temp file and replace, retrying while Windows says it's
    in use. Returns the new status. Raises only if the replace still fails after the retries."""
    d = os.path.join(planner, "status")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "claude.json")
    lock = os.path.join(d, "claude.lock")
    got = _status_lock(lock)
    try:
        st = {}
        try:
            with open(p, encoding="utf-8") as f:
                st = json.load(f)
        except Exception:
            pass
        if not isinstance(st, dict):
            st = {}
        if change(st) is not False:
            write_atomic(p, json.dumps(st, indent=2, ensure_ascii=False))
        return st
    finally:
        if got:
            try:
                os.remove(lock)
            except OSError:
                pass


def carry_changes(st, before, after):
    """Apply to `st` what turned `before` into `after` (keys removed, added or changed), so a change
    worked out on an earlier read doesn't undo what another writer did since."""
    for k in before:
        if k not in after:
            st.pop(k, None)
    for k, v in after.items():
        if k not in before or before[k] != v:
            st[k] = v


def project_settings(repo):
    """BUG-039: the project's own Claude Code settings (settings.json, then settings.local.json), merged shallowly."""
    cfg = {}
    for n in ("settings.json", "settings.local.json"):
        fp = os.path.join(repo, ".claude", n)
        try:
            with open(fp, encoding="utf-8") as f:
                d = json.load(f)
            for k, v in (d if isinstance(d, dict) else {}).items():
                cfg[k] = {**cfg[k], **v} if isinstance(v, dict) and isinstance(cfg.get(k), dict) else v
        except (OSError, ValueError):
            pass
    return cfg


def own_hooks(repo):
    """BUG-039: the project already runs orchestrator.py from its own settings (the `hook` command put it there),
    so the plugin's hooks step aside and nothing runs twice."""
    for groups in (project_settings(repo).get("hooks") or {}).values():
        for g in groups or []:
            for h in (g or {}).get("hooks") or []:
                c = str(h.get("command", ""))
                if "orchestrator.py" in c and "--plugin" not in c and ("session-start" in c or "attention" in c):
                    return True
    return False


def plugin_statusline(repo):
    """BUG-039: plugins can't set a status line, and the usage % only reach the page through one. From the plugin's
    session-start: if the project has no `orchestrator.py usage` status line, or it points at a copy of this script that
    is gone (the plugin updated), write it (keeping any status line of the user's own, as `hook` does).
    Returns a line for the start note, or ""."""
    sl = project_settings(repo).get("statusLine")
    old = str((sl or {}).get("command", "") if isinstance(sl, dict) else "")
    me = os.path.abspath(__file__)
    if "orchestrator.py" in old and " usage " in old:
        m = re.search(r'"([^"]*orchestrator\.py)"', old)
        if not m or os.path.isfile(m.group(1)):
            return ""
    path = os.path.join(repo, ".claude", "settings.local.json")
    cfg = {}
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    if "orchestrator.py" in old and " usage " in old:
        m = re.search(r"--then (\S+)", old)
        theirs = m.group(1) if m else ""
    else:
        theirs = base64.urlsafe_b64encode(old.encode("utf-8")).decode("ascii") if old.strip() else ""
    cmd = f'"{sys.executable}" "{me}" usage --repo "{repo}"' + (f" --then {theirs}" if theirs else "")
    cfg["statusLine"] = {**(cfg.get("statusLine") if isinstance(cfg.get("statusLine"), dict) else {}), "type": "command", "command": cmd}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(cfg, f, indent=2)
            f.write("\n")
    except OSError:
        return "- The usage and context % can't reach the Tracker: writing the status line to .claude/settings.local.json failed."
    return ("- Set up the status line in .claude/settings.local.json (kept the one you had, it still shows) so the Tracker gets "
            "the usage and context %: it takes effect from the next session (or after /config reload).")


def session_start(args):
    repo = os.path.abspath(args.repo or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    root = os.path.join(repo, ".orchestrator")
    if not os.path.isdir(root):
        return 0  # not a Project Orchestrator project: say nothing
    if getattr(args, "plugin", False) and own_hooks(repo):
        return 0  # BUG-039: the project's own hook runs this; the plugin's steps aside
    setup = plugin_statusline(repo) if getattr(args, "plugin", False) else ""
    if not setup and not os.path.isfile(os.path.join(root, "status", "usage.json")) and "orchestrator.py" not in str((project_settings(repo).get("statusLine") or {}).get("command", "") if isinstance(project_settings(repo).get("statusLine"), dict) else ""):
        setup = "- The Tracker shows no usage or context %: this project has no status line saving them. Offer `orchestrator.py hook --repo .` (or install the plugin)."
    # BUG-012: a new session has no permission prompt open; a cancelled one (Esc, the session
    # closed) never got its finish or refusal, so clear the list
    # TASK-027: the previous session wrapped up for /clear: say so once, and clear it so the strip
    # goes back to "connected" when this session's waiter starts
    wrapped = None
    try:
        cp = os.path.join(root, "status", "claude.json")
        with open(cp, encoding="utf-8") as f:
            cst = json.load(f)
        seen = dict(cst) if isinstance(cst, dict) else {}  # BUG-016: what changes below is applied under the lock
        if isinstance(cst, dict) and ("waiting" in cst or "wrapup" in cst):
            cst.pop("waiting", None)
            wrapped = cst.pop("wrapup", None)
            if isinstance(wrapped, dict) and wrapped.get("at"):
                cst["wrapped_at"] = wrapped["at"]  # BUG-017: the page forgets a Wrap up press made before this
            update_status(root, lambda st: carry_changes(st, seen, cst))
    except Exception:
        pass
    proj, _ = read_doc(os.path.join(root, "project.md")) if os.path.isfile(os.path.join(root, "project.md")) else ({}, "")
    its = items(root)
    by = lambda s: [(h, b) for h, b in its if h.get("status") == s]
    queue = []
    qd = os.path.join(root, "queue")
    for f in sorted(os.listdir(qd)) if os.path.isdir(qd) else []:
        if f.endswith(".json"):
            try:
                with open(os.path.join(qd, f), encoding="utf-8") as fh:
                    queue.append(json.load(fh))
            except Exception:
                pass
    title = {h["id"]: h.get("title", "") for h, _ in its}
    here = os.path.dirname(os.path.abspath(__file__))
    py = f'"{sys.executable}"'
    pages = (proj or {}).get("pages", ".orchestrator/rounds")       # project.md may say where its round pages live
    fb = (proj or {}).get("feedback", ".orchestrator/feedback")
    L = [f"# Project Orchestrator project: {(proj or {}).get('name', os.path.basename(repo))}",
         "This repo tracks its plan and work in `.orchestrator/` with the project-orchestrator skill. The user works in the Tracker page "
         "and presses buttons there; start the server and the waiter (as background tasks) so those reach you:",
         f"    {py} \"{os.path.join(here, 'serve_board.py')}\" serve --dir {pages} --out {fb} --orchestrator .orchestrator",
         f"    {py} \"{os.path.join(here, 'serve_board.py')}\" wait --out {fb} --orchestrator .orchestrator",
         "You are the dispatcher (FEAT-028): route each press to its lane and keep the waiter running. "
         "Read the project-orchestrator skill's SKILL.md (Lanes, then Buttons) for how to handle each event; "
         "references/tracker.md has the formats, commands and the helpers' hand-off prompts.", ""]
    if setup:   # BUG-039
        L[-1:-1] = [setup]
    if isinstance(wrapped, dict):
        at = datetime.fromtimestamp(int(wrapped.get("at", 0)) / 1000).strftime("%Y-%m-%d %H:%M") if wrapped.get("at") else "?"
        L.append(f"## The last session wrapped up for /clear ({wrapped.get('state', '?')} at {at})")
        L.append("Pick up from each item's `## Progress` note and the queue below, in order (items queued `after wrap-up` "
                 "start first). Tell the user in one line that you've picked up where the last session stopped.")
        L.append("")
    if queue:
        L.append(f"## {len(queue)} request(s) queued while no session was connected")
        L.append("The waiter hands these to you first, oldest first. Tell the user you're picking them up.")
        for e in queue:
            iid = e.get("item", "")
            L.append(f"- {e.get('at', '')} {e.get('event', '?')} {iid} {title.get(iid, '')}".rstrip() + (f" (note: {e['note']})" if e.get("note") else ""))
        L.append("")

    # TASK-019: the rest comes in sections, in the order `read_order:` in project.md gives
    # (a comma list of section keys; keys it leaves out follow in the default order).
    rank = lambda h: int(float(h.get("rank") or 1e9)) if re.match(r"^\d+(\.\d+)?$", str(h.get("rank") or "")) else int(1e9)
    ids = lambda v: [x.strip() for x in re.sub(r"^after\s+", "", str(v or ""), flags=re.I).split(",") if x.strip()]
    decs = []
    dd = os.path.join(root, "decisions")
    for f in sorted(os.listdir(dd)) if os.path.isdir(dd) else []:
        if f.endswith(".md"):
            try:
                h, _ = read_doc(os.path.join(dd, f))
            except Exception:
                h = None
            if h and h.get("id"):
                decs.append(h)

    def s_progress():
        out = []
        for h, b in by("doing"):
            out.append(f"- {h['id']} {h.get('title', '')}" + (f" on branch `{h['branch']}`" if h.get("branch") else ""))
            out += ["  " + x for x in bullets(b, "Progress")[:3]]
        stopped = [(h, b) for h, b in by("planned") if h.get("branch") and bullets(b, "Progress")]
        for h, b in stopped:   # stopped part-way: ▶ Start resumes from the note
            out.append(f"- {h['id']} {h.get('title', '')} (stopped, back in planned) on branch `{h['branch']}`")
            out += ["  " + x for x in bullets(b, "Progress")[:2]]
        unmerged = [h for h, _ in by("done") if h.get("branch") and "merged" not in h["branch"]]
        if unmerged:
            out.append("- Done, not merged yet (waiting for the user's review):")
            out += [f"  - {h['id']} {h.get('title', '')} on `{h['branch'].split(' ')[0]}`" for h in unmerged]
        return "## In progress (pick up from the progress note)", out or ["- nothing in progress"]

    def s_waiting():
        rev, inbox = by("done"), by("inbox")
        prop = [d for d in decs if d.get("status") == "proposed"]
        out = [f"- To review: {len(rev)}" + (f" ({', '.join(h['id'] for h, _ in rev)})" if rev else ""),
               f"- Inbox to triage: {len(inbox)}"]
        if prop:
            out.append(f"- Decisions waiting for their OK: {len(prop)} ({', '.join(d['id'] for d in prop)})")
        return "## Waiting on the user", out

    def s_queue():
        queued = [h for h, _ in its if h.get("status") == "planned" and h.get("queued")]
        order, seen = [], set()

        def walk(iid):
            for q in sorted((q for q in queued if q["id"] not in seen and iid in ids(q["queued"])), key=rank):
                seen.add(q["id"]); order.append(q); walk(q["id"])
        for h, _ in by("doing"):
            walk(h["id"])
        for h, _ in its:
            if h.get("status") not in ("doing", "planned"):
                walk(h["id"])
        for q in sorted((q for q in queued if q["id"] not in seen), key=rank):
            seen.add(q["id"]); order.append(q); walk(q["id"])
        out = [f"{n}. {q['id']} {q.get('title', '')} ({q['queued']})" for n, q in enumerate(order, 1)]
        return "## Up next (queued, in order)", out or ["- nothing queued"]

    def s_decisions():
        ok = [d for d in decs if d.get("status") == "accepted" and not d.get("superseded_by")]
        ok.sort(key=lambda d: (d.get("made", ""), d["id"]), reverse=True)
        out = [f"- {d['id']} {d.get('title', '')} ({d.get('area') or 'general'}, {(d.get('made') or '?').split(' ')[0]})" for d in ok[:10]]
        more = f" (newest first; {len(ok) - 10} older in .orchestrator/decisions/)" if len(ok) > 10 else " (newest first)"
        return "## Recent decisions" + (more if ok else ""), out or ["- none recorded yet (.orchestrator/decisions/)"]

    def s_plan():
        """D-125 / D-131: the areas (they never close) with their open work, and each open parent with its progress.
        Milestones and plan changes are history: named once, never planned into."""
        out = []
        ids = {h.get("id") for h, _ in its}
        work = [h for h, _ in its if not heading(h, ids)]   # BUG-018: a parent is its tasks' heading: its tasks count
        kids = lambda f: [h for h in work if h.get("part_of") == f["id"] or h.get("id") in split_list(f.get("tasks"))]
        parents = [h for h, _ in its if heading(h, ids) and h.get("status") not in ("verified", "dismissed", "merged")]
        areas = read_headers(root, "areas")
        named = [a["id"] for a in areas] + sorted({h.get("area") for h in work if h.get("area")} - {a["id"] for a in areas})
        name = {a["id"]: a.get("name", "") for a in areas}
        if named:
            out.append("- Areas (they never close; open = inbox, planned, doing, in review):")
        for a in named:
            mine = [h for h in work if h.get("area") == a and h.get("status") in ("inbox", "planned", "doing", "done")]
            kinds = [f"{sum(1 for h in mine if h.get('status') == s)} {w}" for s, w in
                     (("doing", "doing"), ("done", "in review"), ("planned", "planned"), ("inbox", "inbox"))
                     if any(h.get("status") == s for h in mine)]
            out.append(f"  - {a} {name.get(a, '')}".rstrip() + f": {len(mine)} open" + (f" ({', '.join(kinds)})" if kinds else ""))
            for f in [f for f in parents if (f.get("area") or (kids(f)[:1] or [{}])[0].get("area")) == a]:
                ts = kids(f)
                k = sum(1 for t in ts if t.get("status") in ("verified", "merged"))
                out.append(f"    - parent {f['id']} {f.get('title', '')}: {k}/{len(ts)} tasks verified")
        none = [h for h in work if not h.get("area") and h.get("status") in ("inbox", "planned", "doing", "done")]
        if none:
            out.append(f"- no area yet: {len(none)} item(s)" + (f" ({', '.join(h['id'] for h in none)})" if len(none) <= 3 else ""))
        if not named and not none:
            out.append("- no work planned yet")
        planned = sorted((h for h, _ in by("planned")), key=rank)
        if planned:
            out.append(f"- Next planned: {planned[0]['id']} {planned[0].get('title', '')}")
        old = [h["id"] for h in read_headers(root, "milestones")] + [h["id"] for h in read_headers(root, "plan-changes")]
        if old:
            out.append(f"- History only (read, never plan into): {', '.join(old)}")
        if (proj or {}).get("plan"):
            out.append(f"- Full plan page: {proj['plan']}")
        return "## The plan (areas with their open work; parents with their tasks' progress)", out

    sections = {"progress": s_progress, "waiting": s_waiting, "queue": s_queue, "decisions": s_decisions, "plan": s_plan}
    order = []
    for k in [x.strip().lower() for x in (proj or {}).get("read_order", "").split(",")] + ["progress", "waiting", "queue", "decisions", "plan"]:
        if k in sections and k not in order:
            order.append(k)
    # BUG-037: Merge & done presses not merged yet come first, whatever the reading order: they must never be lost
    mg = by("merging")
    if mg:
        L += ["## FIRST: Merge & done pressed, not merged yet (merge these before anything else)"]
        L += [f"- {h['id']} {h.get('title', '')} on `{(h.get('branch') or '').split(' ')[0]}`" for h, _ in mg] + [""]
    for k in order:
        head, body = sections[k]()
        L += [head] + body + [""]
    text = "\n".join(L).rstrip() + "\n"
    # utf-8 whatever the console's code page: titles hold → and other non-cp1252 characters
    sys.stdout.flush()
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0


def hook(args):
    repo = os.path.abspath(args.repo)
    # settings.local.json: the command holds this machine's paths, so it stays out of git
    path = os.path.join(repo, ".claude", "settings.local.json")
    base = f'"{sys.executable}" "{os.path.abspath(__file__)}"'
    want = {  # event -> (the orchestrator.py subcommand it runs, the full command)
        "SessionStart": ("session-start", f'{base} session-start --repo "{repo}"'),
        # BUG-008: a permission prompt shows on the page, and clears once Claude moves on
        "Notification": ("attention", f'{base} attention --repo "{repo}"'),
        "PostToolUse": ("attention", f'{base} attention --repo "{repo}"'),
        # BUG-012: each prompt tracked by its tool call, so only its own answer clears it
        "PermissionRequest": ("attention", f'{base} attention --repo "{repo}"'),
        "PermissionDenied": ("attention", f'{base} attention --repo "{repo}"'),
    }
    cfg = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    for event, (sub, cmd) in want.items():
        groups = cfg.setdefault("hooks", {}).setdefault(event, [])
        for g in groups:
            for h in g.get("hooks", []):
                if "orchestrator.py" in h.get("command", "") and sub in h.get("command", ""):
                    h["command"] = cmd
                    break
            else:
                continue
            break
        else:
            groups.append({"hooks": [{"type": "command", "command": cmd}]})
        print(f"  {event} hook: {cmd}")
    # BUG-011: a status line that saves the usage percentages for the page. A status line of the
    # user's own is kept: `usage --then` runs it after saving and prints its output instead.
    sl = cfg.get("statusLine") if isinstance(cfg.get("statusLine"), dict) else {}
    old = str(sl.get("command", "") or "")
    if "orchestrator.py" in old and " usage " in old:
        m = re.search(r"--then (\S+)", old)
        theirs = m.group(1) if m else ""
    else:
        theirs = base64.urlsafe_b64encode(old.encode("utf-8")).decode("ascii") if old.strip() else ""
    cmd = f'{base} usage --repo "{repo}"' + (f" --then {theirs}" if theirs else "")
    cfg["statusLine"] = {**sl, "type": "command", "command": cmd}
    print(f"  statusLine: {cmd}" + ("  (runs your own status line after it)" if theirs else ""))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    print(f"  in {path}")
    return 0


def usage(args):
    """Claude Code status line (BUG-011), its JSON on stdin. Saves `rate_limits` (the 5-hour and weekly
    usage, only there when Claude Code knows them) and the context % (TASK-028: `context_window`, as
    `context`) to .orchestrator/status/usage.json for the Tracker and
    prints a short line for the terminal. With --then, runs the user's own status line (base64) on the
    same input and prints its output instead. Never fails: exit 0 whatever the input."""
    raw = b""
    line = ""
    try:
        raw = sys.stdin.buffer.read()
    except Exception:
        pass
    try:
        try:
            data = json.loads(raw.decode("utf-8", "replace") or "{}")
        except Exception:
            data = {}
        rl = data.get("rate_limits") if isinstance(data, dict) else None
        out, parts = {}, []
        for key, label in (("five_hour", "5h"), ("seven_day", "week")):
            w = rl.get(key) if isinstance(rl, dict) else None
            if not isinstance(w, dict):
                continue
            try:
                pct = float(w.get("used_percentage"))
            except Exception:
                continue
            try:
                resets = int(float(w.get("resets_at")))
            except Exception:
                resets = None
            out[key] = {"pct": round(pct, 1), "resets_at": resets}
            parts.append(f"{label} {round(pct)}%")
        # TASK-028: how full this session's context is (`context_window`, missing early in a session)
        cw = data.get("context_window") if isinstance(data, dict) else None
        if isinstance(cw, dict):
            try:
                cp = float(cw.get("used_percentage"))
            except Exception:
                try:
                    cp = 100 - float(cw.get("remaining_percentage"))
                except Exception:
                    cp = None
            if cp is not None and 0 <= cp <= 100:
                out["context"] = {"pct": round(cp, 1)}
                parts.append(f"context {round(cp)}%")
        line = " · ".join(parts)
        pl = os.path.join(os.path.abspath(args.repo), ".orchestrator")
        if out and os.path.isdir(pl):
            out["at"] = int(datetime.now().timestamp() * 1000)
            p = os.path.join(pl, "status", "usage.json")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            write_atomic(p, json.dumps(out, indent=2))  # BUG-016: unique temp name, replace retried
    except Exception:
        pass
    try:
        if args.then:
            cmd = base64.urlsafe_b64decode(args.then.encode("ascii")).decode("utf-8")
            # run it the way Claude Code runs a status line: in Git Bash on Windows, sh elsewhere
            bash = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH", "")
            if os.name == "nt" and not os.path.isfile(bash):
                d = os.path.dirname(shutil.which("git") or "")   # …\Git\cmd or …\Git\mingw64\bin
                for _ in range(3):
                    d = os.path.dirname(d)
                    if d and os.path.isfile(os.path.join(d, "bin", "bash.exe")):
                        bash = os.path.join(d, "bin", "bash.exe")
                        break
            argv = [bash, "-c", cmd] if os.name == "nt" and os.path.isfile(bash) else cmd
            r = subprocess.run(argv, shell=isinstance(argv, str), input=raw, capture_output=True, timeout=15)
            if r.stdout.strip():
                sys.stdout.flush()
                sys.stdout.buffer.write(r.stdout)
                sys.stdout.buffer.flush()
                return 0
    except Exception:
        pass
    try:
        sys.stdout.flush()
        sys.stdout.buffer.write(line.encode("utf-8"))
        sys.stdout.buffer.flush()
    except Exception:
        pass
    return 0


def prompt_what(data):
    """A short "what it wants" for a permission prompt: the command, path, URL or pattern."""
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    for k in ("command", "file_path", "notebook_path", "path", "url", "pattern", "query", "prompt", "description"):
        if isinstance(ti.get(k), str) and ti[k].strip():
            return " ".join(ti[k].split())[:200]
    v = next((x for x in ti.values() if isinstance(x, str) and x.strip()), "")
    return " ".join(v.split())[:200]


def attention(args):
    """Claude Code hook, JSON on stdin. Keeps the permission prompts open in the terminal in
    `waiting` in .orchestrator/status/claude.json so the Tracker shows them (BUG-008, BUG-012):

      waiting: {kind, message, item, at,          <- the oldest prompt (what older pages read)
                prompts: [{id, tool, what, item, at}, ...]}

    PermissionRequest adds a prompt, keyed by its tool call (tool_use_id). Only that same call's
    PostToolUse / PostToolUseFailure or PermissionDenied removes it, so other tasks' tool calls
    don't clear it. Fallback for a Claude Code without PermissionRequest: a "permission"
    Notification adds a prompt with no id, which any finished tool call clears (as before).
    Idle "waiting for your input" notifications are ignored: between button presses that's normal.
    Prints nothing (so the normal prompt still shows) and never fails: a hook must not get in
    Claude's way."""
    args.repo = os.path.abspath(args.repo or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    if getattr(args, "plugin", False):   # BUG-039: the plugin's hook steps aside when the project has its own
        try:
            if not os.path.isdir(os.path.join(args.repo, ".orchestrator")) or own_hooks(args.repo):
                try:
                    sys.stdin.buffer.read()
                except Exception:
                    pass
                return 0
        except Exception:
            return 0
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except Exception:
        data = {}
    try:
        if not isinstance(data, dict):
            return 0
        p = os.path.join(os.path.abspath(args.repo), ".orchestrator", "status", "claude.json")
        if not os.path.isdir(os.path.dirname(p)):
            return 0
        if data.get("hook_event_name") in ("PostToolUse", "PostToolUseFailure", "PermissionDenied"):
            try:  # most tool calls: no prompt is open, nothing to clear, so don't take the lock
                with open(p, encoding="utf-8") as f:
                    if "waiting" not in json.load(f):
                        return 0
            except Exception:
                pass

        def change(st):  # BUG-016: under the status lock, so a heartbeat or step can't undo it
            now = int(datetime.now().timestamp() * 1000)
            w = st.get("waiting") if isinstance(st.get("waiting"), dict) else {}
            old = w.get("prompts")
            if isinstance(old, list):
                prompts = [x for x in old if isinstance(x, dict)]
            elif w:  # the single flag an older hook wrote: keep it as a prompt with no id
                prompts = [{"id": "", "tool": "", "what": str(w.get("message", "")), "item": w.get("item", ""), "at": w.get("at", now)}]
            else:
                prompts = []
            before = json.dumps(prompts)
            event = data.get("hook_event_name", "")
            tid = str(data.get("tool_use_id", "") or "")
            msg = str(data.get("message", ""))
            if event == "PermissionRequest":
                prompts = [x for x in prompts if x.get("id")]  # a Notification fallback for this same prompt isn't needed
                if not any(x.get("id") == tid for x in prompts) or not tid:
                    prompts.append({"id": tid, "tool": str(data.get("tool_name", "")), "what": prompt_what(data),
                                    "item": st.get("item", ""), "at": now})
            elif event == "Notification":
                if not ("permission" in msg.lower() or data.get("notification_type") == "permission_prompt"):
                    return False
                if any(x.get("id") for x in prompts):
                    return False  # this Claude Code has PermissionRequest: those entries already say it
                prompts = [{"id": "", "tool": "", "what": msg[:300], "item": st.get("item", ""), "at": now}]
            elif event in ("PostToolUse", "PostToolUseFailure", "PermissionDenied"):  # only that call's prompt goes
                prompts = [x for x in prompts if x.get("id") and x.get("id") != tid]
            else:
                return False
            if json.dumps(prompts) == before:
                return False
            if prompts:
                f0 = prompts[0]
                st["waiting"] = {"kind": "permission", "message": " ".join(x for x in (f0.get("tool", ""), f0.get("what", "")) if x)[:300],
                                 "item": f0.get("item", ""), "at": f0.get("at", now), "prompts": prompts}
            else:
                st.pop("waiting", None)
        update_status(os.path.dirname(os.path.dirname(p)), change)
    except Exception:
        pass
    return 0


def git(repo, *a):
    r = subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit("git " + " ".join(a) + ": " + r.stderr.strip())
    return r.stdout


def review(args):
    """Write .orchestrator/review/<ID>.md: the item branch's changes against main (stat + diff,
    leaving out .orchestrator itself), which the item page shows under Claude's summary."""
    repo = os.path.abspath(args.repo)
    root = os.path.join(repo, ".orchestrator")
    it = next((h for h, _ in items(root) if h.get("id") == args.item), None)
    if not it:
        sys.exit(f"no item {args.item}")
    branch = (it.get("branch") or "").split(" ")[0]
    if not branch:
        sys.exit(f"{args.item} has no branch: field")
    base = args.base or "main"
    stacked = (it.get("base") or "").split(" ")[0]
    if not args.base and stacked and stacked != "main":
        # FEAT-002: built on another item's branch. Compare with it while it's unmerged, so the
        # review shows only this item's own changes.
        has = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", stacked], capture_output=True).returncode == 0
        merged = has and subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", stacked, "main"], capture_output=True).returncode == 0
        if has and not merged:
            base = stacked
    rng = f"{base}...{branch}"
    excl = ["--", ".", ":(exclude).orchestrator"]
    stat = git(repo, "diff", "--stat=100", rng, *excl).rstrip()
    log = git(repo, "log", "--format=%h %s", f"{base}..{branch}").rstrip()
    diff = git(repo, "diff", "--no-color", rng, *excl)
    cut = ""
    if len(diff) > args.max:
        diff = diff[:args.max]
        diff = diff[:diff.rfind("\n") + 1]
        cut = f"\nThe diff is cut at {args.max // 1000} KB. The full one: `git diff {rng}`\n"
    os.makedirs(os.path.join(root, "review"), exist_ok=True)
    out = os.path.join(root, "review", args.item + ".md")
    fence = "````" if "```" in diff else "```"
    text = (f"---\nid: {args.item}\nbranch: {branch}\nbase: {base}\nmade: {datetime.now():%Y-%m-%d %H:%M}\n---\n\n"
            f"## Commits\n{log or '(none)'}\n\n## Stat\n{stat or '(no changes outside .orchestrator)'}\n\n"
            f"## Diff\n{fence}diff\n{diff}{fence}\n{cut}")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(out)


# the error line that names the failure: specific ones (AssertionError: …, panic: …) before summaries (FAILED, 1 failed)
ERR_RES = [re.compile(r"\b\w*(Error|Exception)\b\s*:|\bassert(ion)?\b|\bpanic(ked)?\b|\bfatal\b", re.I),
           re.compile(r"(error|exception|fail|failed|failure|traceback)", re.I)]
NOISE_RE = re.compile(r"0x[0-9a-f]+|\d+(\.\d+)?|'[^']*'|\"[^\"]*\"|\s+", re.I)


def failure(args):
    """File a failing test run that is outside the item Claude is working on as an inbox bug.
    The same failure again (same command, same first error line once numbers, addresses and
    quoted values are stripped) adds a "seen again" line to the open item instead of a new one."""
    repo = os.path.abspath(args.repo)
    root = os.path.join(repo, ".orchestrator")
    out = sys.stdin.read() if args.output == "-" else open(args.output, encoding="utf-8", errors="replace").read()
    lines = out.rstrip("\n").split("\n")
    first = next((l.strip() for rx in ERR_RES for l in lines if rx.search(l)), lines[-1].strip() if lines else "")
    import hashlib
    key = hashlib.sha1((args.run_cmd.strip() + "|" + NOISE_RE.sub(" ", first).strip().lower()).encode()).hexdigest()[:10]
    now = datetime.now()
    when = f"{now:%Y-%m-%d %H:%M}"
    during = f" while working on {args.during}" if args.during else ""
    for h, body in items(root):
        if h.get("failure_key") == key and h.get("status") not in ("verified", "dismissed", "merged"):
            path = os.path.join(root, "items", h["id"] + ".md")
            text = open(path, encoding="utf-8").read().rstrip("\n")
            text += f"\n- {when} Claude saw the same failure again{during} (exit {args.exit})\n"
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            print(f"{h['id']} (seen again)")
            return
    used = [int(h["id"].split("-")[1]) for h, _ in items(root) if h.get("id", "").startswith("BUG-") and h["id"].split("-")[1].isdigit()]
    n = max(used, default=0) + 1
    while os.path.exists(os.path.join(root, "items", f"BUG-{n:03d}.md")):
        n += 1
    iid = f"BUG-{n:03d}"
    clean = re.sub(r"^[A-Z]\s{2,}", "", first)  # pytest's "E   " marker
    title = args.title or ("Test failure: " + clean)[:120]
    tail = "\n".join(lines[-args.tail:])
    fence = "````" if "```" in tail else "```"
    h = {"id": iid, "type": "bug", "title": title, "status": "inbox", "source": "claude-test",
         "created": f"{now:%Y-%m-%d}", "failure_key": key}
    if args.during:
        h["found_during"] = args.during
    if args.area:
        h["suggest_area"] = args.area
    if args.links:
        h["suggest_links"] = args.links
    if args.priority:
        h["suggest_priority"] = args.priority
    if args.why:
        h["suggest_why"] = args.why
    body = (f"\n## Failure\n- Command: `{args.run_cmd}` (exit {args.exit}){during}\n- First error: `{clean[:300]}`\n"
            + (f"- {args.note}\n" if args.note else "")
            + f"\n{fence}text\n{tail}\n{fence}\n\n## History\n- {when} filed by Claude from a failing test run{during}\n")
    write_new(os.path.join(root, "items", iid + ".md"), header(h, body))
    print(iid)


def worktree(args):
    """Parallel work: give an item its own git worktree (next to the repo) on its own branch,
    and record it on the item (worktree:, branch:). --remove takes it away after the merge."""
    repo = os.path.abspath(args.repo)
    root = os.path.join(repo, ".orchestrator")
    it = next((h for h, _ in items(root) if h.get("id") == args.item), None)
    if not it:
        sys.exit(f"no item {args.item}")
    path = os.path.join(os.path.dirname(repo), os.path.basename(repo) + "-worktrees", args.item)
    if args.remove:
        wt = it.get("worktree") or path
        if os.path.isdir(wt):
            git(repo, "worktree", "remove", wt)
        git(repo, "worktree", "prune")
        try:
            os.rmdir(os.path.dirname(wt))  # the <repo>-worktrees folder, once it's empty
        except OSError:
            pass
        print(f"removed {wt}")
        return
    slug = re.sub(r"[^a-z0-9]+", "-", (it.get("title") or "").lower()).strip("-")[:30].rstrip("-") or "work"
    branch = (it.get("branch") or "").split(" ")[0] or f"item/{args.item}-{slug}"
    exists = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", branch], capture_output=True).returncode == 0
    if not os.path.isdir(path):
        git(repo, "worktree", "add", path, branch) if exists else git(repo, "worktree", "add", "-b", branch, path, args.base or "main")
    p = os.path.join(root, "items", args.item + ".md")
    text = open(p, encoding="utf-8").read()
    head, sep, body = text.partition("\n---\n")
    for k, v in (("branch", branch), ("worktree", path)):
        if re.search(rf"^{k}:", head, re.M):
            head = re.sub(rf"^{k}:.*$", lambda m, k=k, v=v: f"{k}: {v}", head, flags=re.M)  # v may hold backslashes
        else:
            head += f"\n{k}: {v}"
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(head + sep + body)
    print(path)


# ---------- decisions (T4): one file per decision in .orchestrator/decisions/D-NNN.md ----------
DEC_KEYS = ["id", "title", "area", "status", "source", "made", "supersedes", "superseded_by", "kind"]


def decisions(root):
    """[(header, body, path)] for every decision file, in ID order."""
    d = os.path.join(root, "decisions")
    out = []
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if re.match(r"^D-\d+\.md$", f):
            h, body = read_doc(os.path.join(d, f))
            if h:
                out.append((h, body, os.path.join(d, f)))
    return out


def one_line(s, n=140):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1].rstrip(" ,;:") + "…"


def write_decision(root, title, decision, why="", alternatives=(), area="planning", status="accepted",
                   source="you", made=None, supersedes=None, kind=None, history=None):
    """Write the next free D-NNN.md and return its ID. The number is claimed with O_EXCL, so two
    writers (the server and a command) never get the same one."""
    d = os.path.join(root, "decisions")
    os.makedirs(d, exist_ok=True)
    made = made or datetime.now().strftime("%Y-%m-%d %H:%M")
    n = max([int(f[2:-3]) for f in os.listdir(d) if re.match(r"^D-\d+\.md$", f)], default=0) + 1
    while True:
        iid = f"D-{n:03d}"
        path = os.path.join(d, iid + ".md")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            n += 1
    h = {"id": iid, "title": one_line(title, 160), "area": one_line(area or "planning", 40), "status": status,
         "source": source, "made": made, "supersedes": supersedes, "kind": kind}
    alts = [a for a in alternatives if str(a).strip()]
    body = (f"\n## Decision\n{decision.strip()}\n\n## Why\n{(why or '(not given)').strip()}\n\n## Alternatives\n"
            + ("".join(f"- {one_line(a, 300)}\n" for a in alts) if alts else "- none recorded\n")
            + f"\n## History\n- {history or made + (' proposed' if status == 'proposed' else ' decided') + ' (' + source + ')'}"
            + (f"; replaces {supersedes}" if supersedes and not history else "") + "\n")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(header({k: h.get(k) for k in DEC_KEYS}, body))
    if supersedes:
        mark_superseded(root, supersedes, iid, made)
    return iid


def mark_superseded(root, old, new, when):
    """The old decision gets superseded_by: <new>, status: superseded and a History line."""
    p = os.path.join(root, "decisions", old + ".md")
    text = open(p, encoding="utf-8").read().replace("\r\n", "\n")
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        return
    head, body = m.group(1), m.group(2)
    for k, v in (("status", "superseded"), ("superseded_by", new)):
        if re.search(rf"^{k}:", head, re.M):
            head = re.sub(rf"^{k}:.*$", f"{k}: {v}", head, flags=re.M)
        else:
            head += f"\n{k}: {v}"
    line = f"- {when} superseded by {new}"
    if re.search(r"^## History\s*$", body, re.M):
        body = body.rstrip("\n") + "\n" + line + "\n"
    else:
        body = body.rstrip("\n") + "\n\n## History\n" + line + "\n"
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"---\n{head}\n---\n{body}")


def decide(args):
    root = os.path.join(os.path.abspath(args.repo), ".orchestrator")
    if args.supersedes and not os.path.isfile(os.path.join(root, "decisions", args.supersedes + ".md")):
        sys.exit(f"no decision {args.supersedes}")
    iid = write_decision(root, args.title, args.decision or args.title, args.why or "", args.alternative or [],
                         area=args.area, status=args.status, source=args.source, supersedes=args.supersedes,
                         kind=args.kind)
    print(iid)


# Round answers -> decisions. The feedback .md (written by the round page) is the input; the round
# page itself (for the other choices on each card) and the .json state next to it are optional.
AREA_WORDS = [  # first match wins; checked against the question (and answer)
    ("protocol", r"gdl|nmea|mavlink|ads-b|\bicd|frame|crc|checksum|message|protocol|field|binary|yaml"),
    ("build", r"language|generator|compiler|generated code|c \+\+|c\+\+|misra|depend|code run|platform"),
    ("testing", r"\btest|prove|proof|\bci\b|works\?"),
    ("git", r"branch|worktree|commit|merge|lands in the code"),
    ("sessions", r"session|catch up|hook"),
    ("decisions", r"decision"),
    ("tracker", r"\bitems?\b|issue|bug|triage|inbox|tracker|queue|review|evidence"),
    ("ui", r"page|view|tab\b|layout|look|card|drawer|screen|button|drag"),
]
FB_STAMP = re.compile(r"^(.*)-(\d{8})-(\d{6})$")


def guess_area(*texts):
    t = " ".join(texts).lower()
    return next((a for a, rx in AREA_WORDS if re.search(rx, t)), "planning")


def parse_feedback(text):
    """{'playback': [(i, verdict, text, actually)], 'questions': [(n, title, [lines])]}"""
    sec, pb, qs, fence = "", [], [], False
    for line in text.replace("\r\n", "\n").split("\n"):
        if not fence and line.startswith("## "):
            sec = line[3:].strip().lower()
            continue
        if sec.startswith("playback"):
            m = re.match(r"^- (RIGHT|WRONG|not checked): (.*)$", line)
            if m:
                pb.append([len(pb) + 1, m.group(1), m.group(2).strip(), ""])
            elif pb and line.strip().startswith("actually:"):
                pb[-1][3] = line.strip()[len("actually:"):].strip()
        elif sec in ("answers", "open decisions"):
            m = None if fence else re.match(r"^(\d+)\. (.+)$", line)
            if m:
                qs.append((int(m.group(1)), m.group(2).strip(), []))
            elif qs:
                qs[-1][2].append(line)
            if line.strip().startswith("```"):
                fence = not fence
    return {"playback": pb, "questions": qs}


def read_answer(lines):
    """-> (kind, answer text, note, chosen option key or None). Empty answer and note = skipped."""
    note, main = "", []
    for l in lines:
        s = l.strip()
        if s.startswith("note:"):
            note = s[5:].strip()
        elif s:
            main.append(l.rstrip()[3:] if l.startswith("   ") else l.rstrip())
    if any("(not reordered" in l for l in main):
        return "rank", "", note, None  # nothing touched: Claude's order stands, not your decision
    if main and re.match(r"^\d+\. ", main[0]):
        return "rank", "\n".join(main), note, None
    if main and main[0].startswith("- "):
        kept = [l for l in main if not l.startswith("- (no answer)")]
        return "pairs", "\n".join(kept), note, None
    ans = "\n".join(main).strip()
    if ans.startswith(("(no choice)", "(no answer)")):
        ans = ""
    m = re.match(r"^([^\s·][^·\n]{0,23}?) · (.*?)( \(Claude's pick\))?$", ans)  # "B · A branch per item"
    if m:
        return "options", m.group(2), note, m.group(1)
    return "text", ans, note, None


def find_page(pages, board):
    """The round page whose ROUND.id is <board> (usually <board>.html), or None."""
    if not pages or not os.path.isdir(pages):
        return None
    rx = re.compile(r"ROUND\s*=\s*\{\s*id:\s*\"" + re.escape(board) + "\"")
    cands = [board + ".html"] + sorted(f for f in os.listdir(pages) if f.endswith(".html") and f != board + ".html")
    for f in cands:
        p = os.path.join(pages, f)
        if os.path.isfile(p):
            try:
                t = open(p, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            if rx.search(t):
                return t
    return None


def page_questions(page):
    """[{id, type, area, options: [(key or None, title, rec)]}] in page order (regex, not a JS parser)."""
    if not page:
        return [], ""
    js_str = r'"((?:[^"\\]|\\.)*)"'
    unq = lambda s: re.sub(r'\\(.)', r'\1', s)
    r0 = max(page.find("const ROUND"), 0)
    start = page.find("questions:", r0)
    ma = re.search(r"\n  area:\s*" + js_str, page[r0:start if start > 0 else len(page)])  # ROUND.area (optional)
    if start < 0:
        return [], unq(ma.group(1)) if ma else ""
    ends = [i for i in (page.find("nextOptions:", start), page.find("\n  missed:", start)) if i > 0]
    seg = page[start:min(ends) if ends else len(page)]
    heads = list(re.finditer(r"\{\s*id:\s*\"([^\"]+)\",\s*type:\s*\"(\w+)\"", seg))
    out = []
    for k, h in enumerate(heads):
        part = seg[h.start():heads[k + 1].start() if k + 1 < len(heads) else len(seg)]
        q = {"id": h.group(1), "type": h.group(2), "options": []}
        a = re.search(r"\barea:\s*" + js_str, part)
        q["area"] = unq(a.group(1)) if a else ""
        if q["type"] == "options":
            for o in re.finditer(r"\{\s*key:\s*" + js_str + r",\s*title:\s*" + js_str + r"(.*?)(?=\{\s*key:|\Z)", part, re.S):
                q["options"].append((unq(o.group(1)), unq(o.group(2)), bool(re.search(r"\brec:\s*true", o.group(3)))))
        elif q["type"] in ("chips", "rank"):
            o = re.search(r"\boptions:\s*\[(.*?)\]", part, re.S)
            if o:
                q["options"] = [(None, unq(s), False) for s in re.findall(js_str, o.group(1))]
        out.append(q)
    return out, unq(ma.group(1)) if ma else ""


def log_round(root, feedback, pages=None, area=None, quiet=False):
    """Log a sent round's answers as accepted decisions; return the new IDs. Safe to rerun: a round
    file already logged is skipped, and the same answer sent again isn't logged twice. A changed
    answer to the same question (the round sent again) supersedes the earlier decision."""
    root = os.path.abspath(root)
    fname = os.path.basename(feedback)
    m = FB_STAMP.match(os.path.splitext(fname)[0])
    board = m.group(1) if m else os.path.splitext(fname)[0]
    made = (f"{m.group(2)[:4]}-{m.group(2)[4:6]}-{m.group(2)[6:]} {m.group(3)[:2]}:{m.group(3)[2:4]}" if m
            else datetime.now().strftime("%Y-%m-%d %H:%M"))
    with open(feedback, encoding="utf-8") as fh:
        fb = parse_feedback(fh.read())
    state = {}
    js = os.path.splitext(feedback)[0] + ".json"
    if os.path.isfile(js):
        try:
            with open(js, encoding="utf-8") as fh:
                state = json.load(fh) or {}
        except Exception:
            state = {}
    if pages is None:
        proj = os.path.join(root, "project.md")
        ph = read_doc(proj)[0] if os.path.isfile(proj) else None
        pages = os.path.join(os.path.dirname(root), (ph or {}).get("pages") or ".orchestrator/rounds")
    pqs, round_area = page_questions(find_page(pages, board))
    existing = decisions(root)
    made_ids = []

    def log(n, title, decision, why, alts, ar, what="your answer"):
        src = f"round:{board}#{n}"
        same = [(h, b) for h, b, _ in existing if h.get("source") == src]
        if any(fname in b for h, b in same):
            return  # this round file is logged already
        live = [h for h, _ in same if h.get("status") != "superseded"]
        if any(h.get("title") == one_line(title, 160) for h in live):
            return  # the same answer, sent again
        old = live[-1]["id"] if live else None
        iid = write_decision(root, title, decision, why, alts, area=ar, status="accepted", source=src, made=made,
                             supersedes=old, history=f"{made} logged from round {board} ({what}; {fname})")
        made_ids.append(iid)
        if not quiet:
            print(f"{iid}  {src}  {one_line(title, 80)}")

    for n, title, lines in fb["questions"]:
        kind, ans, note, key = read_answer(lines)
        if not ans and not note:
            continue  # skipped: not a decision
        pq = pqs[n - 1] if 0 < n <= len(pqs) else {"id": "", "type": "", "area": "", "options": []}
        picked = None
        if pq["type"] == "chips" and isinstance((state.get("chips") or {}).get(pq["id"]), list):
            # the .json keeps the ticked chips apart from the typed note (the .md joins them with commas)
            picked = state["chips"][pq["id"]]
            note = note or str((state.get("a") or {}).get(pq["id"]) or "").strip()
            if not picked and not note:
                continue
        q = title.rstrip("?.")
        if kind == "rank":
            short = ", ".join(re.sub(r"^\d+\. ", "", l) for l in ans.split("\n")[:3]) + (" …" if ans.count("\n") > 2 else "")
            dtitle = f"{q}: {short or note}"
            said = f"Your order:\n{ans}" if ans else ""
        elif picked is not None:
            dtitle = f"{q}: {', '.join(picked) or note}" + (f" ({note})" if picked and note else "")
            said = "Chosen:\n" + "".join(f"- {p}\n" for p in picked) if picked else ""
        else:
            plain = " ".join(re.sub(r"```\w*", " ", ans or note).split())  # a pasted sample loses its fence
            if kind == "pairs":
                plain = "; ".join(l[2:] for l in ans.split("\n") if l.startswith("- ")) or note
            dtitle = f"{q}: {plain}"
            chose = key if key == ans else f"{key} · {ans}"  # options keyed by their own name ("C++")
            said = (f"Chosen: {chose}" if key else f"Answer:\n{ans}" if "\n" in ans else f"Answer: {ans}") if ans else ""
        dec = f"Asked: {title}\n\n" + (said.rstrip("\n") + "\n\n" if said else "") + (f"Your note: {note}" if note else "")
        shown = ("\n".join(picked) if picked is not None else (chose if key else ans)) or ""
        quote = "\n".join("> " + l for l in shown.split("\n") if l.strip())
        why = f"Your answer in round {board}:\n\n" + (quote + "\n" if quote else "") + (f">\n> note: {note}\n" if quote and note else f"> note: {note}\n" if note else "")
        alts = []
        if pq["type"] == "options":
            chosen = key or ((state.get("chips") or {}).get(pq["id"]) or [None])[0]
            alts = [(k if k == t else f"{k} · {t}") + (" (Claude's pick)" if rec else "") for k, t, rec in pq["options"] if k != chosen]
        elif pq["type"] == "chips":
            have = picked if picked is not None else [t for _, t, _ in pq["options"] if t in ans]
            alts = [t for _, t, _ in pq["options"] if t not in have]
            if pq["options"] and not alts:
                alts = ["none: you picked every choice on the card"]
        ar = area or pq.get("area") or round_area or (guess_area(title) if guess_area(title) != "planning" else guess_area(title, ans))
        log(n, dtitle, dec, why, alts, ar)
    for i, verdict, text, actually in fb["playback"]:
        if verdict != "WRONG" or not actually:
            continue  # playback checks are confirmations; only a correction is a decision
        first = re.split(r"(?<=[.!?])\s", text, 1)[0].rstrip(".")
        dtitle = f"{one_line(first, 90)} → actually: {actually}"
        dec = f"Claude's reading was:\n\n> {text}\n\nYou marked it wrong. Actually: {actually}"
        why = f"Your correction in round {board}'s playback:\n\n> actually: {actually}\n"
        log(f"pb{i}", dtitle, dec, why, [f"(Claude's reading) {text}"],
            area or round_area or guess_area(text, actually), what="your correction")
    return made_ids


def log_round_cmd(args):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # like session-start: titles hold → etc.
    except Exception:
        pass
    root = os.path.join(os.path.abspath(args.repo), ".orchestrator")
    total = 0
    for fb in args.feedback:
        ids = log_round(root, fb, pages=args.pages, area=args.area)
        total += len(ids)
        print(f"{os.path.basename(fb)}: {len(ids)} new decision(s)")
    if len(args.feedback) > 1:
        print(f"{total} new decision(s) in all")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--repo", required=True)
    i.add_argument("--name", required=True)
    sd = sub.add_parser("seed", help="the first plan's big pieces -> parent items with their tasks; TODO / FIXME comments -> inbox")
    sd.add_argument("--repo", required=True)
    sd.add_argument("--plan", help='JSON: [{"title", "area", "what", "done": [...], "tasks": [...]}] or {"areas": [{"id", "name", "what": [...]}], "pieces": [...]}')
    sd.add_argument("--no-todos", action="store_true")
    ss = sub.add_parser("session-start", help="print what a new Claude session should know (the hook runs this)")
    ss.add_argument("--repo", help="the project (default: $CLAUDE_PROJECT_DIR, then the current folder)")
    ss.add_argument("--plugin", action="store_true", help="BUG-039: run by the plugin's own hook: step aside if the project has its own hooks, and set up the status line")
    hk = sub.add_parser("hook", help="install the session-start hook in <repo>/.claude/settings.local.json")
    hk.add_argument("--repo", required=True)
    fl = sub.add_parser("failure", help="file a failing test run outside the current item as an inbox bug (or note a repeat)")
    fl.add_argument("--repo", required=True)
    fl.add_argument("--command", dest="run_cmd", required=True, help="the command that failed, exactly as run")
    fl.add_argument("--exit", default="1", help="its exit code")
    fl.add_argument("--output", default="-", help="file with the run's output, or - for stdin")
    fl.add_argument("--during", help="the item Claude was working on")
    fl.add_argument("--title", help="default: 'Test failure: <first error line>'")
    fl.add_argument("--note", help="one line on why it's not part of --during")
    fl.add_argument("--area"); fl.add_argument("--links"); fl.add_argument("--priority"); fl.add_argument("--why")
    fl.add_argument("--tail", type=int, default=40, help="lines of output to keep")
    at = sub.add_parser("attention", help="(run by Claude Code hooks) show / clear a permission prompt on the Tracker")
    at.add_argument("--repo", help="the project (default: $CLAUDE_PROJECT_DIR, then the current folder)")
    at.add_argument("--plugin", action="store_true", help="BUG-039: run by the plugin's own hook: steps aside if the project has its own hooks")
    us = sub.add_parser("usage", help="(run as the Claude Code status line) save the usage percentages for the Tracker")
    us.add_argument("--repo", required=True)
    us.add_argument("--then", help="your own status line command, base64: run after saving, its output printed instead")
    wt = sub.add_parser("worktree", help="parallel work: give an item its own git worktree (or --remove it)")
    wt.add_argument("--repo", required=True)
    wt.add_argument("--item", required=True)
    wt.add_argument("--base", help="branch to start from (default main)")
    wt.add_argument("--remove", action="store_true")
    rv = sub.add_parser("review", help="write .orchestrator/review/<ID>.md (the item branch's diff) for the item page")
    rv.add_argument("--repo", required=True)
    rv.add_argument("--item", required=True)
    rv.add_argument("--base", help="branch to compare with (default main)")
    rv.add_argument("--max", type=int, default=400000, help="cut the diff at this many characters")
    dc = sub.add_parser("decide", help="write a decision file (.orchestrator/decisions/D-NNN.md); prints its ID")
    dc.add_argument("--repo", required=True)
    dc.add_argument("--title", required=True, help="one line: what was decided")
    dc.add_argument("--area", default="planning", help="short: protocol, ui, build, planning, tracker, testing …")
    dc.add_argument("--status", default="accepted", choices=["accepted", "proposed", "rejected", "superseded"])
    dc.add_argument("--source", default="you", help="round:<board>#<n> | claude | you")
    dc.add_argument("--why", help="the reason")
    dc.add_argument("--decision", help="what was decided, in a sentence or two (default: the title)")
    dc.add_argument("--alternative", action="append", help="an option not chosen (repeatable)")
    dc.add_argument("--supersedes", help="D-xxx this replaces: it becomes superseded and links here")
    dc.add_argument("--kind", help="lesson, for Claude's lessons (otherwise it's a choice)")
    pcx = sub.add_parser("plan-change", help="retired (D-125): use plan-feature --split")
    pcx.add_argument("--repo", default=".")
    pcx.add_argument("--apply", metavar="PC-NNN")
    pcx.add_argument("--force", action="store_true")
    rt = sub.add_parser("retype", help="an item whose type changed gets the next ID of its new type (moves its files, keeps was:)")
    rt.add_argument("--repo", default=".")
    rt.add_argument("--item", required=True)
    pf = sub.add_parser("plan-feature", help="a feature's plan page was approved: plan it in its area (one piece, or --split: a parent with its tasks)")
    pf.add_argument("--repo", default=".")
    pf.add_argument("--item", required=True)
    pf.add_argument("--area", help="the area it belongs to (areas/<area>.md); default: the one it has, else triage's suggestion")
    pf.add_argument("--build", action="append", help="a build line (repeatable): its checklist, or with --split one task each")
    pf.add_argument("--split", action="store_true", help="a big feature: it becomes a parent, each --build line a child task")
    pf.add_argument("--round", help="the plan page it came from, for the history line")
    sp = sub.add_parser("save-plan", help="FEAT-019: an approved plan page -> plans/<ID>.json (or --project: plans/project.json) for the Plan tab")
    sp.add_argument("--repo", default=".")
    sp.add_argument("--item", help="the item whose plan page was approved")
    sp.add_argument("--project", action="store_true", help="the page is the project's own plan (vision, defaults, risks)")
    sp.add_argument("--page", required=True, help="the approved plan page (its .html file)")
    sp.add_argument("--approved", help="when it was approved (YYYY-MM-DD HH:MM); default now")
    sp.add_argument("--summary", help="FEAT-025: one line on what this revision changed (default: counted from the two versions)")
    rr = sub.add_parser("revise-round", help="FEAT-025: round data for Revise the plan, from plans/project.json")
    rr.add_argument("--repo", default=".")
    rr.add_argument("--id", default="plan-revise", help="the round's id (and page name)")
    rr.add_argument("--suggest", help="JSON {row id: {act: keep|change|drop, to, why}}: Claude's suggested edits")
    rr.add_argument("--out", required=True, help="the round data .js to write (then build_round.py)")
    am = sub.add_parser("areas-migrate", help="old projects only, one-off: T0..T6 -> one closed milestone M1 (files to milestones/archive/), links -> M1, an area on every item")
    am.add_argument("--repo", default=".")
    am.add_argument("--dry-run", action="store_true", help="print what it would do, write nothing")
    am.add_argument("--fold", default=r"^T\d+$", help="regex of the milestone ids to fold (default: T0, T1, …)")
    am.add_argument("--into", default="M1", help="the closed milestone they become (default M1)")
    am.add_argument("--name", default="First build", help="its name (default 'First build')")
    lr = sub.add_parser("log-round", help="a sent round's answers -> accepted decisions (safe to rerun)")
    lr.add_argument("--repo", required=True)
    lr.add_argument("--feedback", required=True, nargs="+", help="the round's feedback .md file(s)")
    lr.add_argument("--pages", help="folder with the round pages, for the other choices on each card "
                                    "(default: project.md's pages:, else .orchestrator/rounds)")
    lr.add_argument("--area", help="use this area for every decision instead of guessing")
    args = ap.parse_args()
    if not os.path.isfile(PAGE):
        sys.exit(f"missing {PAGE}")
    return {"init": init, "seed": seed, "session-start": session_start, "hook": hook, "review": review, "failure": failure, "worktree": worktree,
            "attention": attention, "decide": decide, "log-round": log_round_cmd, "usage": usage, "plan-change": plan_change, "plan-feature": plan_feature, "retype": retype,
            "areas-migrate": areas_migrate, "save-plan": save_plan, "revise-round": revise_round}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
