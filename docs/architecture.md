# Architecture

Architectural decisions that the owner has **confirmed**. Anything not listed under
*Decided* is not a rule. Goals and ideas live in [direction.md](direction.md).

## Decided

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
  identified stays Open.

### D8 — One money convention in the core  (2026-11-22)
- **Why:** every source has its own sign rule, date meanings and number format. Comparing across sources
  (totals, transfers between own accounts) only works if the core sees a single convention.
- **Means:** an amount is the change to the balance of the account it belongs to: negative = money out,
  fees included, exact decimal (never a float). A transaction's date is when it was made, not when the bank
  posted it. All amounts are in one home currency (SEK); input in any other currency is rejected until
  multi-currency support is decided. Adapters translate each source into this convention; the core never
  sees source-specific rules.

### D9 — Error message pattern for invalid values  (2026-11-24)
- **Why:** parser authors read these messages, and tests match on them. A consistent shape makes a bad
  row traceable to its field without a debugger.
- **Means:** a message names the field first, then states the rule as a requirement, then shows what was
  received. Exceptions follow the stdlib: `TypeError` for a wrong kind of value (shows the received type's
  `__name__`, not the value), `ValueError` for the right kind with bad content (shows the value with `!r`).
  Missing, empty and wrong values get separate messages, because they point to different bugs.
  ```python
  # wrong kind -> TypeError, show the received type's name
  if type(self.started_on) is not date:
      raise TypeError(f"started_on must be a date, got {type(self.started_on).__name__}")
  # right kind, bad content -> ValueError, show the value with !r
  if not self.amount.is_finite():
      raise ValueError(f"amount must be finite, got {self.amount!r}")
  if not self.account.strip():
      raise ValueError(f"account must not be blank, got {self.account!r}")
  # missing and empty are separate messages
  if value is None:
      raise ValueError("account must not be None")
  ```

### D10 — Ports raise only errors that the core defines  (2026-12-02)
- **Why:** a caller must not depend on the exceptions of an adapter's libraries. When an adapter is
  replaced, the errors that callers catch must stay the same.
- **Means:** the core defines the error types that a port can raise, next to the port. An adapter
  converts each expected failure into one of these types with `raise ... from err`. Driving adapters
  catch only these types. Other exceptions are bugs and are not caught.

### D11 — CI runs the tests once, under coverage, with a 100% gate  (2026-12-06)
- **Why:** coverage measures the tests; it does not replace them. One run gives both results, so a second,
  plain test run in CI adds time and no information. A gate stops coverage from dropping silently, and a
  report that nobody must act on changes nothing.
- **Means:** `just test` always runs the tests under coverage, with branches. `just coverage` reports
  on the last run and gives its flags to `coverage report`; `fail_under = 100` makes it fail below 100%.
  CI runs `just test`, then writes the report to the job summary; no external coverage service. When code
  cannot be reached, change the code; do not exclude it.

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
- Categorizer approach: rules in code vs YAML vs something smarter later.
- Schema creation and migrations.
- PDF and OFX parsing approach.
- Charts library.
- Test layout and tooling.
