# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

Penniless is a personal finance app (ingest bank statements, deduplicate,
categorize, show trends and simple planning), built solo to learn architecture by doing.

- `docs/architecture.md`: **confirmed** architectural decisions, plus Leaning and Open items. Read it to learn the project's
  fundamental decisions.
- `docs/direction.md`: goals and ideas. **Direction, not a plan.** Don't treat its order or concepts as requirements.
- `docs/mvp-roadmap.md`: the agreed MVP as ordered concept steps, each with a check. The owner builds them one at a time.
- `docs/glossary.md`: one word per meaning. Use these terms in code, docstrings and docs, and avoid the listed synonyms.

## Working rules

- If a change would contradict a decided entry in `docs/architecture.md`, raise it instead of proceeding.
- Write comments, docstrings and docs in ASD-STE100 Simplified Technical English.
- Do not refer to decision numbers (such as D10) or other doc entries in code, docstrings, comments or tests.
  The decisions guide agents when they make new work. They do not explain code. Code explains what it does
  in its own words.
- Favor small, testable increments, and explain the architectural reasoning when introducing a new layer or concept. The user is learning.
- Do not add comments that turn off a check, such as `# noqa` or `# type: ignore`. Fix the code, or change the
  tool configuration in `pyproject.toml`. `just check` fails on these comments.
- After each code change, run `just check` and `just test`. Both must pass before you say that the work is complete.

## Recording decisions

When a decision comes up that will shape later work and decisions, and that the code alone won't show,
draft an entry for `docs/architecture.md` and write it only after the user confirms. Never record your own
suggestions as decided. A change in meaning gets a new number and the old entry is deleted; a decided Open
item is removed from Open.
