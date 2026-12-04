# Project Orchestrator

A [Claude Code](https://claude.com/claude-code) skill for planning and running a software project
in your browser instead of in terminal text. Claude asks you about the project in short visual
rounds (it plays back what it understood, asks 2–4 questions with examples and sketches, and you
answer on the page and press **Send**), and nothing gets built until you approve the plan. After
that, the **Tracker** page is where the work lives: bugs, features and tasks, what Claude is doing
right now, what needs you, and every decision made along the way. You press the buttons; Claude
does the work and reports back on the same page.

![The Tracker](docs/tracker.png)

## What you need

- **Claude Code**
- **Python 3** (3.8 or newer; only the standard library, nothing to `pip install`)
- **A browser** (Chrome or Edge work best; they can also open the Tracker straight from disk)

## Install it (pick one)

**1. As a plugin, from GitHub.** In Claude Code:

```
/plugin marketplace add <github-user>/project-orchestrator
/plugin install project-orchestrator@project-orchestrator
```

(`<github-user>/project-orchestrator` is the GitHub repo this package is in.)

**2. For you, in every project.** Copy the skill folder into your personal skills:

```
git clone https://github.com/<github-user>/project-orchestrator
cp -r project-orchestrator/skills/project-orchestrator ~/.claude/skills/
```

On Windows the folder is `%USERPROFILE%\.claude\skills\`.

**3. For one project (and everyone who works on it).** Copy the same folder into the
project and commit it:

```
mkdir -p .claude/skills
cp -r project-orchestrator/skills/project-orchestrator .claude/skills/
git add .claude/skills/project-orchestrator
```

Restart Claude Code after installing so it picks the skill up.

## Start it

Open Claude Code in your project's folder and say:

```
start project orchestrator
```

Claude sets up the project's folder, starts a small local web server and gives you the link
(`http://127.0.0.1:<port>/orchestrator`). The first time, it starts with a discovery round:
a page of questions about what you're building. Answer what you can, skip what you can't, and
press **Send to Claude**. Asking for a plan, a roadmap or "help me track the bugs in this" also
starts it.

![A round page](docs/round.png)

Claude will also offer to add a hook, so that every new Claude Code session in the project
starts knowing what's queued and in progress, and the page turns red when Claude is waiting on a
permission prompt in the terminal.

## A short tour of the Tracker

Along the top: **Plan** (the approved plan), **Tracker** (the work), **Decisions** (every
choice made, with why), **Ask Claude** (a chat about the whole project). The strip under it shows
what Claude is doing right now, how much of your usage is left, and **Wrap up**, which gets
everything saved before you `/clear` or close the session.

In the Tracker:

- **Quick add** (the box at the top): type a bug, feature or task and press **Add**. It lands in
  the inbox, and Claude suggests a type, an area and a priority for you to accept.
- **Roadmap**: what's up next, in order (drag to reorder), and the open work in each area.
- **Needs you**: suggestions to accept or dismiss, and finished work to check.
- **Board**: every item by status. **Requirements** and **Activity** show the plan's
  requirements and what happened lately.

On an item:

- **Run a discovery round**: Claude asks you a short round of questions about it first.
- **Investigate**: Claude finds the cause of a bug, without changing code.
- **Propose a fix** / **Propose a plan**: Claude writes what it would do; **✓ Approve** starts it.
- **▶ Start**: Claude makes a branch and builds it, with its steps shown live on the item.
  **⇉ Start now, in parallel** runs it alongside the current one; **■ Stop** parks it.
- **Explain**: Claude explains any answer of its own in more depth, right there.
- When it's done, Claude adds a summary, evidence and the diff. **Merge & done** merges the
  branch; **Reopen** sends it back with a note.
- Every item has its own chat.

## How it stores things

Everything is plain files in your repo, in a folder called `.orchestrator/`, so it's versioned in
git with your code and there is no database or account:

```
.orchestrator/
  project.md       the project's name and settings
  items/           one Markdown file per bug, feature or task (BUG-014.md …)
  areas/           the areas items are grouped in
  decisions/       one file per decision (D-001.md …), with the reasons
  chat/ explain/   conversations and explanations about items
  rounds/          the question and plan pages
  feedback/        your answers to them
  orchestrator.html  a copy of the Tracker that also opens from disk (Chrome / Edge: pick the folder)
```

Live state (Claude's status, waiting requests, screenshots) is git-ignored. You can read and edit
every file by hand; the Tracker picks the changes up.

**Used the earlier "planner" version?** Your project has a `.planner/` folder. Run this once in
the project, with the page server stopped, then commit:

```
python <skill folder>/scripts/migrate_folder.py --repo .
```

It moves `.planner/` to `.orchestrator/` and points your hooks at the new scripts.

## What's in this package

```
.claude-plugin/plugin.json        the plugin
.claude-plugin/marketplace.json   a marketplace with this one plugin, so /plugin marketplace add works
skills/project-orchestrator/      the skill: SKILL.md, scripts/, assets/ (the pages), references/
docs/                             the pictures in this README
```
