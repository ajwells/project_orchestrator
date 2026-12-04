# Round pages: the ROUND data

Every round, explore and plan page is `assets/round.html` with one data block.
Write the data to a `.js` file and build:

    py <skill>/scripts/build_round.py --data r.js --out <pages>/<id>.html

Contents
1. Top-level fields
2. Playback
3. Question types
4. Explore rounds: drawn sketches
5. Plan pages
6. Timeline
7. Checklist before publishing

## 1. Top-level fields

```js
const ROUND = {
  id: "track-d3",                       // unique; also the localStorage key and the feedback file name
  project: "Project Orchestrator · tracking work in progress",
  label: "Stage 1 · Discover · round 3: triage, proof and staying informed",
  timeline: { … },                      // section 6
  carryFrom: "track-d2",                // optional: reuse "Explain more" answers from that round
  playback: { … },                      // section 2
  questions: [ … ],                     // section 3; 2–4 per round
  nextOptions: [["ask", "Keep asking", "Another small round."],
                ["explore", "Explore designs", "Compare concrete designs side by side."],
                ["plan", "Draft the plan", "Requirements and a build plan, open decisions listed."]],
  nextWhy: "optional line above the next options",   // the page orders the buttons itself (BUG-033):
                                        // stay or go back on the left (ask, revisit, change, revise), forward on the right (explore, next, plan, approve)
  missed: "Anything about X I haven't asked about?",
  plan: { … }                           // plan pages only; section 5
};
```

## 2. Playback

What you took from the last round, for the user to tick ✓ / ✕. Unticked means
**unconfirmed**, not agreed: carry those items into the next round.

```js
playback: {
  title: "What I took from round 2 (tick ✓ or ✕)",
  items: ["One sentence per reading, concrete, in the user's terms.", "…"],
  confidence: 65,          // 0–100, the "how well I understand" meter
  gaps: "What's still unclear and what this round covers. Say when you think a plan is possible."
}
```

Play back contradictions with earlier rounds as explicit readings to confirm.

## 3. Question types

Every question has `id`, `type`, `title`, `why` (shown as "Why I'm asking"), and an
optional `figure` (inline HTML/SVG shown above the answers). Every question gets an
"Explain more" button automatically.

| type | fields | use for |
|---|---|---|
| `chips` | `options: [..]`, `multi: true`, `other: true` | early scoping; switch to rank / options once the user ticks everything |
| `text` | `placeholder`, `mono: true` | examples, pasted samples |
| `rank` | `options: [..]` (your suggested order) | priorities; the user drags to reorder |
| `revise` | `sections: [{key, title, addLabel, rows: [{id, text, suggest?: {act, to, why}}]}]` | (FEAT-025) a whole plan, every line with keep / change / drop and an add box per section; Claude's suggestions start applied with Undo. `orchestrator.py revise-round` writes it |
| `pairs` | `pairs: [["A wins", "B wins"], …]` | this-or-that trade-offs, with "it depends" |
| `options` | `options: [{key, title, code?, mock?, pros, cons, rec?}]`, `note?` | concrete alternatives side by side |

Rules that came from real use:
- Never pre-select. Mark your recommendation with `rec: true` ("Claude's pick").
- Keep `code` samples ≤ 34 characters wide and plain ASCII (box-drawing characters misalign).
- Use real examples from the user's project (their protocol, their files), not foo/bar.
- If the user skipped questions to raise something else, ask the skipped ones again next round.

## 4. Explore rounds: drawn sketches

For page or UI designs, give each option a `mock`: small HTML using the `.mk-*`
classes, drawn in the option card. Helpers defined in the data file work:

```js
const TOP = on => `<div class="mk-top"><b>msgdef</b>${["Plan","Tracker","Decisions"].map(t =>
  `<span class="mk-tab ${t === on ? "on" : ""}">${t}</span>`).join("")}<span class="mk-sp"></span><span class="mk-badge">inbox 2</span></div>`;
const CARD = (id, t, k, st) => `<div class="mk-card"><span class="mk-id ${k}">${id}</span> ${t}${st ? ` <span class="mk-st ${st}">${st}</span>` : ""}</div>`;
```

Classes: `mk-top mk-tab(.on) mk-sp mk-badge mk-vt mk-card(.live) mk-id(.bug/.feat/.task) mk-st(.doing/.review)
mk-cols(.c5/.c2) mk-h mk-ms(.dim) mk-mh mk-bar>i mk-grid mk-n mk-split(.r) mk-faded mk-drawer mk-full mk-exp
mk-feed mk-kv>i mk-diff mk-btn(.p) mk-back mk-claude mk-pulse mk-tr`.

## 5. Plan pages

Built only when the user picks "Draft the plan". `questions` become the open
decisions (the plan uses your pick until answered). Next options are usually
approve / revise / back to Explore.

```js
plan: {
  root: "One line: what the thing is",               // top of the requirement tree
  msLabel: "Its tasks",                              // heading inside each big piece's card
  vision: "One or two sentences.",
  facts: [["6", "big pieces"], ["3", "open decisions"]],
  tree: [{ id: "R1", title: "Group", items: [["R1.1", "Requirement", "ok|dv|as|op", "source or Q1"]] }],
  arch: `<svg viewBox="0 0 900 300">…</svg>`,         // classes: box acc ok ln, text.m; marker id "ah"
  archNote: "One line under the diagram.",
  pieces: [{ id: "P1", name: "…", area: "engine", proto: "short tag", tasks: ["builds …"], done: ["done when …"] }],
                                                      // each big piece becomes a parent item in its area, its tasks under it
  lanes: [{ name: "Lane", items: [[fromIdx, toIdx, "label", "acc|warn|good"]] }],
  defaults: [["D1", "Default you'll use unless they object"]],
  risks: [["K1", "Risk", "Mitigation"]]
}
```

When the plan is approved, write the `pieces` as `seed --plan` JSON (`title` = name, `area`, `done`, `tasks`) and run
`orchestrator.py seed --repo . --plan <file>`: each piece is a parent item (`status: split`) in its area with its tasks as
child items (`part_of:`). There are no milestones. An old page with `milestones:` still renders.

Tags: `ok` confirmed (cite the round), `dv` follows from scope, `as` assumption, `op` open decision (cite `Qn`).
Every item gets a ✎ flag the user can use; flagged items arrive in the feedback.

### A feature's discovery round

For one new feature on the Tracker (the user pressed **Run a discovery round** on it): the same
round page, kept short. `id: "<ID>-discover"`, `label` naming the item, playback of what the item
says so far, 2–4 questions about the feature only, and `nextOptions` that fit: usually
`[["ask", "Keep asking", "Another small round."], ["plan", "Propose the plan", "A plan page for you to approve."]]`.
An answer like "look into it later" becomes a backlog feature (`status: later`), not part of this one.
The answers become the feature's plan page (`thePlan`): one piece of work, or a parent item with its tasks.
See `references/tracker.md`, "A feature's discovery round".

## 6. Timeline

Every page shows where the project is. List every round so far, including this one:

```js
timeline: { stages: [
  { name: "Discover", note: "what & why", rounds: [{ id: "track-d1", page: "track-d1.html", topic: "What tracking means" }] },
  { name: "Explore", note: "design options", rounds: [] },
  { name: "Plan", note: "you start it", rounds: [] } ] }
```

The timeline ends at Plan: there's no Build stage. Building happens in the Tracker (▶ Start, its live steps, review), not on round pages (FEAT-018).

A round the user skipped questions in gets `skipped: true`.

Older rounds pick up newer ones from the server (BUG-031). A round page of an item (`<ID>-discover…`, `<ID>-plan…`) opened through the Project Orchestrator server asks `GET /__rounds?item=<ID>` which round pages exist now, adds the ones its timeline doesn't list (as links, in the right stage), keeps its own "Round N of M", and says "There's a newer round →" when it isn't the newest. Opened as a file, or for project rounds (no item ID), it shows only what was written into it. This lives in `assets/round.html`, so a page gets it when it is built (or rebuilt) with that template.

A plan page (an item's `<ID>-plan`) also carries `thePlan`: the design decisions, one final example, the tickets (drawn as a tree and a board) and the folded diff. See `references/tracker.md`, "A feature's discovery round", step 2.

## 7. Checklist before publishing

- Build it, then render it headless and look at the screenshot (overflowing code, cramped sketches).
- Playback carries every unconfirmed item forward.
- 2–4 questions; each has a `why` that says what the answer changes.
- No question is pre-answered; your pick is marked, not selected.
