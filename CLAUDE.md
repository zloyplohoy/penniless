# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

Penniless is a local-first personal finance app (ingest bank statements, store in DuckDB, deduplicate,
categorize, show trends and simple planning), built solo to learn architecture by doing.

- `docs/architecture.md`: **confirmed** architectural decisions, plus Leaning and Open items. Read it before structural changes.
- `docs/direction.md`: goals and ideas. **Direction, not a plan.** Don't treat its order or concepts as requirements.
- `docs/mvp-roadmap.md`: the agreed MVP as ordered concept steps, each with a check. The owner builds them one at a time.

## Architecture (decided; details and reasons in docs/architecture.md)

- Python 3.14, uv, Ruff, ty (type checker); DuckDB for storage, accessed only from a storage adapter (no SQL in domain, services
  or UI). The database file lives in `data/`, which **must be gitignored** (add the ignore rule when `data/` is created; it holds real financial data).
- Hexagonal: core (domain + services) depends only on `typing.Protocol` interfaces; core never imports
  adapters or UI; one composition root is the only place that builds concrete adapters.
- Medallion layout: bronze (raw parsed rows + source files) → silver (clean transactions) → gold as SQL views.
- Reloading reconciles (D7): any file can be reloaded and ends in the same correct state; changed rows
  (pending → completed, renamed merchants) are updated, never duplicated or deleted; report
  inserted/updated/skipped counts. Identity uses only fields stable across exports (`docs/data-sources.md`).
- UI is **not decided** (leaning FastAPI + HTMX). How a transaction is identified for dedup, and the other items under Open, aren't decided either.

## Working rules

- **Grow structure on demand.** Create a package, module or file only when code being written now needs it.
  Never scaffold ahead from `direction.md`. Interfaces start in one `ports.py`.
- Check `docs/architecture.md` before structural changes. If a change would contradict a decided entry, raise it instead of proceeding.
- Favor small, testable increments, and explain the architectural reasoning when introducing a new layer or concept. The user is learning.

## Recording decisions

When an architectural decision comes up in conversation (a choice that constrains structure, dependencies,
storage, boundaries or tooling), draft an entry in the `docs/architecture.md` format (`### Dn — title (date)`
with **Why** and **Means**) and show it to the user. Write it to `docs/architecture.md` only after they
confirm. Never record your own suggestions as decided; unconfirmed leanings go under Leaning or Open. A
rewording that keeps the meaning may be edited in place (still with the user's OK). A change in meaning gets
a new numbered entry, and the old one moves to Superseded with a pointer. When an Open item gets decided,
remove it from Open.
