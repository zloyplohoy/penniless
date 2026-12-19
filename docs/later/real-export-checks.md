# Checks against real exports — design (2026-12-05)

How to make sure that new exports from a bank do not break the code. This document gives direction, not a
plan. Nothing in it is part of the MVP (`mvp-roadmap.md`), and nothing in it is decided
(`architecture.md`).

## Problem

Banks change their exports over time: new columns, new row states, changed formats. Tests in `tests/` use
only synthetic fixtures, because real exports must not go into git (MVP anti-goal). So CI cannot find a
change that only a new real export shows. The owner wants to check new exports from time to time.

There are two different risks:

| Risk | Example | Check |
|---|---|---|
| A new export breaks a reader | Revolut adds a row state | read the new export without storing it (preview) |
| A code change alters the result for an older export | a fee rule changes the amounts | compare with an approved result (golden files, not chosen) |

## Current practice (already in use)

- **A failure on a real export becomes a synthetic fixture.** When a real export shows a new case, write
  the smallest synthetic row that shows the same case, in `tests/`. Then CI checks that case each time.
- **Readers fail loudly.** A reader raises `InvalidExportError` with the source, the line and the problem
  (D10). It does not skip what it does not know. The Revolut reader also checks that each balance agrees
  with the balance before it. Thus, an export that a reader cannot convert correctly almost always stops
  the read and does not give wrong transactions.

## Potential goal: preview (undecided)

Read one export through the same code as ingestion, and report what ingestion would do, but store nothing.

**Use.**
- From the CLI: check each new export before it is ingested, for example
  `penniless ingest --dry-run --source revolut <export>`. The command names are not decided.
- Later, from a UI: upload an export, see a preview report, then confirm the ingestion.

**Shape.**
- `IngestService` gets a `preview(export, account)` method next to `ingest(export, account)`. Both methods
  use one private step that reads the export and finds what to change. `preview` stops there; `ingest`
  then stores. Do not write a separate validator, because a different code path can give a preview that
  ingestion does not agree with.
- `preview` changes nothing (command–query separation). It is safe to preview the same export many times.
- Both methods return the same report type. Before deduplication (MVP step 18) the report can show the
  number of transactions, the first and last started-on dates, and the total of the amounts. After step 18
  it can also show the inserted, updated and skipped counts (D7).
- Confirming does the full work again. It does not use the numbers of the preview, because storage can
  change between preview and confirm. Idempotent ingestion (D7) makes this safe.
- The CLI and a later UI call the same service method. Only the driving adapter is different (D3).
- In a UI the export must be kept between preview and confirm. Bronze (D19, MVP steps 14–15) already keeps
  raw exports with their hash, so the upload can go to bronze, the preview can show what would change in
  silver, and confirm can build silver from bronze. This is not decided.

**On a bad export** the preview shows the `InvalidExportError` message, with its line, and stores nothing.

## Considered, not chosen: golden files

Keep real exports with an approved result for each (`x.csv` and `x.expected.json`, both in the gitignored
`data/`). A local test suite compares the current result with the approved result, and a command accepts a
change on purpose. Beancount's `beangulp` (`test` and `generate`) and the pytest plugin `syrupy` work like
this. It finds the second risk in the table above, which preview does not find. It can be added later if
reader changes start to break older exports.

## Rejected: ingest a real export into storage to test it

Until idempotent ingestion (MVP step 18), each test run adds the transactions again. Preview gives the same
information and stores nothing.

## Open questions

- Is preview a separate command or an `--dry-run` option of `ingest`?
- Is a UI upload kept in bronze, or kept in a different place, until it is confirmed?
- Does the CLI choose the reader with an option such as `--source`, or by detecting the export (MVP
  step 20)?
