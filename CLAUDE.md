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
- Suppression comments, such as `# noqa` and `# type: ignore`, are banned. Fix the code.
- After each code change, run `just check`, `just test` and `just coverage`. All three must pass before you say that the work is complete.

## Recording decisions

`docs/architecture.md` holds only the rules that an agent must know before it builds new functionality.
Propose an entry only if both of these are true:

- An agent that builds a new feature without the rule would write different code.
- No code, test, type check or import-linter contract stops that mistake.

Do not propose an entry for:

- How existing code works, such as how migrations are applied or which module owns the database path.
  The code shows it.
- Behaviour that a test enforces, such as the limits that the domain puts on an amount.
- A choice that affects one module only. Put the reason in a docstring or in the commit message.
- The decisions in a study plan. They are implementation choices, not architecture entries.

Most steps need no entry, also the roadmap steps that "decide" something. If a decision fails the check,
say so and do not draft an entry. If it passes, draft the entry and write it only after the user confirms.
An entry states the rule and its reason, not the mechanism. Never record your own suggestions as decided.
A change in meaning gets a new number and the old entry is deleted; a decided Open item is removed from Open.
