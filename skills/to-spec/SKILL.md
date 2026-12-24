---
name: to-spec
description: "Turn the current conversation into a spec and publish it to the project issue tracker: no interview, just synthesis of what you've already discussed."
disable-model-invocation: true
---

<!-- Local fork of mattpocock/skills to-spec (MIT, see ../../LICENSE-mattpocock-skills). upstream/ holds the version it was taken from. Every local change is listed under "Local changes" at the end. -->

This skill takes the current conversation context and codebase understanding and produces a spec. Do NOT interview the user; just synthesize what you already know.

The issue tracker and triage label vocabulary should have been provided to you. If not, tell the user to run `/setup-workflow`.

Before step 1, run `python3 ~/.claude/skills/setup-workflow/scripts/settings.py steps spec`. Read each file it prints and load each `skill:<name>`. They add what matters in this project's specs, and they win over this skill where they disagree.

## Process

1. Explore the repo to understand the current state of the codebase, if you haven't already. Use the project's domain glossary vocabulary throughout the spec, and respect any ADRs in the area you're touching.

2. Sketch out the seams at which you're going to test the feature. Existing seams should be preferred to new ones. Use the highest seam possible. If new seams are needed, propose them at the highest point you can. The fewer seams across the codebase, the better - the ideal number is one.

Check with the user that these seams match their expectations.

3. Write the spec using the template below and show it to the user. Publish it only once they say yes, to the project issue tracker, with the `ready-for-agent` triage label - no need for additional triage.

   On GitHub, write it to a file under one `# 01: <Title>` heading, then run `python3 ~/.claude/skills/to-tickets/scripts/publish.py <spec.md> --repo <owner/name>` (`--dry-run` first). It reuses an issue that already has the title, so keep the title when you run it again after an interruption, and never create the issue by hand. On another tracker, look for an issue with the title before you create one.

<spec-template>

## Problem Statement

The problem that the user is facing, from the user's perspective.

## Solution

The solution to the problem, from the user's perspective.

## User Stories

A LONG, numbered list of user stories. Each user story should be in the format of:

1. As an <actor>, I want a <feature>, so that <benefit>

<user-story-example>
1. As a mobile bank customer, I want to see balance on my accounts, so that I can make better informed decisions about my spending
</user-story-example>

This list of user stories should be extremely extensive and cover all aspects of the feature.

## Implementation Decisions

A list of implementation decisions that were made. Write each one as the decision, then why (the user story or problem it serves), then the alternative that was weighed and why it lost. A decision with no alternative says "no alternative weighed". This can include:

- The modules that will be built/modified
- The interfaces of those modules that will be modified
- Technical clarifications from the developer
- Architectural decisions
- Schema changes
- API contracts
- Specific interactions

Do NOT include specific file paths or code snippets. They may end up being outdated very quickly.

Exception: if a prototype produced a snippet that encodes a decision more precisely than prose can (state machine, reducer, schema, type shape), inline it within the relevant decision and note briefly that it came from a prototype. Trim to the decision-rich parts, not a working demo, just the important bits.

## Checked, nothing to change

One line per area that was looked at and needs no change, with what was checked, so the implementer doesn't look again and the reviewer can tell a deliberate omission from a missed one.

## Testing Decisions

A list of testing decisions that were made. Include:

- A description of what makes a good test (only test external behavior, not implementation details)
- Which modules will be tested
- Prior art for the tests (i.e. similar types of tests in the codebase)
- Test data needed: the seeds, fixtures or records the tests depend on, and where each comes from

## Out of Scope

A description of the things that are out of scope for this spec.

## Further Notes

Any further notes about the feature.

</spec-template>

## Local changes

Taken 2026-11-23 from github.com/mattpocock/skills at commit abeeaf9 (`skills/engineering/to-spec/`, MIT licence), first into another project and moved to the core on 2026-11-25. When upstream changes, diff it against `upstream/`, carry the changes in, keep the changes below, then replace `upstream/`.

| Date | Change | Why | Upstream? |
|---|---|---|---|
| 2026-11-24 | Points at `/setup-workflow`, not `/setup-matt-pocock-skills` | `setup-workflow` took over writing `docs/agents/*.md` | Local only |
| 2026-11-25 | Runs `settings.py steps spec` for its step additions | Packs and projects add their rules without changing the core | Local only |
| 2026-11-25 | Each decision carries its why and the alternative weighed; new "Checked, nothing to change" section; Testing Decisions names the test data needed | The spec is the plan in spec to PR, and these were the gaps against a pack's delivery plan | Propose upstream |
| 2026-12-24 | Shows the spec and waits for a yes, then publishes it on GitHub with `to-tickets`' `publish.py` | Publishing asked nobody, and doing it twice made two issues | Local only |
