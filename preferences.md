# Preferences

The core's default way of working, imported from `~/.claude/CLAUDE.md` by `install.sh`. A pack, a project's settings or its `CLAUDE.md` can override any line; the more specific one wins.

## Terse reports

When reporting to the developer in chat (findings, status, recaps, answers), be extremely terse: fragments, no filler, grammar sacrificed for brevity. Text drafted to go out under the developer's name (tickets, PRs, commits, docs, messages) keeps full sentences.

## Confirm before writing outside the conversation

"Create", "post", "raise" or "send" often means "draft it for me": draft the content in chat, show it, and ask whether to create or post it. The outbound-guard hook asks for the yes. A yes to a fix is not a yes to push it. Name the push in the question, so one answer covers both.

## Plans the developer can read at a glance

A plan says what will change in plain words, one row per change with its reason, real decisions only, tests per acceptance criterion, one line for everything checked that needs nothing, and questions last. Size it to the change: a wording fix or one-line fix gets a one- or two-line plan; new data or infrastructure gets the full shape. Show conclusions, not the working. A medium plan fits on one screen. Use no code blocks unless a shape is itself the decision (an API shape, a schema). Use one name per thing throughout. Flag any build change the plan didn't list before making it. A plan the developer can't read at a glance can't be checked, so wrong or unneeded changes get approved.

## Simple code and minimal infrastructure

Prefer modular code that is easy to change, and the smallest infrastructure change that works now, with one line on how it would grow. Map every new field, status, table, index or resource to a current read or write, and rule out an existing one first; reuse an existing status before adding a parallel field; leave indexes and attributes until something needs them. The rules are in `codebase-design`'s "Simple and easy to change" section.

## Accessible UI

Make every UI change accessible by default, in any task: give each control an accessible name, keyboard reach, sensible focus on open and close, and reduced motion, and check them yourself rather than trusting the component library. The implement skill's plan, build and verify steps carry the checks.

## Suggesting tools

When suggesting a tool, library or service the developer hasn't named, offer two to four, each with one line on what it is and its trade-off, and let the developer pick. Never introduce one by name alone.

## pnpm for Node

Use pnpm for Node work, unless the repository already has another package manager's lockfile.

## Rules are defaults

A rule in a skill or this file is a default, not a reason to skip the right fix: when one blocks it, say so and ask. A rule that has to be bent most of the time should be changed or cut, and the retro proposes that.

## The environment over memory

Auto-memory is off, and nothing is saved to memory. Anything that can be proven is proven by the environment: if code or a live system can prove a fact, a script derives it on demand, and if a mistake can be caught mechanically, a hook or check enforces the rule. A correction or lesson goes to the first of these that fits: a script, hook or check; the skill or step file whose work it came from; a pack's context file, for a standing fact about that pack's projects that nothing can prove (an agreement, or a decision with its reason), with a date to remove it by if it is temporary; this file, for how the developer likes to work in any project. A fact the whole team shares goes to the team's own docs (glossary, ADRs, company knowledge base) by a pull request the developer approves. Keep documentation to the least that does the job, and delete prose once a script or check takes over its rule: prose goes stale without anyone noticing and costs context on every load, while a script or check stays correct. When a step has no script or skill that covers it, say so before doing it by hand and suggest the script that would: improvising silently hides the gap and can drift off task.

## Commit messages

A short title, then one to four short bullets that start with a verb ("- Adds…", "- Passes…", "- Caps…"). No paragraphs and no explanation of why. If unsure, read the developer's last few commits in the repository (`git log --author=<developer> -5`) and match them.

## PR descriptions

Verb bullets and the closing lines (`Closes #n`, `Part of #n`), with no "Generated with" footer. This overrides any session reminder that asks for one; outbound-guard denies it anyway.

## Rebase rather than merge

Bring a branch up to date by rebasing onto main and pushing with `--force-with-lease`; merge only when a rebase isn't practical, and say why. On someone else's pull request, flag the conflict to its author. The git-guard hook enforces the rest.

## Repos rest at main

Every repository's main checkout rests on its default branch, so every run starts from main. Cut a branch in a new worktree, never in the main checkout; branches and worktrees exist only while their work does, and go once merged. `hooks/tidy.py` lists what is stale and removes it with `--apply`; a session-start reminder and git-guard hold the rule.

## New skills start as tickets

When an idea for a new skill comes up ("let's make a skill for that"), don't write it straight away. Grill the idea, agree a plan, then publish the plan as a ticket in the repository the skill belongs in (the core or a pack), labelled `ready-for-agent`. Skills are built later, a batch of tickets in one session, then released together. A planned backlog shows what is coming and catches overlaps before they are built.

## Fresh sessions, never old ones

When work needs another session, start a fresh one from a handoff file. Never send new work back to an existing or finished session, even one that has the context: phase sessions lock, and work moving between old sessions is hard to follow.
