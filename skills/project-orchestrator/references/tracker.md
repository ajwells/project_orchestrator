# The Tracker: .orchestrator files and Claude's part

Contents
1. Layout
2. File format
3. Setting up a project
4. Running it
5. Events and what Claude does with them
6. Rules

## 1. Layout

```
<repo>/.orchestrator/
  project.md        name, plan (address of the plan page)
  orchestrator.html      copy of the Tracker; works from disk in Chrome / Edge (pick the folder)
  areas/            bugs.md …  id (a short word), name, order; "## What's in it". Areas never close: every item has one
  items/            BUG-014.md FEAT-018.md TASK-004.md; a big feature is a parent item (status: split) and its
                    tasks are child items (part_of: FEAT-018)
  decisions/        D-007.md  (T4)
  chat/             BUG-001.md: a conversation about an item ("## you · time" / "## Claude · time" sections)
  explain/          TASK-011.md: Claude's saved explanations of an item, one section per Explain press: "## On <answer> · Level N · time" for one answer, "## Level N · time" for the whole item
  drops/            <DROP>.json: a log or capture the user dropped on the page; <DROP>.md: what Claude drafted from it
  review/           TASK-011.md: the item branch's changes against main (written by `orchestrator.py review`)
  queue/            requests made while no Claude session was listening; the next `wait` runs them first
  status/           claude.json: Claude's heartbeat and current step   (git-ignored)
  events/           requests from a folder-mode page                    (git-ignored)
```

An older project may also have `milestones/` (M1.md …) and `plan-changes/` (PC-001.md …, CHANGELOG.md). They are
history (D-125): the Tracker shows them read-only under **History** at the bottom of the roadmap, and nothing plans
into them or writes them any more.

## 2. File format

Markdown with a small header. One `key: value` per line; lists are comma-separated.

```
---
id: BUG-014
type: bug                      # bug · feature · task
title: CRC mismatch after 0x7D 0x5E
status: inbox                  # inbox → planned → doing → done → verified (or later, dismissed, merged; split: see below)
area: bugs                     # the area it belongs to (areas/bugs.md): a short word
links: R2.2                     # requirements (optional) and related items
part_of: FEAT-020              # a task of a parent item (a big feature); the parent has status: split, tasks: …
priority: high                 # high · medium · low
effort: S                      # S · M · L (Claude guesses, the user adjusts)
rank: 3                        # order in the planned column; the user sets it by dragging
branch: item/BUG-014-crc-escape  # set by Claude when it starts the item
source: CI                     # you · Claude · CI · code · plan
created: 2026-11-29
suggest_area: bugs             # Claude's triage suggestion, shown on the inbox card
suggest_links: R2.2
suggest_priority: high
suggest_type: bug
suggest_dup: BUG-009           # possible duplicate
suggest_why: One or two sentences: why these links and this priority.
---

## Repro
- replay capture-0412.bin, frame 37 fails CRC

## Summary
- what changed and why, in plain words: the first thing the user reads when reviewing

## Evidence
- what shows it works (Claude proposes; the user accepts by setting verified)

## History
- 2026-11-29 20:10 created by CI
- 2026-11-29 20:31 you accepted Claude's triage: area → bugs, priority → high
```

Always append to `## History` when you change an item: `- YYYY-MM-DD HH:MM <who> <what>`.

Every item has an `area:` (areas never close): work is grouped by area only. There are no milestones (D-125).
A **big feature** is a **parent item** (D-127): `status: split`, its tasks named in `tasks:`, holding the feature's
`## Done when`. Each task is a child item in the same area with `part_of: <the parent>`. The parent is never started
itself: its tasks are the work, and the page sets it to `verified` when the user verifies its last task. The
roadmap lists every area with its open work; a parent shows once in its area with its progress and its tasks folded
under it (D-131).

```
---
id: FEAT-020
type: feature
title: Export to CSV
status: split
area: ui
tasks: TASK-040, TASK-041
---
## Done when
- a CSV opens in Excel

## Tasks
- TASK-040: Writer: rows to CSV
- TASK-041: Button: export from the viewer
```

## 3. Setting up a project

```
py <skill>/scripts/orchestrator.py init --repo . --name "Project"
py <skill>/scripts/orchestrator.py seed --repo . --plan plan.json   # the first plan's big pieces -> parent items with their tasks, TODO/FIXME -> inbox
py <skill>/scripts/orchestrator.py hook --repo .      # hooks in .claude/settings.local.json: session start, plus each open permission prompt shown on the page (PermissionRequest adds it by its tool call, only that call's PostToolUse / PermissionDenied removes it, a new session clears them; Notification is the fallback for older Claude Code), plus the usage status line
```

`plan.json` holds the approved first plan's big pieces of work (the plan page's `pieces`):

```json
{"areas": [{"id": "engine", "name": "Engine", "what": ["the parser and the core"]}, {"id": "other", "name": "Everything else"}],
 "pieces": [{"title": "Message parser", "area": "engine", "what": "One or two sentences.", "done": ["parses every sample"],
             "tasks": ["Lexer: tokens from text", "Parser: a tree from the tokens"]}]}
```

(a bare list of pieces works too). Seed writes the areas it names (`areas/<id>.md`, kept if they exist), then each
piece as a **parent item** (`status: split`, `tasks:`, its `## Done when`) in its area, and each task line as a
planned **child task** (`part_of:` the parent, the same area, a rank). A piece with no tasks is one piece of work: a
planned feature. An area seed doesn't know becomes `other` (when `areas/other.md` exists). No milestone is written.
Add `plan: /<plan page>.html` to `project.md` (and `pages:` / `feedback:` if the round pages don't live in
`.orchestrator/rounds` and `.orchestrator/feedback`).

**An older project** made before areas (with milestones `T0`, `T1`, …) can run
`py <skill>/scripts/orchestrator.py areas-migrate --repo . [--dry-run]` once: it gives every item an area and folds the
T milestones into one closed `M1` kept as history (files in `milestones/archive/`). New projects never need it.

The hook also sets the project's `statusLine` to `orchestrator.py usage` (with the plugin, its SessionStart hook does it on the first session: BUG-039). Claude Code hands a status line
the usage after each reply (`rate_limits`: the 5-hour and weekly `used_percentage` and `resets_at`,
only when it knows them); `usage` saves them to `.orchestrator/status/usage.json` and prints
`5h 62% · week 31%`. A status line the user already had is kept: it runs after the saving step on
the same input, and its output is what the terminal shows. The page shows the higher percentage at
the right of the status strip (amber with the reset time from 80%). It treats the limit as reached
at 100%, or at 95% when requests have waited in the queue for 3 minutes with no step reported; the
strip then says when Claude is back, Up next marks queued tasks "waits for the limit" and the tab
title gets a ⏸. It clears after the reset time or with the next step. Requests waiting over 3
minutes with no step and no limit show "Claude hasn't picked up your requests since …".

The status line also hands over how full the session's context is (`context_window`:
`used_percentage`, or 100 minus `remaining_percentage`; both can be missing early in a session).
`usage` saves it as `context` in the same `usage.json` and adds `context 78%` to its line. While a
session is connected, the strip shows it after the usage %: grey, amber "wrap up soon" from 75%, red
"wrap up now" from 85%. From 75% a small **Wrap up** button (`data-wrapup`) sits next to it; its tip
says it's a good moment when nothing is running, and otherwise that running tasks finish first.

The hook runs `orchestrator.py session-start` when a Claude session starts in the repo, so a new
session picks up where the last one stopped. It prints the commands to start the server and
waiter, and any requests queued while no session was connected (when it shows those, start the
waiter right away: it hands them over first, oldest first). Then come five sections, in the
order `read_order:` in `project.md` gives (a comma list of the keys; default
`read_order: progress, waiting, queue, decisions, plan`; keys it leaves out follow in that order):
- `progress`: tasks in doing with their `## Progress` note (Now / Next / Blocked on), tasks
  stopped part-way, and done tasks not merged yet with their branch;
- `waiting`: what waits on the user: to review, the inbox count, proposed decisions waiting for an OK;
- `queue`: Up next, in order (the `queued: after …` chains);
- `decisions`: the 10 newest accepted decisions from `decisions/*.md`, as `D-xxx title (area, date)`,
  leaving out superseded ones;
- `plan`: each area with its open items (inbox, planned, doing, in review), each open parent item under its area
  with its tasks' progress (`2/5 tasks verified`), the next planned task, and one line naming old milestones and plan
  changes as history (never plan into them).

The user sets the order on the Plan tab ("What a new Claude session reads first": drag the
sections; Reset goes back to the default). Read the sections before answering "where are we":
the decisions say why things are the way they are.
Seeding is safe to rerun. After seeding, triage the inbox items (section 5).

## 4. Running it

Both run as background tasks and stay up:

```
py <skill>/scripts/serve_board.py serve --dir <pages> --out <feedback> --orchestrator <repo>/.orchestrator
py <skill>/scripts/serve_board.py wait  --out <feedback> --orchestrator <repo>/.orchestrator
```

The Tracker is at `http://127.0.0.1:<port>/orchestrator`. `wait` writes Claude's heartbeat every
5 s (the strip shows "connected"); it exits on each event, which wakes you. **Restart `wait`
after handling every event**, or the page shows Claude as not connected.

## 5. Events and what Claude does with them

`wait` prints the event file path(s). Read each one:

| event | what to do |
|---|---|
| `feedback-<board>` | a round was sent: see SKILL.md, "Handling a sent round" |
| `explain-<board>-<qid>` | write the explanation HTML to `answer_file` (visuals welcome) |
| `planner-triage-<ID>` | read `items/<ID>.md`; write `suggest_area` (one of `areas/*.md`, by its id), `suggest_links`, `suggest_priority`, optionally `suggest_type`, `suggest_dup`, `suggest_why`. Look at the areas, open parent items (a task may belong under one: say so in `suggest_why`), other items (duplicates), and the code. `suggest_why` says why this area, these links and this priority (what it affects, how often, where it fits the plan), not what to build or how to fix it. Keep `status: inbox`: the user decides. |
| `planner-retype-<ID>` | the user changed an item's type (an edit, or ✓ Accept with a suggested type), and the item carries `renaming: <prefix>`. Run `py <skill>/scripts/orchestrator.py retype --repo . --item <ID>`: it gives the item the next ID of its new type (BUG-023 → FEAT-015), moves its files (`items/`, `chat/`, `explain/`, `review/`, `status/steps/`, `shots/`), sets `was: <old ID>` and a history line, drops `renaming:`, and points other items' fields and text (and any old open plan change) and `queue/` at the new ID (History lines stay as written). It keeps the ID of an item with a branch or work under way. Commit. If the item is still in the inbox, triage it again under its new ID. A sent round named after the old ID (`<old>-discover`) belongs to the item whose `was:` has that ID. |
| `planner-explain-<ID>` | the user pressed an Explain button. Append a section to `explain/<ID>.md` (create it with a `---` header holding `id: <ID>` and `updated:`; bump `updated:`). Never rewrite earlier sections: they are kept and shown every time. Diagrams go in a fenced `html` block holding an `<svg viewBox=…>` (one `marker-end` path per arrow, text `fill="currentColor"`). Two kinds:<br>**One answer** (FEAT-014), `note` is `answer: <answer>; level N`. `<answer>` names which of your answers it is about: the heading of a `## Findings · <time>`, `## Proposed fix · <time>` or `## Evidence gathered · <time>` section of the item (e.g. `Proposed fix · 2026-12-01 20:28`), `Claude · <time>` for one of your replies in `chat/<ID>.md`, `suggest` for your triage (the `suggest_*` fields: Claude suggests), or `Summary` for a done item's `## Summary` + `## Evidence`. Write `## On <answer> · Level N · YYYY-MM-DD HH:MM` with `<answer>` copied exactly from the note, then Markdown that explains *that answer*, not the whole item: level 1 says in plain words what it means, why you said it and what it rests on (files, runs, decisions); each higher level goes one step deeper on the same answer (the details, the files and code paths, edge cases, what you're unsure of), never repeating earlier levels of that answer (read them first). The page shows it inside that answer's box (or under that chat reply), under the answer.<br>**The whole item**, `note` is `level N` (Explain more, on planned and later items only, until they start. Not on inbox items: there, Claude suggests has its own Explain, BUG-030). Write `## Level N · YYYY-MM-DD HH:MM`, then Markdown. Level 1: what it is, why it matters (cite their rounds and decisions), how it'll work, what's still open. No fix or code sketch there: that belongs to Propose a fix. (An inbox item is explained through its Claude suggests box instead: `answer: suggest`, which covers what it would take, where it fits the plan, and whether you'd plan, merge or dismiss it.) Each higher level goes deeper (design details, files, edge cases), never repeating earlier levels. Once the item starts, these whole-item sections show folded under "Earlier explanation". |
| `planner-chat-<ID>` | the user wrote on an item's chat; `note` is their message, already saved in `chat/<ID>.md`. Read the item, its explanation and the whole thread, then **append** `## Claude · YYYY-MM-DD HH:MM` and your reply in Markdown (short, conversational, diagrams in a fenced `html` block if they help). Never rewrite earlier messages. If the talk changes your triage view, update the `suggest_*` fields too and say so in the reply. Decisions stay the user's: don't change status or links from a chat. |
| `planner-chat-project` | the user wrote in the **Ask Claude** tab: one running conversation about the project as a whole, saved in `chat/project.md` (same format as an item chat; `project` is never an item ID). Answer from the whole plan: `project.md` and the plan page, the areas and parent items (roadmap), what's in progress (`doing`, `status/`) and queued (`planned` by rank, `queue/`), the decisions and recent activity (the items' History). Then **append** `## Claude · YYYY-MM-DD HH:MM` and a short Markdown reply. Write item and decision IDs plainly (`TASK-016`, `D-007`): the page turns them into links. Never create or change items or decisions, and never touch code from this chat. If the user asks for a change, answer and suggest making it an item: each of their messages has a **Make it an item** button that puts the text in the quick-add box, so it goes through triage. |
| `planner-wrapup-project` | the user pressed **Wrap up** (from the strip, or the context meter's suggestion) to get ready for `/clear`. `note: cancel` means carry on instead: `serve_board.py wrapup --state off`, and start anything that was queued `after wrap-up`. Otherwise follow "Wrapping up" below. |
| `planner-start-<ID>` | the user pressed ▶ Start. See "Starting an item" below. |
| `planner-investigate-<ID>` | the user wants the cause found before any fix. Read the code, logs and history, reproduce it if you can, and change no code. Add `## Findings · YYYY-MM-DD HH:MM` to the item (above `## History`): what happens, the likely cause with file:line references, how sure you are, and which button would fit next (Propose a fix, Gather evidence, or plan it), without describing a fix. No fix, no code sketch and no "the fix is…" line: that belongs to Propose a fix. Keep earlier Findings sections. |
| `planner-propose-<ID>` | (bugs and tasks; on a feature, treat it as `planner-plan-<ID>`) the user wants a fix proposed, not made. Change no code. Add `## Proposed fix · YYYY-MM-DD HH:MM` to the item: the change in a few bullets (files, approach), why this one, the risks and how you'd test it, and a short diff sketch if it helps. The page shows **Approve & start** and **Not this…** under it. Approval sets `approved: Proposed fix · <time>` and sends `planner-start-<ID>` with `note: approved fix: …`: build that proposal, not a different one. **Not this…** arrives as a chat message: answer it, and write a new `## Proposed fix` section if asked. |
| `planner-plan-<ID>` | (features, BUG-032) the user pressed **Propose a plan**: skip the questions and build the plan page `<ID>-plan.html` straight away, as at the end of "A feature's discovery round" (decisions from what the item and its chats say, the result, the ticket); anything unsure is an open decision with your pick, in `gaps`. Set `round:` on the item and a history line. Keep it short. |
| `planner-evidence-<ID>` | the user wants proof that something works or doesn't. Run the tests, scripts or replays that bear on it and change no code. Add `## Evidence gathered · YYYY-MM-DD HH:MM`: what you ran (exact commands), what came out, and what it shows. On a done item, this is extra proof for the review. |
| `planner-revise-project` | (FEAT-025) the user pressed **Revise the plan** on the Plan tab. Build a revision round from today's plan: write a suggestions file `{row id: {act: change\|drop, to, why}}` from what's been built, dropped or learned since the plan was approved (only lines with a real reason; none is fine), then `py <skill>/scripts/orchestrator.py revise-round --repo . --suggest <file> --id plan-revise-N --out <data>.js` and `build_round.py`. Every line is a keep / change / drop row with an add box per section. When it comes back with **Show me the revised plan**, build the project's plan page (as the first one: `plan.vision`, `defaults`, `risks`, `tree`) with the edits applied and what changed marked. If a dropped requirement still has open items (`links:` to it), add a question listing them, keep or dismiss each. On approval: `save-plan --project --page <it> [--summary "<one line>"]`. That keeps the old version in History, logs each change as a decision, puts each new requirement in the inbox, and notes every open item linked to a changed or dropped line. Then do what the user picked for each listed open item. |
| `planner-discover-<ID>` | the user pressed **Run a discovery round** on a feature item. Build a short round about it; see "A feature's discovery round" below. On a `later` feature the page has already moved it to the inbox (with a history line), so handle it like any inbox feature. |
| `planner-planchange-<PC>` | (retired, D-125) an old plan change was answered on a page from before. Change nothing in `milestones/`; if the note asks for work, plan it as a feature (`plan-feature`, below) and say so in the item's chat. |
| `planner-drop-<DROP>` | the user dropped a log or capture on Needs you; `note` is the file name. Read `drops/<DROP>.json`: `name`, `size`, `kind` (`text` with `parts: [{from, text}]`, where `from` is the first line number of each part, and `cut` when the middle of a big file was left out; or `binary` with `base64`). Draft one **inbox** item per distinct problem (group repeats of the same error into one, skip noise), each with `source: drop`, `drop: <DROP>`, `lines: 120-134, 300` (the real line numbers it points at), `suggest_*` triage, and a `## From the log` section: what happens, how often, and why you think it's a problem. For binary captures, point at offsets or frames in the text instead of `lines:`. Check existing items first and use `suggest_dup` rather than drafting a duplicate. Then write `drops/<DROP>.md` (`id: <DROP>`, `name:`, `items: BUG-004, BUG-005`) with a few lines on what you found and what you skipped: the page shows it next to the file. |
| `planner-cancel-<ID>` | the user pressed **■ Stop** on the item in doing. Stop at a safe point: commit whatever is on the branch as `wip: <ID> stopped (<what was in progress>)` (even if tests fail), switch back to `main` (for a worktree item, leave the worktree), set `status: planned`, keep `branch:` (and `base:`/`worktree:`), update `## Progress` so a later start can resume, add a history line, and `progress --item <ID> --done`. Never merge, reset or delete anything. Then start the next queued item as usual. A later `start` on it: switch to its existing branch and carry on from the Progress note. |
| `planner-decision-<ID>` | the user turned down a proposed decision (`decisions/<ID>.md` is now `status: rejected`); `note` says why. Read the decision and the note. Answer in the decision's `## History`, or write a new proposed decision that `supersedes: <ID>`, and adapt your work to it (undo or change what the call led to). If the note is empty, ask on a round page what's wrong. |
| `planner-merge-<ID>` | the user pressed **Merge & done** on an item with a `branch:`; the page has set it to `status: merging` (BUG-037). Merge it **now**, before anything else: `git switch main`, `git merge --no-ff <branch>`, delete the branch (after `orchestrator.py worktree --remove` if the item has a `worktree:`), then set `status: verified` and add the history line. Only that makes it verified and moves it to Done. **If the repo publishes the skill elsewhere** (this one does: `tools/build_package.py`, TASK-034) and the merge changed `skill/`, `package/` or the plugin files, refresh that copy right after: `py tools/build_package.py --out <its folder> --commit "<the merge's message>"` (it commits only if something changed, and then bumps the plugin version's last number so `/plugin` offers the update; a merge that only touched `.orchestrator/` needs nothing). Never push it: the user pushes to GitHub, so say the new version in your reply. If it truly can't merge yet (a conflict, or it must wait for another branch), leave it `merging`, say why in the item's chat and tell the user at once; never let it sit silently. |
| `planner-reopen-<ID>` | the user sent a done item back (status is now `doing`); `note` says what isn't right. Read the item, fix it, and mark it done again with new `## Evidence`. If the note is empty, ask on a round page what's wrong. |

### A feature's discovery round

A new feature gets its own short round of questions before it's planned (BUG-023):

- **Discovery rounds only ask.** Their choices are **Keep asking** (the default) and **Propose the plan**.
- **Propose the plan** gets a short **plan page**: the plan made from all the answers, showing exactly what will be
  written. Its choices are **Approve the plan** (applied at once) and **Change something** (a note, then a revised
  plan page).
- **A small feature** (one piece of work): approving its plan plans the feature in its **area**, with its build lines
  as its own checklist.
- **A big feature** (it splits into tasks, D-127): approving its plan makes it a **parent item** in its area, with
  each build line a **child task** under it. There are no milestones and no plan changes (D-125).

1. **On `planner-discover-<ID>`:** build a short round about that feature, as in SKILL.md ("A round,
   start to finish"): playback first (what you take the feature to be, from the item, its chat and
   explanation), then 2–4 questions about what it should do, which area it belongs to, and what
   "done" means for it. **Decide whether it's one piece of work or several** and say so in the playback:
   most features are one piece ("one change to the strip"), and then the feature itself is what gets built.
   Only when it really splits (parts that could ship and be reviewed on their own), name the parts in a
   playback line ("this splits into 3: …") so the user confirms or changes the split. Use the board name `<ID>-discover` (the round's `id`, so the page is
   `<ID>-discover.html`), and link it from the item: `round: <ID>-discover.html` in the header, plus a
   history line. Tell the user in a line or two where the round is.
   A discovery round's choices are `nextOptions: [["ask", "Keep asking", "…"], ["plan", "Propose the plan", "…"]]`, and
   it shows no plan. Name the round's stages `Discover` → `Plan` (note: "you approve it"). No Build stage: building is tracked in the Tracker (FEAT-018).
   Always set `round:` on the item as soon as a round is ready, including a follow-up round (`<ID>-discover-2.html`, …): the newest round wins, and the page's "Open the discovery round" link and waiting line go by it.
2. **When a discovery round is sent** (`feedback-<ID>-discover…`): handle it as any sent round (status messages
   while you work). Then go by its `## Next step` line: only `PROPOSE THE PLAN` leads on; anything else means
   another short round built on the answers.
   A discovery round starts on Keep asking, so one sent without a pick says `KEEP ASKING … (the default: nothing else
   was picked)`, and an old discovery page's "(not chosen; …)" means Keep asking too (BUG-025). Never take a plan
   path unless the user picked it.
   A plan page has no default: Send waits for Approve or Change (BUG-036). If one still arrives "(not chosen; …)"
   (an older page), do nothing, but always close it: `serve_board.py status … --state ready --message "Nothing to do:
   no next step was picked. Pick one and send again."`, so the page doesn't sit on "reading".
   **Propose the plan → the plan page.** Build a short round `<ID>-plan` (page `<ID>-plan.html`; a revision is
   `<ID>-plan-2.html`, …) in the `Plan` stage, and set `round:` on the item to it (the item's link then reads
   "Open the plan"). Its playback is what you heard across the rounds (2–4 lines), it usually has no questions
   (`questions: []`), and it carries `thePlan`. The user approves from this page alone, without reopening earlier
   rounds, so it has the whole plan, top to bottom (FEAT-017):
   - **`decisions`**: the design decisions, as **one list, not round by round**. Each line says what was decided, and
     its `ref` says where: a decision ID (`"D-107"`, `"D-108, D-111"`), or the note or chat it came from (`"note,
     round 2"`, `"chat 08:24"`). List what *decided* something: round answers, plus notes and chat messages that
     changed the plan. Leave out chat that only asked a question settled later. Cover every decision the rounds
     made. A one-round plan simply has a short list: don't pad it. On a page served by the Tracker, each D-NNN opens
     that decision under its line.
   - **`example`**: one final example of the result. A drawn sketch for screen work (the `.mk-*` sketch classes, as on
     round pages), and an `<svg>` flow diagram for the rest (a command, a rule, a flow). Not a screenshot, and only one.
   - **`tickets`**: how the work splits and where it lands. The page draws them twice: a **tree** (the feature, with
     its tasks under it, each tagged with its area when it differs, and checklists under each) and a **board**
     ("Where they land": each area, with a parent's tasks under it). One piece of work is one ticket. A big feature
     is the parent: `head: true` (the page tags it "parent · N tasks"), and its tasks have `under: <its id>`.
   - **`lines`**: what Approve writes, in a line or two ("FEAT-015 becomes a parent in the features area, with 3 tasks").
   ```js
   thePlan: {
     decisions: [{ text: "It goes in the features area", ref: "D-110" },
                 { text: "Show both the tree and the board, for now", ref: "D-108, D-111" }],
     example: { title: "The result: the plan page", html: `<div class="mk-card">…</div>` },   // or html: `<svg …>…</svg>`
     lines: ["FEAT-015 becomes planned in the features area, as one piece"],
     tickets: [{ id: "FEAT-015", title: "…", area: "features", checklist: ["…", "…"] }] }
   // a big feature: a parent with its tasks
   thePlan: { decisions: […], example: {…}, lines: ["FEAT-015 becomes a parent in the features area, with 2 tasks"],
     tickets: [{ id: "FEAT-015", title: "…", head: true, area: "features" },
               { id: "TASK-040", title: "…", under: "FEAT-015", new: true, checklist: ["…"] }, …] }
   nextOptions: [["approve", "Approve the plan", "Applied at once."], ["change", "Change something", "Say what in the note; I make a revised plan page."]],
   missed: "What would you change?"
   ```
   Neither choice starts selected on a plan page: approving is always a pick. The task IDs shown are a guess: the
   command gives the next free numbers, so say "new" rather than promising an ID.
3. **When the plan page is sent** (`feedback-<ID>-plan…`): only `APPROVE THE PLAN` applies it, as it was shown
   (the sent text repeats it under `## The plan (as shown on the page)`, with its decisions and tickets).
   `CHANGE SOMETHING`, or nothing picked, means a revised plan page from the note (or ask in the item's chat if
   there's no note). On approve, run `plan-feature` with the lines the page showed, word for word:
   - **Always (FEAT-019), whatever the shape:** save what the approved page showed for the Plan tab:
     `py <skill>/scripts/orchestrator.py save-plan --repo . --item <ID> --page <pages>/<plan page>.html`. It writes
     `plans/<ID>.json` (decisions, the result, the lines, the tickets); the Plan tab shows it under the item's area,
     newest open, and keeps it after the item is built. A revised and approved page saves again over it.
     The project's own plan page, once approved, is saved the same way with `--project` instead of `--item`
     (vision, defaults, risks, requirements → `plans/project.json`, the top of the Plan tab).
   - **One piece:**
     `py <skill>/scripts/orchestrator.py plan-feature --repo . --item <ID> --area <area> --build "…" [--build "…"] --round <plan page id>`.
     It plans the feature (status `planned`, a rank, `area:`, the build lines as its `## What gets built` checklist,
     the triage suggestions cleared).
   - **A big feature (a parent with its tasks):** the same command with **`--split`**, one `--build` line per task
     (the task's title is the part before `": "`). The feature becomes the parent: `status: split`, `tasks:`, a
     `## Tasks` list; each line becomes a planned child task (`part_of:` the feature, the same area, a rank, a
     `## What it is` from the line). Then improve each task's `## What it is` from the rounds' answers if the line
     alone is thin. Never start or finish a parent yourself: work on its tasks. The Tracker shows the parent once in
     its area with its progress and its tasks folded under it, with no ▶ Start; when the user verifies the last
     task, the page sets the parent to `verified` itself ("all its tasks verified"). (An older feature with `tasks:`
     but another status is shown the same way.)
   Both are safe to rerun: nothing is made twice. `--area` is an `areas/*.md` id; without it the item keeps its
   area, or takes triage's `suggest_area`. Ideas for later become `later` features (`related: <ID>`).
   Finish the round's status with `--state done` and say in the terminal what was planned.

### Wrapping up (`planner-wrapup-project`)

The user wants a clean context: you get the session to a point where nothing is lost, then they type `/clear`.
A web page can't type `/clear` and a session can't clear itself, so the page shows each stage and the user does
the last step. Report the stages with `py <skill>/scripts/serve_board.py wrapup --orchestrator .orchestrator --state <stage> --message "…"`:

1. **`finishing`**: no new task starts from now on. A `start` that arrives now gets `queued: after wrap-up` on the
   item (a history line says it waits for the next session); leave the existing queue as it is. Let the tasks in
   `doing` (yours and any helpers') reach a safe point: finish them if they're close, otherwise stop them as **■ Stop**
   does (wip commit, back to planned, Progress note). Put what you're waiting for in `--message`
   ("finishing TASK-028 first").
2. **`notes`**: write a `## Progress` note (Now / Next / Blocked on) on every item still in flight. That means
   anything in doing, and anything stopped or queued with work already on a branch. Also note the state of any
   open round or unanswered chat in its item's history. Commit the `.orchestrator` changes.
3. **`ready`**: stop the waiter (so new presses wait in `.orchestrator/queue/` for the next session), set
   `--state ready`, and tell the user in one line that it's safe to type `/clear`. The page then says
   "Ready for /clear".
4. **The next session** starts with the SessionStart hook: `session-start` clears the wrap-up, says the last
   session wrapped up, and lists what's queued. Start the server and the waiter, then pick up the queue in order,
   starting with the items queued `after wrap-up`.

### Starting an item (`planner-start-<ID>`)

1. If `note` says `queue after X` (the page has set `queued: after X` on the item), Claude is still busy with X. Leave it planned, and start it **as soon as X is done** (waiting for review), without waiting for the user's verify. If X is merged by then, branch from `main`; if not, stack it on X (below). When you start it, delete the `queued:` field.
2. Run `git status`. With uncommitted changes, don't branch or stash: ask in the item's chat (`chat/<ID>.md`) what to do with them, and stop.
3. `git switch -c item/<ID>-<short-slug>` from `main`, or from X's branch when stacking. Set `status: doing` and `branch:` in the header (plus `base: <X's branch>` when stacking), and add a history line.
4. Keep a `## Progress` section on the item as you go: `- **Now:** …`, `- **Next:** …` and `- **Blocked on:** …` (write "nothing" when it isn't blocked), a line each. A new session reads it to pick up where you stopped, and the task's live panel shows Next and Blocked on from it.
5. Report each step with `serve_board.py progress --item <ID> --step "…"` (below), so the strip shows `Claude · <ID> · <step>`. Every step is also kept in `status/steps/<ID>.json`: the task page's live panel shows them as a timeline with times, the roadmap shows the current one under the task, and a finished task keeps them as "How it went". So report each real step (a few words, the way you'd tell the user), and end with `--done`. After 15 minutes without a step the panel turns grey ("no update").
   **Screenshots you check** (headless renders of a page, a plot, a UI): save each one into the task with
   `serve_board.py shot --orchestrator .orchestrator --item <ID> --file x.png --caption "what this shows"`. It's copied to
   `.orchestrator/shots/<ID>/` (git-ignored) and appears in the live panel under the step you were on, so the user sees
   the check as it happens. In `## Evidence`, put the picture right in the point it proves, on its own indented
   line: `  ![caption](shots/<ID>/<file>.png)` (the path `shot` printed). The review then shows it inline.
   **Pictures from the user** are part of the report. The user can paste or drop a PNG or JPEG (up to 5 MB) into
   quick add or a chat; the page saves it as `.orchestrator/shots/<ID>/you-<time>.png` (through `POST /__fs/upload` in
   server mode) and links it as `![your screenshot](shots/<ID>/…)` under the item's `## From you` section or in the
   chat message. Open and look at every one of these pictures (read the file) when you triage, investigate or
   answer: it often shows the bug better than the words do.
6. When it's finished: commit on the branch, set `status: done`, replace `## Progress` with:
   - `## Summary`: 2–4 bullets in plain words: what changed for the user and why. The item page shows it first.
   - `## Evidence`: one `- ` bullet per claim the user can check on its own (a test run and its result, a
     screenshot or replay you looked at, steps to reproduce). The review shows each bullet with **✓** and
     **Not convinced**. Accepted bullets are stored as short hashes in `accepted:` (the user's field: never set it).
     Editing a bullet's text clears its tick, so after a reopen rewrite only the points that changed.
     Lines that aren't bullets (such as **To check:**) show under the list.

   Then save the diff for the page: `py <skill>/scripts/orchestrator.py review --repo . --item <ID>` (writes
   `review/<ID>.md`; run it again after any later commit on the branch). It waits in To review, where
   the button reads **Merge & done**. That sends `planner-merge-<ID>`, and Reopen sends
   `planner-reopen-<ID>`: continue on the same branch.

One item at a time: never start a second item while one is in doing, unless the user asked for parallel work.

### The queue (`queued:`)

The page keeps the queue as a chain: each waiting item says `queued: after <ID>`. You (on the page)
can **unqueue** a task (✕: its `queued:` is cleared and the task behind it takes over its place in the
chain), **start a queued task now, in parallel** (⇉: `queued:` cleared, `start` with
`note: parallel with …`), and **reorder** the list by dragging in **Up next** (the chain is rewritten).
None of that needs Claude: when an item finishes, reread the items and start the one whose `queued:`
names it (or names an item that's no longer doing). Don't rely on the order of earlier `start` events.

### Stacked branches (the queue doesn't wait for reviews)

When X is done but not merged and the next queued item starts, it builds on X's unmerged code:

- Branch from X's branch and write `base: item/X-…` on the new item. Its page says "Builds on X, not
  merged yet", and `orchestrator.py review` compares it with X's branch, so the review shows only its own
  changes.
- **Merging goes oldest first.** Merge & done on a stacked item verifies the items it builds on too,
  and sends their `planner-merge-<ID>` events first (`note: before <ID>`), then its own
  (`note: after X`). Merge them in that order. After X is merged, the later item's diff against
  `main` is just its own.
- **Reopen of an earlier item:** fix it on its own branch, commit, then `git merge` that branch into
  each item stacked on it (oldest first), so they build on the fixed code, and rerun `orchestrator.py review`
  for each. Finish the item you're on first unless the user stops it. On a conflict, stop and explain
  it in the later item's chat.
- **At most 3 unmerged done items** in a stack (`max_unmerged: 3` in `project.md` changes it). At the
  limit, wait for a review before starting the next, and say so in the strip with `progress`.

### Parallel starts (`note: parallel with X`)

When the user presses Start while you're busy, the page asks: **Queue after it** (the default:
`note: queue after X`, handled above) or **⇉ Start now, in parallel** (`note: parallel with X`).
For a parallel start:

1. `py <skill>/scripts/orchestrator.py worktree --repo . --item <ID>` makes a git worktree at
   `<repo>-worktrees/<ID>` on a new `item/<ID>-<slug>` branch from main, and writes `branch:` and
   `worktree:` on the item. Set `status: doing` and add a history line, as for any start.
2. Hand the work to a background helper (the Agent tool) and keep the waiter running yourself. Tell
   the helper: work and commit only inside the worktree path; report steps with
   `serve_board.py progress --orchestrator <repo>/.orchestrator --item <ID> --step …`; when finished, write
   `## Summary` and `## Evidence` on the item, run `orchestrator.py review`, set `status: done`, and
   `progress --item <ID> --done`. If there's no helper to hand it to, alternate between the two
   items, reporting progress for each.
3. **The `.orchestrator` that counts is the main repo's.** The worktree has its own checked-out copy;
   never edit or commit `.orchestrator` files there, or the merge will conflict with the page's writes.
4. On `planner-merge-<ID>`: merge from the main repo as usual, then
   `orchestrator.py worktree --repo . --item <ID> --remove` and delete the branch.

`progress` keeps one step per item, so the strip shows "Claude on 2 tasks · TASK-022: … · BUG-002: …".
`progress --item <ID> --done` ends just that item; without `--item` it clears everything.

### Test failures outside the item

When a test run you make while working on an item fails on something that item didn't cause
(it fails on `main` too, or in code the item doesn't touch), don't fix it on the item's branch and
don't drop it. File it:

```
py <skill>/scripts/orchestrator.py failure --repo . --during <ID> --command "<command as run>" --exit <code> --output run.log \
   --note "fails on main too" --area <area> --priority <p> --why "<one sentence>"
```

That drafts an inbox bug (`source: claude-test`, `found_during: <ID>`) holding the command, the
first error line and the last 40 lines of output. The same failure again (same command and first
error, ignoring numbers, addresses and quoted values) only adds a "seen again" line to the open
item. Mention it in the item's progress note, then carry on. If the failure blocks the item, say
so under **Blocked on** instead.

To show progress while working on an item, report each step (the strip shows
`Claude · BUG-014 · running tests (3/5)`), and say when you're finished:

```
py <skill>/scripts/serve_board.py progress --orchestrator .orchestrator --item BUG-014 --step "running tests (3/5)"
py <skill>/scripts/serve_board.py progress --orchestrator .orchestrator --done
```

`wait` keeps a reported step for 15 minutes instead of resetting it to "listening", so
report again at least that often during long work.

Each item should also have a short `## What it is` section (two or three sentences in the user's terms); add one when you create or seed an item. The roadmap's ▸ More shows it.

### Decisions

One file per decision in `decisions/D-NNN.md` (three-digit IDs, next free number): a header with
`id`, `title` (one line: what was decided), `area` (short: protocol, ui, build, planning, tracker,
testing …), `status` (`accepted` | `proposed` | `rejected` | `superseded`), `source`
(`round:<board>#<n>` | `claude` | `you`), `made`, and optionally `supersedes`, `superseded_by` and
`kind: lesson`; then `## Decision`, `## Why`, `## Alternatives` and `## History`. The user's
decisions are `accepted` right away; your own calls and lessons start as `proposed`, `source: claude`.

Write one with:

```
py <skill>/scripts/orchestrator.py decide --repo . --title "<one line>" --area <area> --why "<reason>" \
   --decision "<a sentence or two>" --alternative "<not chosen>" --alternative "<…>" \
   [--status proposed --source claude] [--kind lesson] [--supersedes D-004]
```

It prints the new ID. With `--supersedes D-004`, the old file gets `superseded_by`,
`status: superseded` and a History line. Never edit an old decision's text to change it: supersede it.

**Round answers are logged for you.** When a round is sent to a server started with `--orchestrator`, each
answered question becomes an accepted decision (`source: round:<board>#<n>`; the card's other
choices are its alternatives, the answer and note are quoted under Why), and the event lists the new
IDs under `decisions`. Skipped questions and playback checks aren't logged, except a playback item
marked WRONG with an "actually:" correction. Without the server (or for older rounds), run it yourself:

```
py <skill>/scripts/orchestrator.py log-round --repo . --feedback .orchestrator/feedback/<board>-<time>.md [...]
```

It's safe to rerun: a round file already logged, or the same answer sent again, adds nothing. A
changed answer to the same question supersedes the earlier decision.

## 6. Rules

- The user makes every call. Claude proposes (triage, done, evidence, reorders); the user accepts.
- Claude may move an item from planned to doing when the user presses Start (or asks for it), and to done with
  `## Evidence` when finished. Never to verified, never dismissed, never reordered.
- Only the user changes what an item links to and its area; suggestions go in `suggest_*`.
- `later` means a possible future task the user kept but didn't plan: never start one, and don't count it in its area's open work. If an inbox item looks like one, say so in `suggest_why`; the user presses Later.
- Item files are the source of truth; the page re-reads them every 2 s.

When you make a call on your own or learn a lesson, write a proposed decision. Whenever you choose something the user didn't (a library, a default, a file layout, a trade-off), write a decision file with `status: proposed` and `source: claude`, leaving `kind:` out. When you learn a lesson worth keeping (a gotcha, a rule that would have saved time), write one with `kind: lesson`. Use `orchestrator.py decide ... --status proposed` (see Decisions above), or write the file in the decision format by hand. Then carry on with your work: don't wait. The decision waits in the page's Needs you under **Decisions to OK**, and only counts once the user OKs it (`status: accepted`). If they turn it down, you get `planner-decision-<ID>`.
