# Vision

Where this core is heading: one self-improving stack of workflow skills that is generic enough to carry to any project, with each project's specifics held in a pack and its run data held in the project.

## The pipeline

1. **Grill, with docs.** The agent questions the developer until the design is shared, writing the glossary and decisions down as it goes. Code exploration is done through scripts where possible, so the main thread keeps conclusions, not file dumps. (Matt Pocock's grilling and domain-modelling discipline.)
2. **Plan with a spec and tickets.** The agreed design becomes a spec and then tickets. (Matt Pocock's to-spec and to-tickets.)
3. **Implement deterministically.** Scripts and orchestration do the mechanical work, and the agent fills in only what needs judgement. (Lauren Tan's approach to deterministic agent workflows.)
4. **Retro.** Grade the run, then turn friction into more scripts, lint rules, hooks and orchestration. These restrict the agents more and rely on determinism instead of prose.

## Two ratchets

- **Restrictions tighten every run.** A mistake that a check can catch becomes a check, so the same mistake cannot return.
- **Autonomy is earned.** Each tightening, and each graded run, earns the agent more freedom and the developer less handholding. Autonomy level 0 behaves exactly as the workflow did before any of this.

The two are linked: the ledger of graded runs is what justifies loosening the leash.

## Goals

Cost-effective, efficient and minimal, with code that gets better each run.

## Keeping an existing workflow whole

A team's existing workflow, with its phases, checkpoints, friction log, stage-per-session and final review, is kept whole. Making it generic only moves project specifics into a pack. Generic pieces are added or merged in, never swapped in for what is there, and no generic step is removed or weakened.

## Where things live

- This core holds generic skills, scripts and hooks, and no project facts.
- In Jig's own code, [where a change belongs](docs/decisions.md#where-a-change-belongs-rust-python-or-a-pack-71) decides between the Rust driver, a host adapter, Python and a pack. The [runtime roadmap](https://github.com/arpydev/jig/issues/70) tracks progress.
- A pack holds one project's or developer's specifics and can stay local.
- Run data (retros, grades, friction logs) stays with each project, never in the core.
- Prefer a script, lint rule or hook over prose whenever the environment can prove or enforce a rule.
