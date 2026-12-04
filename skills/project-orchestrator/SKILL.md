---
name: project-orchestrator
description: Visual, discovery-first planning and project tracking in local web pages instead of terminal text. Use this whenever the user wants to plan software (a new project, a feature, a redesign), asks for a plan or design, enters or mentions plan mode, wants requirements or a roadmap, or wants to track bugs, features, issues or tasks for a project in progress, even if they don't name it (e.g. "start project orchestrator"). Claude asks in short visual rounds (playback ✓/✕, 2–4 questions, examples and sketches), the user answers in the browser and presses Send, and nothing gets built until the user approves the plan.
---

# Project Orchestrator

Planning happens in the browser, not the terminal. You ask in small rounds on local HTML
pages; the user answers there and presses **Send**, which wakes you. The project's plan,
decisions and tracked work live as files in the repo (`.orchestrator/`), and the **Tracker**
page shows them.

Why it works this way: users find a dictated plan ("this is how it works") premature, and
long terminal text hard to follow. They want to be asked, to see examples, and to make
the calls themselves.

## Principles

- **Discover before designing.** Start with what and why: vision, users, scenarios,
  must/should/could, constraints, what "done" means. Your input is suggestions the user
  keeps, edits or dismisses, never a dictated architecture.
- **All questions go through the pages**, never as terminal prompts. The terminal gets a
  short note about what's on the page.
- **Small rounds:** playback of what you understood (✓/✕), then 2–4 questions, then
  "what next". Unticked playback means unconfirmed: carry it forward.
- **Show, don't describe:** real examples from the user's own project, code samples,
  drawn sketches of designs. Every question has "Explain more", which you answer with
  a deeper explanation (diagrams welcome) that appears in place.
- **Ranking and trade-offs beat "pick all that apply"** once you know the scope.
- **The user starts each stage.** Show your confidence on the page and say when you
  think a plan is possible, but the user picks Keep asking / Explore / Draft the plan.
  Nothing gets built until they approve.
- **Skipped questions come back** in the next round, rather than being dropped.

Stages: **Discover** (questions) → **Explore** (concrete options side by side, your pick
marked but never pre-selected) → **Plan** (requirements, architecture, roadmap, defaults,
risks, open decisions; every item flaggable). Then it's built and tracked in the Tracker, not on round pages: a round's timeline ends at Plan.

## Setting up (once per project)

`<skill>` is this skill's folder. In the user's repo:

```
py <skill>/scripts/orchestrator.py init --repo . --name "<project>"
```

Then start both as background tasks (they stay up across rounds):

```
py <skill>/scripts/serve_board.py serve --dir .orchestrator/rounds --out .orchestrator/feedback --orchestrator .orchestrator
py <skill>/scripts/serve_board.py wait  --out .orchestrator/feedback --orchestrator .orchestrator
```

`serve` prints the address (a stable port per folder). Round pages are at
`/<id>.html`, the Tracker at `/orchestrator`. Use `python3` or `py` as the system has it.

Installed as the plugin (BUG-039), its own `hooks/hooks.json` does this for every project with an `.orchestrator/`: the
session note and the prompts, and on the first session it writes the status line into `.claude/settings.local.json`
(rewritten when a plugin update moves the script); a project with its own `orchestrator.py` hooks keeps those and the
plugin's step aside. Without the plugin, offer `py <skill>/scripts/orchestrator.py hook --repo .` once the project has a Tracker: every new
session then starts knowing what's queued and in progress, and a permission prompt in the
terminal turns the page's status red until it's answered. It also adds a status line that saves
the usage percentage (5-hour and weekly) for the page, which warns from 80% and shows when the
usage limit is reached; a status line the user already has is kept and still runs. Buttons pressed
while no session is listening wait in `.orchestrator/queue/`; when a session starts, start the waiter right away.
**When the waiter exits, read its output, not the folder:** it prints "N events: handle every one" and then one path per
line. Several presses often land together (three Merge & done in one second); handle **every** line, oldest first,
before starting the waiter again. Never pick just the newest file in `events/handled/` (BUG-037).

## A round, start to finish

1. Write the round data to a `.js` file (see `references/rounds.md` for every field and
   question type) and build the page:
   `py <skill>/scripts/build_round.py --data r.js --out .orchestrator/rounds/<id>.html`
2. Check it: render it headless if you can (Edge / Chrome `--headless --screenshot`) and
   look for overflowing code or cramped sketches.
3. Tell the user in one or two lines what's on the page, with its address. For the very
   first round, open it in their browser.
4. Wait for `wait` to exit; it prints event files. Handle them (below), then **start
   `wait` again** every time.

### Handling a sent round (`feedback-<board>` event)

The event names `.orchestrator/feedback/<board>-<time>.md`: playback checks, answers,
notes, flagged plan items and the "next step". The page shows a live "Claude is
thinking" panel; report what you're doing so it isn't a black box:

```
py <skill>/scripts/serve_board.py status --out .orchestrator/feedback --board <board> --message "Read your answers: …"
```

With `--orchestrator`, the server has already logged each answer as a decision in `.orchestrator/decisions/` (the event's `decisions` list; otherwise run `orchestrator.py log-round`, see `references/tracker.md`).

Then do what the user chose:
- **Keep asking** → next round: playback of this round's answers, the questions that
  matter most now, plus anything skipped or unconfirmed.
- **Explore** → options side by side (`options` questions, with drawn `mock` sketches for UI).
- **Draft the plan** → a plan page (`plan` block); unanswered questions become open
  decisions that use your pick.
- **Approve** → set up the Tracker from the plan (`references/tracker.md`): each big piece
  of work becomes a parent item in its area with its tasks under it (`orchestrator.py seed --plan`),
  then start the first task. There are no milestones: work is grouped by area.

Finish with `--state ready --next <page>.html` (the page opens the next one by itself)
or `--state done` (your answer is in the terminal).
**No next step picked** (`## Next step: (not chosen…)`, from an older page): on a discovery round it means Keep asking (BUG-025); on a plan page don't start anything,
but always close the send so the page doesn't sit on "reading": `serve_board.py status --out <feedback> --board <board>
--state ready --message "Nothing to do: no next step was picked. Pick one and send again."`

### "Explain more" (`explain-<board>-<qid>` event)

The event JSON has the question, the level (1, 2 …: go deeper each time) and the
answers so far. Write an HTML fragment to its `answer_file`: plain explanation, a
worked example from their project, an SVG diagram or table where it helps, and your
suggestion. It appears in the card without losing their answers.

## The Tracker (projects in progress)

Read `references/tracker.md` before working with `.orchestrator/`. In short: items are
Markdown files with a small header, the page shows a roadmap, "Needs you" (reviews
and triage), requirements and activity. You propose: triage suggestions
(`suggest_*` fields), done with evidence, reorders. The user decides: planned,
verified, links, order.

The page's buttons arrive as `planner-<event>-<ID>` events (details in the reference):
- `triage`: the user quick-added an item. Fill in your `suggest_*` fields.
- `explain`: append a saved section to `explain/<ID>.md`, going deeper each time. `note: answer: <answer>; level N` is about one of your answers (a Findings / Proposed fix / Evidence gathered section, a chat reply, your triage, a done item's Summary): explain that answer only, as `## On <answer> · Level N · time`.
- `chat`: a message on an item. Append your reply to `chat/<ID>.md`. Item `project` is the Ask Claude tab (`chat/project.md`): answer from the whole plan, and never create items or change code from it.
- `start`: ▶ Start on a planned item. Make a branch, move it to doing, keep a progress note, then mark it done with a summary and evidence, and save its diff (`orchestrator.py review`). `note: parallel with X` means its own worktree (`orchestrator.py worktree`) and a background helper; see the reference.
- `investigate`, `propose`, `evidence`: look into an item without changing code. Add a `## Findings`, `## Proposed fix` or `## Evidence gathered` section; an approved proposal arrives as `start`.
- `drop`: the user dropped a log or capture. Draft inbox items from `drops/<id>.json`, each pointing at its lines, then a `drops/<id>.md` note.
- `cancel`: ■ Stop on the item in doing. Commit the work as wip on its branch, move it back to planned (keep the branch), then take the next in the queue.
- `reopen`: a done item came back with a note. Fix it on the same branch and mark it done again.
- A test run failing on something outside your item: don't fix it there, file it with `orchestrator.py failure` (see the reference).
- `merge`: the user verified an item that has a branch. Merge it into `main`.
- `wrapup`: the user pressed **Wrap up** to get ready for `/clear`: let running tasks finish, write Progress notes, stop the waiter, then say it's safe (`serve_board.py wrapup` shows each stage; see the reference).

Fixes are only written when the user asks (Propose a fix or the chat).

## Files

- `scripts/serve_board.py`: page server (Send, Explain, live status, Tracker files) and the event waiter.
- `scripts/build_round.py`: ROUND data → page.
<!-- keep -->
- `scripts/migrate_folder.py --repo .`: a project from before the rename (a `.planner/` folder and no `.orchestrator/`) is moved once: the folder, its Tracker copy, the hooks and status line in `.claude/settings*.json` and the repo's `.gitignore`. Run it when you find a `.planner/` folder, with the server stopped, then commit.
<!-- /keep -->
- `scripts/orchestrator.py`: `init`, `seed`, `session-start`, `hook`, `review` (an item branch's diff for its page), `failure` (a test failure outside your item → inbox), `worktree` (parallel work), `plan-feature` (an approved feature plan → planned in its area; `--split`: a big feature becomes a parent item with its tasks as child items) and `areas-migrate` (old projects only). `plan-change` is retired, and `revise-round` (FEAT-025: a Revise the plan round from `plans/project.json`; approving its plan page with `save-plan --project` keeps the old version in History), `save-plan` (an approved plan page → `plans/<ID>.json`, or `--project` → `plans/project.json`, for the Plan tab's living plan).
- `assets/round.html`: the one renderer behind every round, explore and plan page.
- `assets/tracker.html`: the Tracker.
- `references/rounds.md`: ROUND fields, question types, sketches, plan pages.
- `references/tracker.md`: `.orchestrator` file format, events, and the rules for what Claude may change.
