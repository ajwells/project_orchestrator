#!/usr/bin/env python3
"""Project Orchestrator board server + event waiter (standard library only, Python 3.8+).

Two commands, both run by Claude as background tasks:

  serve  Serves every board page in --dir and stays running across rounds, so the
         browser origin (and each board's saved answers) never changes. Pages talk
         to it with:
           GET  /__ping                    -> {"ok": true, "live": true}
           POST /__feedback  {board, text, state}
                writes <out>/<board>-<ts>.md + .json and an event file; with --orchestrator it also
                logs the answers as decisions in <orchestrator>/decisions (orchestrator.py log-round)
           POST /__explain   {board, qid, question, level, state}
                writes an event file and returns {"ok": true, "id": ...};
                Claude answers by writing <out>/explain/<id>.html
           GET  /__explain?id=<id>         -> {"ready": bool, "html": "..."}
           GET  /__status?board=<board>    -> what Claude is doing with a sent round:
                {"state": "sent"|"thinking"|"ready"|"done", "log": [{t, m}], "next": page}
           GET  /__rounds?item=<ID>        -> BUG-031: the item's round pages in --dir (<ID>-discover[-N].html,
                <ID>-plan[-N].html), in round order, so an older round can link to newer ones:
                {"rounds": [{page, id, stage: "Discover"|"Plan", label}]}  (read-only)
         With --orchestrator <repo>/.orchestrator it also serves the Tracker:
           GET  /orchestrator                   -> the Tracker page (assets/tracker.html)
           GET  /__fs/list?dir=items       -> {"files": [{name, mtime}]}  (.md / .json only)
           GET  /__fs/read?path=items/X.md -> {"ok": true, "text": "..."}
           POST /__fs/upload?path=shots/<ID>/<name>.png  (body: the image bytes) -> FEAT-008: a picture the
                user pasted or dropped; PNG or JPEG only, into .orchestrator/shots/<ID>/ only, up to 5 MB
           POST /__fs/write {path, text}   -> writes inside .orchestrator only
           POST /__planner_event {event, item, note} -> an event that wakes Claude, or, when no session
                is listening, a request in <orchestrator>/queue that the next session's `wait` runs first
                (folder-mode pages write <orchestrator>/events/*.json instead; wait --orchestrator picks those up)

  wait   Blocks until new event files appear in <out>/events, moves them to
         <out>/events/handled/, prints their paths, and exits 0. Exiting is what
         wakes Claude up. Exit 2 on timeout. Marks sent rounds as "thinking".

  progress  Claude says what it's working on (`--item BUG-014 --step "running tests"`, or `--done`).
         The Tracker's strip shows it; `wait` keeps it while it is fresh (15 min) instead of
         resetting it to "listening".

  wrapup  The Wrap up stages for the Tracker's strip (`--state finishing|notes|ready|off`, `--message`):
         running tasks finish, notes are written, then it says it's safe to type /clear. The next
         session's session-start clears it.

  status Claude reports progress on a sent round; the page shows it live and,
         with --next, opens the next round automatically.

Usage:
  py serve_board.py serve --dir mockups --out feedback [--open board.html] [--port N] [--timeout S]
  py serve_board.py wait  --out feedback [--timeout S]
  py serve_board.py status --out feedback --board ID --message "..." [--state thinking|ready|done] [--next page.html]

Binds to 127.0.0.1 only.
"""
import argparse
import functools
import html
import json
import os
import re
import sys
import time
import webbrowser
import zlib
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

MAX_BODY = 5 * 1024 * 1024
SAFE = re.compile(r"[^A-Za-z0-9_.-]")
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "tracker.html")
FS_EXT = (".md", ".json")  # the only files the page may list, read or write inside .orchestrator
IMG_EXT = (".png", ".jpg", ".jpeg")  # FEAT-006: screenshots in .orchestrator/shots/ (listed and read, never written by the page)
ITEM_ID = re.compile(r"^[A-Z]+-\d+$")  # BUG-031: an item ID, e.g. FEAT-018
ROUND_LABEL = re.compile(r'["\']?label["\']?\s*:\s*"((?:[^"\\]|\\.)*)"')  # the label in the page's ROUND data



FS_SYNC_SKIP = ("shots", "events", "worktrees")


def fs_changes(planner, since):
    """BUG-034: what the Tracker needs each poll, in one reply. `files` is every .md / .json file in the
    .orchestrator folder (path and time, so deleted ones drop out), `texts` the contents of those changed after
    `since` (ms; 0 = everything). `now` is the server's clock: the page sends it back next time."""
    now = int(time.time() * 1000)
    files, texts = [], {}
    if not planner or not os.path.isdir(planner):
        return {"now": now, "files": files, "texts": texts}
    for dp, dns, fns in os.walk(planner):
        rel = os.path.relpath(dp, planner).replace("\\", "/")
        if rel == ".":
            rel = ""
            dns[:] = [d for d in dns if d not in FS_SYNC_SKIP and not d.startswith(".")]
        for n in fns:
            if not n.endswith(FS_EXT):
                continue
            p, path = os.path.join(dp, n), (rel + "/" + n if rel else n)
            try:
                mt = int(os.path.getmtime(p) * 1000)
                if mt > since:
                    with open(p, encoding="utf-8") as f:
                        texts[path] = f.read()
            except (OSError, UnicodeDecodeError):
                continue   # moved away or being replaced: the next poll picks it up
            files.append([path, mt])
    return {"now": now, "files": files, "texts": texts}

def item_rounds(root, item):
    """BUG-031: an item's discover/plan round pages in the pages folder, in round order
    (Discover before Plan, then by round number; the file time only breaks ties, since a
    git checkout resets it). Strict names only: <ID>-discover.html, <ID>-discover-2.html,
    <ID>-plan.html, <ID>-plan-2.html; not <ID>-plan-demo.html or other pages."""
    if not ITEM_ID.match(item or ""):
        return []
    name_re = re.compile("^" + re.escape(item) + r"-(discover|plan)(?:-(\d+))?\.html$")
    out = []
    for n in os.listdir(root):
        m = name_re.match(n)
        p = os.path.join(root, n)
        if not m or not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        data = text.split("ROUND DATA", 1)[-1].split("generic round renderer", 1)[0]
        lm = ROUND_LABEL.search(data)
        label = ""
        if lm:
            try:
                label = json.loads('"' + lm.group(1) + '"')
            except ValueError:
                label = lm.group(1)
        if not label:
            tm = re.search(r"<title>(.*?)</title>", text, re.S)
            label = html.unescape(tm.group(1).strip()) if tm else ""
        out.append(((m.group(1) == "plan", int(m.group(2) or 1), os.path.getmtime(p), n),
                    {"page": n, "id": n[:-5], "stage": "Plan" if m.group(1) == "plan" else "Discover", "label": label}))
    return [r for _, r in sorted(out, key=lambda x: x[0])]


def stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]


def replace_retry(tmp, path, wait=2.0):
    """os.replace, retried for up to `wait` s while Windows refuses it because another process has
    `path` open (the page server reading it, a hook) (BUG-016). Removes `tmp` if it finally fails."""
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
    """BUG-016: the one way every writer updates <orchestrator>/status/claude.json. Under a short lock
    (status/claude.lock): read the file, `change(st)` it in place (return False to leave it as it
    was), write it to a unique temp file and replace, retrying while Windows says it's in use.
    Returns the new status. Raises only if the replace still fails after the retries."""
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


def set_status(out, board, message, state, nxt=None, reset=False):
    d = os.path.join(out, "status")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, SAFE.sub("_", board) + ".json")
    st = {"state": state, "log": [], "next": None}
    if not reset and os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                st = json.load(f)
        except Exception:
            pass
    st["state"] = state
    st["log"].append({"t": time.time(), "m": message})
    if nxt is not None:
        st["next"] = nxt
    write_atomic(p, json.dumps(st, indent=2, ensure_ascii=False))


def log_answers(planner, feedback_md, pages):
    """T4: log a sent round's answers as decisions in <orchestrator>/decisions (orchestrator.py log_round).
    Never lets a problem here break the send: returns the new IDs, or [] on any error."""
    if not planner:
        return []
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import orchestrator as planner_py
        return planner_py.log_round(planner, feedback_md, pages=pages, quiet=True)
    except Exception as e:  # noqa: BLE001
        try:
            print(f"note: couldn't log {os.path.basename(feedback_md)} as decisions: {e!r}", file=sys.stderr, flush=True)
        except Exception:
            pass
        return []


def serve(args):
    root = os.path.abspath(args.dir)
    out = os.path.abspath(args.out)
    events = os.path.join(out, "events")
    explain_dir = os.path.join(out, "explain")
    for d in (out, events, explain_dir):
        os.makedirs(d, exist_ok=True)
    planner = os.path.realpath(args.planner) if args.planner else None
    if planner and not os.path.isdir(planner):
        sys.exit(f"--orchestrator {planner} is not a folder (run orchestrator.py init first)")

    def event(kind, name, payload):
        write_atomic(os.path.join(events, f"{stamp()}-{kind}-{SAFE.sub('_', name)}.json"),
                     json.dumps(payload, indent=2, ensure_ascii=False))

    class Handler(SimpleHTTPRequestHandler):
        # BUG-034: HTTP/1.1 keeps a connection open for the next request (every reply has a Content-Length);
        # an idle one is closed after 30 s. Before, each request was a new connection, and a busy page ran
        # Windows out of ports ("server offline").
        protocol_version = "HTTP/1.1"
        timeout = 30

        def log_message(self, *a):
            pass

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def _json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_BODY:
                raise ValueError("bad size")
            return json.loads(self.rfile.read(n).decode("utf-8"))

        def _fs_path(self, rel):
            """Resolve a path inside the .orchestrator folder, or None if it escapes it."""
            if not planner or not rel or rel.startswith(("/", "\\")) or ".." in rel.replace("\\", "/").split("/"):
                return None
            p = os.path.realpath(os.path.join(planner, rel))
            return p if p == planner or p.startswith(planner + os.sep) else None

        def _upload(self):
            """FEAT-008: a picture from the page, written to .orchestrator/shots/<ID>/ and nowhere else."""
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                if n <= 4 * MAX_BODY:   # read it, so the page gets the answer instead of a reset
                    while n > 0:
                        n -= len(self.rfile.read(min(n, 65536)) or b"x" * n)
                else:
                    self.close_connection = True
                return self._json(413, {"ok": False, "error": "pictures up to 5 MB"})
            body = self.rfile.read(n) if n > 0 else b""
            rel = ((parse_qs(urlparse(self.path).query).get("path") or [""])[0]).replace("\\", "/")
            parts = rel.split("/")
            p = self._fs_path(rel)
            if not p or len(parts) != 3 or parts[0] != "shots" or parts[1].startswith(".") or SAFE.search(parts[1]) or SAFE.search(parts[2]) or not parts[2].lower().endswith(IMG_EXT):
                return self._json(400, {"ok": False, "error": "only into shots/<ID>/"})
            if not (body.startswith(b"\x89PNG\r\n\x1a\n") or body.startswith(b"\xff\xd8\xff")):
                return self._json(400, {"ok": False, "error": "PNG or JPEG images only"})
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = unique_tmp(p)
            with open(tmp, "wb") as f:
                f.write(body)
            replace_retry(tmp, p)
            return self._json(200, {"ok": True, "path": rel})

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/__ping":
                return self._json(200, {"ok": True, "live": True, "waiting": True, "planner": bool(planner)})
            if u.path in ("/orchestrator", "/orchestrator/", "/planner", "/planner/"):
                with open(PAGE, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            if u.path == "/__rounds":   # BUG-031: an item's round pages, so older rounds can link to newer ones
                return self._json(200, {"rounds": item_rounds(root, (q.get("item") or [""])[0])})
            if u.path == "/__fs/list":
                d = self._fs_path((q.get("dir") or [""])[0])
                if not d or not os.path.isdir(d):
                    return self._json(200, {"files": []})
                files = []
                for n in sorted(os.listdir(d)):
                    if not (n.endswith(FS_EXT) or (n.lower().endswith(IMG_EXT) and os.path.relpath(d, planner).replace("\\", "/").startswith("shots"))):
                        continue
                    try:   # BUG-034: a file moved away mid-listing (the waiter's queue) is skipped, not a crash
                        if os.path.isfile(os.path.join(d, n)):
                            files.append({"name": n, "mtime": int(os.path.getmtime(os.path.join(d, n)) * 1000)})
                    except OSError:
                        pass
                return self._json(200, {"files": files})
            if u.path == "/__fs/changes":   # BUG-034: one request per poll: every file's time, and the text of what changed
                try:
                    since = int((q.get("since") or ["0"])[0])
                except ValueError:
                    since = 0
                return self._json(200, fs_changes(planner, since))
            if u.path == "/__fs/raw":   # FEAT-006: screenshots, read-only, only from .orchestrator/shots/
                rel = (q.get("path") or [""])[0]
                p = self._fs_path(rel)
                if not p or not rel.replace("\\", "/").startswith("shots/") or not rel.lower().endswith(IMG_EXT) or not os.path.isfile(p):
                    return self._json(404, {"ok": False})
                with open(p, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png" if rel.lower().endswith(".png") else "image/jpeg")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "max-age=3600")
                self.end_headers()
                return self.wfile.write(body)
            if u.path == "/__fs/read":
                p = self._fs_path((q.get("path") or [""])[0])
                if not p or not os.path.isfile(p):
                    return self._json(404, {"ok": False})
                try:   # BUG-034: gone or being replaced between the check and the read: "not found", not a crash
                    with open(p, encoding="utf-8") as f:
                        text = f.read()
                except OSError:
                    return self._json(404, {"ok": False})
                return self._json(200, {"ok": True, "text": text})
            if u.path == "/__explain":
                xid = SAFE.sub("_", (parse_qs(u.query).get("id") or [""])[0])
                p = os.path.join(explain_dir, xid + ".html")
                if xid and os.path.isfile(p):
                    with open(p, encoding="utf-8") as f:
                        return self._json(200, {"ready": True, "html": f.read()})
                return self._json(200, {"ready": False})
            if u.path == "/__status":
                b = SAFE.sub("_", (parse_qs(u.query).get("board") or [""])[0])
                p = os.path.join(out, "status", b + ".json")
                if b and os.path.isfile(p):
                    with open(p, encoding="utf-8") as f:
                        return self._json(200, json.load(f))
                return self._json(200, {"state": "none"})
            if u.path in ("/", ""):
                self.path = "/" + (args.open or "")
            return super().do_GET()

        def do_POST(self):
            if urlparse(self.path).path == "/__fs/upload":
                return self._upload()
            try:
                data = self._body()
            except Exception:
                self.close_connection = True   # BUG-034: the body may be unread; don't reuse this connection
                return self._json(400, {"ok": False, "error": "bad request"})
            if self.path == "/__fs/write":
                rel = str(data.get("path", ""))
                p = self._fs_path(rel)
                if not p or not rel.endswith(FS_EXT) or not isinstance(data.get("text"), str):
                    return self._json(400, {"ok": False, "error": "bad path"})
                os.makedirs(os.path.dirname(p), exist_ok=True)
                write_atomic(p, data["text"])
                return self._json(200, {"ok": True})
            if self.path == "/__planner_event":
                # the Tracker asks Claude for something (triage a new item, …); wakes the waiter
                kind = SAFE.sub("_", str(data.get("event", "event")))[:40]
                item = SAFE.sub("_", str(data.get("item", "")))[:40]
                payload = {"kind": "planner", "event": kind, "item": item, "planner": planner,
                           "note": str(data.get("note", ""))[:2000], "at": datetime.now().strftime("%Y-%m-%d %H:%M")}
                if planner and not claude_connected(planner):
                    # nobody is listening: keep it in the repo's queue; the next session's waiter runs it
                    q = os.path.join(planner, "queue")
                    os.makedirs(q, exist_ok=True)
                    write_atomic(os.path.join(q, f"{stamp()}-planner-{kind}-{item}.json"), json.dumps(payload, indent=2, ensure_ascii=False))
                    return self._json(200, {"ok": True, "queued": True})
                event("planner", f"{kind}-{item}", payload)
                return self._json(200, {"ok": True})
            board = SAFE.sub("_", str(data.get("board", "board")))
            if self.path == "/__feedback":
                base = os.path.join(out, f"{board}-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
                write_atomic(base + ".md", data.get("text", ""))
                write_atomic(base + ".json", json.dumps(data.get("state", {}), indent=2, ensure_ascii=False))
                set_status(out, board, "Sent your answers", "sent", reset=True)
                logged = log_answers(planner, base + ".md", root)
                event("feedback", board, {"kind": "feedback", "board": board, "text": base + ".md", "state": base + ".json",
                                          "decisions": logged})
                return self._json(200, {"ok": True})
            if self.path == "/__explain":
                qid = SAFE.sub("_", str(data.get("qid", "q")))
                xid = f"{board}-{qid}-{stamp()}"
                event("explain", f"{board}-{qid}", {
                    "kind": "explain", "id": xid, "board": board, "qid": qid,
                    "question": data.get("question", ""), "level": data.get("level", 1),
                    "answer_file": os.path.join(explain_dir, xid + ".html"),
                    "state": data.get("state", {})})
                return self._json(200, {"ok": True, "id": xid})
            return self._json(404, {"ok": False})

    port = args.port
    if port is None:  # stable per folder, so the origin (and saved answers) survive restarts
        port = 40000 + zlib.crc32(root.lower().encode()) % 20000
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=root))
    except OSError:
        print(f"note: port {port} busy; using a random port (saved answers won't carry over)", flush=True)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=root))
    base_url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"Serving {root} at {base_url}", flush=True)
    if args.open:
        print(f"Board: {base_url}{args.open}", flush=True)
        webbrowser.open(base_url + args.open)
    httpd.timeout = 1
    end = time.time() + args.timeout
    while time.time() < end:
        httpd.handle_request()
    print(f"Server stopped after {args.timeout}s.", flush=True)
    return 2


def claude_status(planner, **fields):
    """Write <orchestrator>/status/claude.json so the Tracker can show whether Claude is listening."""
    if not planner:
        return
    update_status(planner, lambda st: st.update(fields, heartbeat=int(time.time() * 1000)))


def waiter_status(planner, **fields):
    """BUG-016: the waiter never dies over the status file: a failed update is one line on stderr
    (stdout is for the event paths) and it carries on waiting; the next heartbeat tries again."""
    try:
        claude_status(planner, **fields)
    except Exception as e:
        print(f"status update failed, still waiting: {e}", file=sys.stderr, flush=True)


def claude_connected(planner):
    """A session is listening (fresh heartbeat) or working on something (fresh step)."""
    try:
        with open(os.path.join(planner, "status", "claude.json"), encoding="utf-8") as f:
            st = json.load(f)
        age = time.time() * 1000 - int(st.get("heartbeat", 0))
        return (st.get("state") == "listening" and age < 30e3) or (st.get("state") == "working" and age < 15 * 60e3)
    except Exception:
        return False


def working(planner):
    """True while Claude has said (with `progress`) that it is working on an item."""
    try:
        with open(os.path.join(planner, "status", "claude.json"), encoding="utf-8") as f:
            st = json.load(f)
        return st.get("state") == "working" and st.get("item") and time.time() * 1000 - int(st.get("set_at", 0)) < 15 * 60e3
    except Exception:
        return False


def wait(args):
    events = os.path.join(os.path.abspath(args.out), "events")
    handled = os.path.join(events, "handled")
    os.makedirs(handled, exist_ok=True)
    planner = os.path.abspath(args.planner) if args.planner else None
    end = time.time() + args.timeout
    beat = 0
    while time.time() < end:
        if planner and time.time() - beat > 5:  # heartbeat: Claude is listening for buttons
            if working(planner):
                waiter_status(planner)  # keep Claude's own "working on X" step; just say it's alive
            else:
                waiter_status(planner, state="listening", step="", item="")
            beat = time.time()
        # folder-mode pages (no server) drop their events into <orchestrator>/events; requests made while
        # no session was listening wait in <orchestrator>/queue. Both are handed to Claude here, oldest first.
        for sub in ("queue", "events"):
            src = os.path.join(planner, sub) if planner else None
            if src and os.path.isdir(src):
                for f in sorted(os.listdir(src)):
                    if f.endswith(".json"):
                        os.replace(os.path.join(src, f), os.path.join(events, f))
        files = sorted(f for f in os.listdir(events) if f.endswith(".json"))
        if files:
            if not working(planner):
                waiter_status(planner, state="working", step="reading your request")
            time.sleep(0.5)  # gather events that arrive together
            files = sorted(f for f in os.listdir(events) if f.endswith(".json"))
            # BUG-037: several presses can land together; say how many, so none is skipped
            print(f"{len(files)} event{'s' if len(files) != 1 else ''}: handle every one, oldest first", flush=True)
            for f in files:
                dst = os.path.join(handled, f)
                os.replace(os.path.join(events, f), dst)
                if "-feedback-" in f:
                    try:
                        with open(dst, encoding="utf-8") as fh:
                            set_status(os.path.abspath(args.out), json.load(fh)["board"], "Claude picked them up and is reading", "thinking")
                    except Exception:
                        pass
                print(dst, flush=True)
            return 0
        time.sleep(1)
    print(f"No events within {args.timeout}s.", flush=True)
    return 2


def progress_change(st, args, now):
    """`progress`: change claude.json (`st`, in place) to say what Claude is working on."""
    # BUG-012: a step no longer clears `waiting`: with tasks in parallel it may come from another
    # task; the prompt's own tool call clears it (orchestrator.py attention)
    # FEAT-028: an item with an open question (`ask`) stays listed until it is answered (BUG-042: one was missed for hours)
    its = {k: v for k, v in (st.get("items") or {}).items()
           if now - int(v.get("at", 0)) < 15 * 60e3 or v.get("ask")}
    if args.done:
        its.pop(args.item or st.get("item") or "", None)
        if args.item is None:
            its = {}
        if its:  # another item is still being worked on (parallel): show that one
            k = max(its, key=lambda k: its[k].get("at", 0))
            st.update(state="working", item=k, step=its[k].get("step", ""), set_at=its[k].get("at", now), items=its)
        else:
            st.update(state="listening", step="", item="", set_at=0, items={})
    else:
        if args.item:
            old = its.get(args.item) or {}
            e = {"step": args.step or (old.get("step", "") if getattr(args, "waiting", None) else ""), "at": now}
            lane = getattr(args, "lane", None) or old.get("lane")   # FEAT-028: answer, build or parallel; kept until changed
            if lane:
                e["lane"] = lane
            if getattr(args, "waiting", None):   # FEAT-028: a helper asked you something; any later step clears it
                e["ask"] = {"q": args.waiting, "at": now}
            its[args.item] = e
        step = args.step or ("waiting on you: " + args.waiting if getattr(args, "waiting", None) else "")
        st.update(state="working", item=args.item or "", step=step, set_at=now, items=its)
    st["heartbeat"] = int(time.time() * 1000)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--dir", required=True, help="folder with the board pages")
    s.add_argument("--out", required=True, help="folder for feedback, events and explanations")
    s.add_argument("--open", help="board page to open in the browser")
    s.add_argument("--port", type=int, default=None)
    s.add_argument("--timeout", type=int, default=12 * 3600)
    s.add_argument("--orchestrator", "--planner", dest="planner", help="a repo's .orchestrator folder: serves the Tracker at /orchestrator and its files at /__fs/*")
    w = sub.add_parser("wait")
    w.add_argument("--out", required=True)
    w.add_argument("--timeout", type=int, default=12 * 3600)
    w.add_argument("--orchestrator", "--planner", dest="planner", help="a repo's .orchestrator folder: write Claude's heartbeat to status/claude.json")
    t = sub.add_parser("status")
    t.add_argument("--out", required=True)
    t.add_argument("--board", required=True)
    t.add_argument("--message", required=True)
    t.add_argument("--state", default="thinking", choices=["sent", "thinking", "ready", "done"])
    t.add_argument("--next", default=None, help="page to open when ready, e.g. track-d3.html")
    sh = sub.add_parser("shot", help="save a screenshot Claude checked into the task (shown live in its panel)")
    sh.add_argument("--orchestrator", "--planner", dest="planner", required=True)
    sh.add_argument("--item", required=True)
    sh.add_argument("--file", required=True, help="the .png / .jpg to save")
    sh.add_argument("--caption", default="", help="what this screenshot shows")
    g = sub.add_parser("progress", help="tell the Tracker what Claude is working on (shown in the strip)")
    g.add_argument("--orchestrator", "--planner", dest="planner", required=True)
    g.add_argument("--item", help="the item being worked on, e.g. BUG-014")
    g.add_argument("--step", help='e.g. "running tests (3/5)"')
    g.add_argument("--done", action="store_true", help="finished with --item (or with everything): back to listening")
    g.add_argument("--lane", choices=["answer", "build", "parallel"], help="FEAT-028: which lane is doing it (kept until changed)")
    g.add_argument("--waiting", help='FEAT-028: the question this item waits on you for, e.g. "which port?"; the next step clears it')
    wu = sub.add_parser("wrapup", help="TASK-027: show the Wrap up stages on the Tracker (finishing, notes, ready for /clear, off)")
    wu.add_argument("--orchestrator", "--planner", dest="planner", required=True)
    wu.add_argument("--state", required=True, choices=["finishing", "notes", "ready", "off"])
    wu.add_argument("--message", default="", help='e.g. "finishing TASK-028 first"')
    args = ap.parse_args()
    if args.cmd == "wrapup":
        pl = os.path.abspath(args.planner)
        if args.state == "off":
            update_status(pl, lambda st: st.pop("wrapup", None) is not None)
        else:
            claude_status(pl, wrapup={"state": args.state, "message": args.message, "at": int(time.time() * 1000)})
        return 0
    if args.cmd == "shot":
        import shutil
        pl = os.path.abspath(args.planner)
        src = os.path.abspath(args.file)
        if not os.path.isfile(src) or not src.lower().endswith(IMG_EXT):
            sys.exit(f"not an image: {src}")
        iid = re.sub(r"[^A-Za-z0-9_-]", "_", args.item)
        now = int(time.time() * 1000)
        name = f"{datetime.now():%H%M%S}-" + re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(src))
        rel = f"shots/{iid}/{name}"
        os.makedirs(os.path.join(pl, "shots", iid), exist_ok=True)
        shutil.copyfile(src, os.path.join(pl, "shots", iid, name))
        sp = os.path.join(pl, "status", "steps", iid + ".json")
        os.makedirs(os.path.dirname(sp), exist_ok=True)
        try:
            with open(sp, encoding="utf-8") as fh:
                log = json.load(fh)
        except Exception:
            log = {"id": args.item, "steps": []}
        log["steps"].append({"shot": rel, "caption": args.caption, "at": now})
        write_atomic(sp, json.dumps(log, indent=1, ensure_ascii=False))
        print(rel)
        return 0
    if args.cmd == "progress":
        pl = os.path.abspath(args.planner)
        now = int(time.time() * 1000)
        if args.item:  # FEAT-004: keep the steps with the task, for its live panel and afterwards
            sp = os.path.join(pl, "status", "steps", re.sub(r"[^A-Za-z0-9_-]", "_", args.item) + ".json")
            os.makedirs(os.path.dirname(sp), exist_ok=True)
            try:
                with open(sp, encoding="utf-8") as fh:
                    log = json.load(fh)
            except Exception:
                log = {"id": args.item, "steps": []}
            if args.done:
                log["steps"].append({"done": True, "at": now})
            elif args.waiting:
                log["steps"].append({"step": "waiting on you: " + args.waiting, "at": now})
            elif args.step and not (log["steps"] and log["steps"][-1].get("step") == args.step and not log["steps"][-1].get("done")):
                log["steps"].append({"step": args.step, "at": now})
            write_atomic(sp, json.dumps(log, indent=1, ensure_ascii=False))

        # BUG-016: read and written under the status lock, so no other writer's change is lost
        update_status(pl, lambda st: progress_change(st, args, now))
        return 0
    if args.cmd == "status":
        set_status(os.path.abspath(args.out), args.board, args.message, args.state, args.next)
        return 0
    return serve(args) if args.cmd == "serve" else wait(args)


if __name__ == "__main__":
    sys.exit(main())
