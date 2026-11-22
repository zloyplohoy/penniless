# Architecture

Architectural decisions for Penniless that the owner has **confirmed**. Anything not listed under
*Decided* is not a rule. Goals and ideas live in [direction.md](direction.md); how entries get added is in
`CLAUDE.md` ("Recording decisions").

## Decided

### D1 — Python 3.14, uv, Ruff, ty  (2026-11-22)
- **Why:** modern Python; one fast Astral toolchain for env, deps, lint, format and type checking.
- **Means:** `requires-python >= 3.14`; add deps with `uv add`; lint/format with Ruff; type-check with ty.

### D2 — DuckDB for storage  (2026-11-22)
- **Why:** embedded, zero-ops, built for analytical queries over a local file.
- **Means:** one local database file under `data/`, which must be gitignored (it holds real financial data);
  accessed only from a storage adapter.

### D3 — Hexagonal architecture (ports and adapters)  (2026-11-22)
- **Why:** learning goal, and cheap swaps of parsers, storage, categorizer and UI.
- **Means:** core (domain + services) depends only on interfaces (`typing.Protocol`); core never imports
  adapters or UI; a single composition root is the only place that builds concrete adapters.

### D4 — Structure grows on demand  (2026-11-22)
- **Why:** empty packages teach nothing; a split made for a reason does.
- **Means:** a package or file appears with the first code that needs it. Interfaces start in one
  `ports.py` and split when it gets crowded. No predefined repo tree.

### D5 — Medallion data layout, gold as views  (2026-11-22)
- **Why:** reprocess raw data after parser or rule fixes without re-uploading; trace every transaction to
  its source file; a clear step where deduplication happens.
- **Means:** **bronze** = parsed rows exactly as read, plus source-file tracking. **silver** = typed,
  deduplicated transactions that services work with. **gold** = plain SQL views over silver, added when a
  screen needs one; no materialized gold tables unless a view gets slow or a frozen snapshot is needed.

### D7 — Reloading reconciles, not only skips  (2026-11-22)
- **Why:** exports overlap and change over time: pending rows complete, Revolut rewrites merchant names,
  and SEB adds purchases late as they post (see [data-sources.md](data-sources.md)). A reload that only
  skips rows it has seen keeps stale data and can create duplicates.
- **Means:** any file can be reloaded at any time and ends in the same correct state. Rows are identified
  only by fields that stay the same across exports of that source (see `data-sources.md`). Changed rows are
  updated rather than skipped, and ingestion reports inserted/updated/skipped counts. Rows from an earlier
  export that are missing from a later one are left in place, never deleted. *How* exactly a transaction is
  identified stays Open. *Supersedes D6.*

## Leaning

- **UI: FastAPI + Jinja2 + HTMX.** HTTP routes that only map requests to service calls keep the UI a thin
  adapter and teach the boundary best; partials fit upload-then-show-counts and inline recategorizing.
  Charts need a small JS lib or server-rendered Plotly (~10 lines).
  Considered: *Streamlit* (fastest for charts, but its rerun model and one-line SQL/pandas in pages pull
  logic into the UI; its editable table is hard to test); *NiceGUI* (FastAPI-based, event-driven, the
  strongest no-JS alternative). Decide when the UI is first built. A throwaway Streamlit viewer over the
  same services is fine for early data checks.

## Open

- How deduplication identifies a transaction: content hash vs natural key (account + date + amount + normalized description).
- pandas vs Polars (or neither) for parsing and cleaning.
- Categorizer approach: rules in code vs YAML vs something smarter later.
- Schema creation and migrations.
- PDF and OFX parsing approach.
- Charts library.
- Test layout and tooling.

## Superseded

When a decided entry changes, the new entry gets a new number and the old one moves here with a pointer to
its replacement.

### D6 — Ingestion is idempotent  (2026-11-22) → superseded by D7
- **Why:** re-uploading a statement must be safe; duplicates silently corrupt totals.
- **Means:** ingesting the same file again inserts no new transactions; ingestion reports inserted/skipped
  counts. *How* a transaction is identified stays Open.
