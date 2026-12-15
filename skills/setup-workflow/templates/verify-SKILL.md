---
name: {{name}}
description: How to check that each feature of this project works, with a feature map of where its code and tests are. Read it before exploring the code, when testing a change, or when planning which tests cover an area.
---

# {{name}}

Read the feature's row before exploring. If a run had to explore or found a row wrong, the retro fixes the row.

In the Code column, name the folder and a starting function the code index takes over from (`python3 ~/.claude/skills/ast/scripts/code_index.py callers <function>`), so a run follows the code from there instead of exploring.

## Feature map

| Feature | Code | Tests | How to check |
|---|---|---|---|
{{rows}}

## Routes still to map

Move each route into a feature's row the first time a run touches it.

{{routes}}
