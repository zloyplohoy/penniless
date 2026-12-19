# MVP roadmap — design (2026-11-22)

A list of concepts, one per step, that takes the app from hello-world to an MVP. Each step is one concept
and ends in something verifiable. The owner turns each step into a build plan with their own learning skill,
so this document contains no tasks.

## Intent

- **Why:** learn architecture by doing. Each step must give a visible "it works"
  moment.
- **MVP:** load transaction files from **Revolut** and **SEB**, store them in bronze, convert them to silver
  (deduplicated, idempotent), recognize **transfers between own accounts** (neither income nor expense),
  **categorize** them with custom categories mapped from merchant identifiers, and produce a few **gold
  views**.

## Goals, non-goals, anti-goals

- **Goals:** two parsers behind one port; idempotent ingestion; transfer matching; categories
  that the owner gives to merchants; gold SQL views shown through a CLI.
- **Non-goals:** a web UI (it comes after the MVP and is optional); PDF/OFX/receipts; planning and
  projections; ML/LLM categorization.
- **Anti-goals:** real statements committed to git; scaffolding ahead of need; making undecided
  architecture choices silently.

## Constraints

All confirmed architecture decisions apply, whatever they are when a step is built. Undecided items get
decided at the step that first needs them.

## Approaches considered

- **A. Inside out, one layer at a time:** each concept is learned on its own, but nothing runs end to end
  until late, and the model gets designed before the real files have been seen.
- **B. Walking skeleton, then widen (chosen):** one Revolut file goes end to end early; each later step adds
  one concept to something that already runs. This fits "grow on demand" and gives a verifiable result at
  every step. Cost: early code gets reshaped as it widens.
- **C. Data first:** raw SQL over the files before any architecture. Good for learning the data, but it
  delays the architecture learning. Its useful part is kept as step 0.

## Background for the transfer and categorization steps

- **Transfers:** the common practice is pair matching (opposite amounts, different own accounts, small date
  window; as in Actual Budget, Firefly III, YNAB), with description rules as a fallback. This MVP uses
  pair matching only (see step 26). Full double-entry
  (Beancount, GnuCash) is too heavy for this MVP. Matching runs across accounts, after both files are in
  silver.
- **Categorization:** the owner gives each merchant a category. A later adapter could suggest categories from
  the owner's own history (the approach of Beancount's `smart_importer`), or with a local LLM.

## Steps (each ends with its check)

### 0. Look at the data
1. Create `data/` and gitignore it. **Check:** `git status` doesn't show a statement placed there.
2. Inspect a real Revolut export and a real SEB export (columns, date format, sign convention, currency,
   CSV or Excel). **Check:** a short note of each file's columns.

### 1. Walking skeleton (Revolut, in memory)
3. Test tooling: pytest (decides test layout). **Check:** `uv run pytest` passes one trivial test.
4. Domain model: `Transaction` value object, Decimal for money. **Check:** a test builds one.
5. First Protocol: `TransactionRepository` in `ports.py`. **Check:** ty passes.
6. In-memory adapter. **Check:** an add/list round-trip test passes.
7. Parser port + Revolut parser adapter (decides pandas vs Polars vs stdlib). **Check:** a test on a
   synthetic fixture returns N transactions.
8. Ingest service with its dependencies passed in. **Check:** a test with fakes passes.
9. Composition root + CLI entry point. **Check:** `ingest revolut.csv` prints a count and a total.

### 2. Real storage
10. Add SQLite and pick a schema-creation approach (decides schema creation and migrations). **Check:** a
    database file appears in `data/`.
11. SQLite repository adapter + contract tests run against both adapters. **Check:** both pass.
12. Swap the adapter in the composition root only. **Check:** data survives between runs; `list`
    shows it.
13. First gold view (monthly in/out per account) behind a read port. **Check:** `report monthly`
    prints a table.

### 3. Bronze and idempotency
14. Source file registry (hash, name, when it was loaded). **Check:** one row per ingested file.
15. Raw bronze rows linked to their source file. **Check:** raw row count equals the file's line count.
16. Bronze → silver as a separate step you can re-run. **Check:** wipe silver, rebuild, same counts. Ingest
    the same file two times, then rebuild: the transaction count does not change.
17. Decide how dedup identifies a transaction (drafted as an architecture entry). **Check:**
    the decision is written down. Each silver transaction links to its source row in bronze.
18. Idempotent ingest. **Check:** the same file twice reports `inserted 0 / skipped N`; an export with
    overlapping dates inserts only the new rows.

### 4. Second bank
19. SEB parser adapter. **Check:** a fixture test passes. The test ingests the fixture, rebuilds silver from
    the stored rows, and gets the same transactions.
20. Choose the parser for a file + identify its account. **Check:** after ingesting both files, the report
    shows two accounts.
21. Modularity check. **Check:** the diff for SEB touches no core files.

### 5. Transfers
22. Transaction kind (income / expense / transfer). **Check:** the report splits totals by kind.
23. Decide the matching rule (date window, amount tolerance, currency conversion). **Check:** the decision
    is written down.
24. Transfer-matching service as a pure function. **Check:** unit tests pass on hand-made pairs.
25. Store transfer links and run matching after each ingest. **Check:** a real SEB→Revolut top-up shows as a
    transfer; monthly income/expense drops by that amount.
26. Dropped (2026-12-18). A transfer where only one side is loaded stays income or expense. Only a pair
    makes a transfer, and no description rule makes one. Example: the Revolut top-ups from an old card
    whose statements are not available stay income.

### 6. Categorization
27. Merchant key normalization. **Check:** variants map to one key; `merchant-keys` lists keys with
    counts.
28. Merchants and their aliases, kept by the owner apart from the data that a rebuild replaces, with export
    and import of the merchant list as a backup. **Check:** two keys aliased to one merchant show as one
    merchant with the sum of their counts; export, delete all merchants, import gives the same list.
29. A category for each merchant, from a list that the owner keeps with the CLI and that the backup
    includes. **Check:** `categories` shows the number of transactions of each category; export, delete all,
    import gives the same list.
30. A category change applies to stored transactions without a new ingest. No `recategorize` command is
    needed, because a view gives the category (decided 2026-12-19). **Check:** a test changes a category
    and an alias, and the counts of stored transactions change.
31. Gold: spend per category per month, excluding transfers. **Check:** the table prints.
32. Gold: merchants without a category, and merchant keys without a merchant, ranked by spend.
    **Check:** the table prints.

### After the MVP (optional)
FastAPI with an upload page and a table page over the same services.

## Calls made by Claude (owner may override)

- Test fixtures are synthetic; real statements never get committed.
- The UI is left out of the MVP; a CLI is the first adapter that drives the app.
- Merchants, aliases and categories are SQLite tables of owner data, backed up with export and
  import (the owner chose merchants over plain key rules on 2026-12-18).

## Left to the builder

The shape of each step: names, file layout within the "grow on demand" rule, and test details.
