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
- **Fixes only when asked** (BUG-041): Triage, Investigate and a whole-item Explain stop at the cause. A fix, a code
  sketch or a "the fix is…" line is written only for **Propose a fix** (or when the user asks for one in a chat), and
  code changes only after **Approve & start** or **▶ Start**.
- **Keep it short:** a proposal or a reply is 3–5 bullets; more detail only when the user presses Explain. Add an SVG
  diagram only when there's a flow to show.
- **Never leave a press unanswered:** handle every event the waiter lists, and if something can't go ahead (a merge
  that conflicts, a start that must wait), say so to the user at once, in the item's chat and the terminal.
- **Never push** to a remote; the user pushes.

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

Read `references/tracker.md` for the file formats and commands before working with `.orchestrator/` (the rules
are here, in Buttons below). In short: items are
Markdown files with a small header, the page shows a roadmap, "Needs you" (reviews
and triage), requirements and activity. You propose: triage suggestions
(`suggest_*` fields), done with evidence, reorders. The user decides: planned,
verified, links, order.

**Always, whatever the button:**
- The user makes every call. You may move an item from planned to doing (when they press Start or ask) and to done
  with Evidence; **never** to verified (except by merging after Merge & done), **never** dismissed, **never** reordered.
- Only the user changes an item's links and area; yours go in `suggest_*`.
- A `later` item is never started and doesn't count as open work.
- When you make a call the user didn't (a library, a default, a layout) or learn a lesson, write a proposed decision
  (`orchestrator.py decide … --status proposed`, `kind: lesson` for a lesson) and carry on; it waits for their OK.
- Item files are the source of truth; the page re-reads them every 2 s.
- A parent item (a feature split into tasks) is never started or finished by you: work on its tasks.
- Never set an item's `accepted:` (the user's ticks on Evidence), and never edit an old decision's text: supersede it.
- In a worktree, never edit or commit `.orchestrator/` files: the main repo's copy is the one that counts.


## Lanes: who does what (FEAT-028)

The work runs in lanes, so the page answers within a minute or two even while things are being built:

1. **Server:** `serve_board.py serve`, a background shell, all session.
2. **You, the session the user talks to (the dispatcher):** run the waiter; read every press and route it to a lane;
   do **Merge & done** yourself at once (git on main: seconds), and `cancel`, `wrapup` and `retype`. **You are the only
   one who commits `.orchestrator/`**: helpers write item files, you commit them when they hand back. Relay each
   helper's result to the user in a line or two.
3. **Quick answers: one helper** (the Agent tool, in the background) for triage, investigate, propose, evidence,
   discover, plan, revise, a sent page (`feedback-…`), chats, explain, drop and decision. Start it on the first such
   press with the quick-answer hand-off (`references/tracker.md`, Lanes), then give it each later press with
   SendMessage, so it keeps its context. One press at a time, oldest first: keep the rest until it hands back.
4. **The build queue: one build at a time.** ▶ Start (no note) or Approve & start: `orchestrator.py worktree`, then a
   build helper in that worktree, with the build hand-off. A Start while a build runs stays queued (`queued:`); when
   a build reaches review, start the next queued one.
5. **Parallel builds:** `note: parallel with X` gets its own worktree and build helper; **at most 3 builds at once**
   (a 4th waits in the queue). **Reopen** goes back to that item's build helper (SendMessage), or a new one in its
   worktree.

Each helper reports with `serve_board.py progress --item <ID> --lane answer|build|parallel --step "…"`, so the strip
reads "Answering … · Building … (N queued) · Parallel …". Helpers read SKILL.md first and follow Buttons and Always;
they **never** commit `.orchestrator/`, run the server or waiter, merge, push, start other items or prompt in the
terminal.

**When anyone needs the user** (a helper or you): write the question in the item's chat (`## Claude · <time>`), run
`serve_board.py progress --item <ID> --waiting "<the question, short>"`, and stop that item (no `--done` while it waits). The strip turns red
("Waiting on you"), the item shows under Needs you and the tab icon gets its dot, until the next step on that item.
A helper then hands back `WAITING: <question>`; when the user's reply arrives (`chat` on that item), SendMessage it
to that same helper. **Never** leave a question only in a Progress note or in the terminal (BUG-042).

**An answer resumes the work (BUG-042):** when the user answers an item that is waiting on them (or paused for their
call), run `serve_board.py progress --item <ID> --step "resuming: <their answer, short>"` **first**, before handing it
to the helper or carrying on yourself. That clears the red strip and shows the build moving. Then report a step for
each real step, as in any build, and `--done` only when it is finished. A reply is not the end of the work.

**Without a helper tool** (no Agent tool, or it fails): do every lane yourself, in turn, as one session; still use
`--lane` and `--waiting`.

## Buttons: every event the Tracker sends (BUG-041)

**These are the rules for each button, and this is the only place they live**, so they hold even after a long
session is summarised. `references/tracker.md` has the file formats and commands, not rules. Each press arrives
as `planner-<event>-<ID>`; handle every event the waiter lists, oldest first, then start `wait` again.

- **`triage`** *[lane 3]* (quick-add): write `suggest_area`, `suggest_priority`, `suggest_links`, optionally `suggest_type` /
  `suggest_dup`, and `suggest_why` (why this area and priority: what it affects, how often, where it fits; look at
  any pasted picture). Leave `status: inbox`. **Never** a fix, a code sketch or "the fix is…".
- **`investigate`** *[lane 3]*: find the cause; reproduce it if you can. Add `## Findings · YYYY-MM-DD HH:MM`: what happens,
  the likely cause with file:line references, how sure you are, and which button fits next (Propose a fix, Gather
  evidence, or plan it). **Never** a fix, a "Proposed fix" line, a code sketch or "the fix is…", and never change code.
- **`propose`** *[lane 3]* (bugs and tasks; on a feature, do `plan`): add `## Proposed fix · YYYY-MM-DD HH:MM`: 3–5 bullets
  (files and approach, why, risk, test), a diagram only for a flow. **Change no code.** **Not this…** arrives as a
  chat: answer, and write a new `## Proposed fix` section when asked (it replaces the earlier one).
- **`evidence`** *[lane 3]*: run the tests, scripts or replays that bear on it; add `## Evidence gathered · YYYY-MM-DD HH:MM`
  with the exact commands, what came out and what it shows. **Change no code.**
- **`discover`** *[lane 3]* (Run a discovery round): a short round `<ID>-discover` (playback, 2–4 questions; choices Keep asking,
  the default, and Propose the plan). Set `round:` on the item. **Never** plan or build from it unless the user picks
  Propose the plan.
- **`plan`** *[lane 3]* (Propose a plan, features): build the plan page `<ID>-plan.html` straight away from the item and its
  chats; unsure points are open decisions with your pick. Set `round:`. **Build nothing.**
- **`feedback-<board>`** *[lane 3]* (a page was sent): see "Handling a sent round". On a plan page only **Approve the plan**
  applies it (`plan-feature`, `save-plan`); **Change something** means a revised plan page; nothing picked means do
  nothing and close it with a status message.
- **`revise`** *[lane 3]* (Revise the plan): a revision round (`orchestrator.py revise-round`), then the revised plan page.
  **Change the plan only when that page is approved** (`save-plan --project`).
- **`start`** *[lane 4 or 5]* (▶ Start, or Approve & start on a proposal):
  - `note: approved fix: <section>`: build **exactly that proposal**, nothing more or different.
  - `note: queue after X`: leave it planned; start it as soon as X is done.
  - `note: parallel with X`: its own worktree (`orchestrator.py worktree`) and build helper (Lanes, 5).
  - Otherwise the build queue (Lanes, 4): one at a time. Uncommitted changes in the way: ask in the item's chat
    (with `--waiting`), **never stash**.
  - The work: branch `item/<ID>-<slug>`, `status: doing`, a `## Progress` note, `serve_board.py progress` steps.
    Finished: commit, `## Summary` + `## Evidence` (ending with **To check:**), `status: done`,
    `orchestrator.py review`, `progress --done`. **Never** set verified yourself.
  - **Stopping part-way** (a question, a choice between options, a blocker): `--waiting "<what you need>"` and the
    item's chat, as in Lanes. **Never** `--done`, and never only the Progress note: `--done` is for finished work.
- **`merge`** *[lane 2]* (Merge & done; the page set `status: merging`): merge **now, before anything else**: `git switch main`,
  `git merge --no-ff <branch>`, remove its worktree, **delete the branch** (a replayed copy's original too), then
  `status: verified` and a history line. Only that makes it verified. If the merge changed the skill and the repo
  publishes it (`tools/build_package.py`), refresh that copy with the merge's message: it bumps the version. Tell
  the user the new version; **never push**. If it can't merge, leave it `merging` and say why at once.
- **`reopen`** *[lane 4 or 5]*: fix it on the same branch, new `## Evidence`, done again. Empty note: ask on a round page.
- **`cancel`** *[lane 2]* (■ Stop): commit the work as `wip:` on its branch, back to `planned`, keep the branch, update
  Progress. **Never** merge, reset or delete.
- **`chat`** *[lane 3, or the helper waiting on it]* on an item: append `## Claude · YYYY-MM-DD HH:MM` and a short reply to `chat/<ID>.md` (the user's
  message is already saved there: **never add it again**, never rewrite earlier messages). Don't change status or
  links from a chat. If the item was waiting on the user, the message is their answer: **resume it** (Lanes, "An
  answer resumes the work"): first the `resuming:` step, then the build's steps.
- **`chat-project`** *[lane 3]* (Ask Claude): answer from the whole plan in `chat/project.md`. **Never** create or change items,
  decisions or code from it; suggest **Make it an item**.
- **`explain`** *[lane 3]*: append to `explain/<ID>.md`, going deeper each level; never rewrite earlier sections. `note: answer:
  …` explains that one answer only; a whole-item explain has no fix or code sketch.
- **`explain-<board>-<qid>`** *[lane 3]* (Explain more on a round): write the HTML to its `answer_file`.
- **`decision`** *[lane 3]* (a proposed decision turned down): reply in its History or write a new proposed decision that
  supersedes it, and adapt the work.
- **`retype`** *[lane 2]*: run `orchestrator.py retype`, commit, and triage it again if it's still in the inbox.
- **`drop`** *[lane 3]* (a log or capture): one inbox item per distinct problem, each pointing at its lines; check for
  duplicates first; then `drops/<id>.md`.
- **`wrapup`** *[lane 2]*: let running tasks finish, write Progress notes, stop the waiter, then say it's safe. `note: cancel`
  means carry on.
- **`planchange`** *[lane 2]* (retired): change nothing in `milestones/`; if work is asked for, plan it as a feature.
- A test failing outside your item: don't fix it there; file it with `orchestrator.py failure`.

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
- `references/tracker.md`: the `.orchestrator` file formats and the commands for each event (the rules are in Buttons, above).
