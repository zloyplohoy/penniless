# Follow-ups from the test cleanup (2026-12-18)

The test cleanup in #78 found these items and left them out. This document is a list of work, not a plan.
Nothing in it is decided (`architecture.md`). Some items refer to code that #78 adds, so read them against
`main` after #78 merges.

## Code that would let more tests go

- **Share one CSV module between the two CSV readers.** `revolut_export_reader.py` and
  `seb_debit_export_reader.py` repeat `recognizes`, `rows`, `_checked_header`, `_export_row`, and the
  `_Row` helpers `error`, `cell`, `non_empty_cell`, and `decimal`. They differ only in the source name, the
  delimiter, the encoding (`utf-8` or `utf-8-sig`), and the columns. With one module, about 11 tests per
  reader become one parametrized set over both readers: header only, blank line, a column two times, cell
  count, invalid CSV, not UTF-8, extra column, cell text, the two `recognizes` cases, and the long line.
  The tests still go through the `ExportReader` port.
- **Check amounts in one place.** The limit and 0.01 checks are in three readers: `_Row.amount` in SEB
  debit, the cell check in SEB credit, and `_Row.money` in Revolut. Either share one helper, or let each
  reader turn the `ValueError` from `Transaction` into an `InvalidExportError` that names the line.
- **Share `_identity_number`.** The function is the same in all three readers.
- **Catch `StorageError` once in the CLI.** `cli.py` has 13 copies of the same `try`/`except StorageError`.
  One catch in `run()`, with a table from command to action text, removes about 50 lines. The parametrized
  storage-error test in `test_cli.py` stays as it is.
- **Count export rows without reading them.** `_exports` in `cli.py` reads every row of every export to
  count the rows. A row count from the port removes that read and `UnreadableRowsRepository` in the tests.

## Decisions for the owner

- **`ValueError` in the CLI.** `cli.py` catches `ValueError` around four service calls and prints it as a
  usage error with exit code 2. D10 says that driving adapters catch only error types that the core
  defines. A `ValueError` from a bug in a service would print as a usage error. A core-defined error type
  for invalid input would remove that risk.
- **Type checks in the domain.** `domain.py` checks the type of most fields at run time. `uv check`
  already proves those types at each call site in `src`, and only `test_domain.py` triggers the checks.
  Removing them would let about 17 `*_rejects_wrong_kinds` cases go. The `started_on` check must stay,
  because a `datetime` is also a `date`. D9 shows a type check as its example, so this is a change of
  direction, not a cleanup.
- **The time zone in the Revolut reader.** `_Row.started_at` gives each time the Stockholm time zone. No
  code reads the zone. The call exists so that ruff rule DTZ007 passes.
- **`test_code_words.py` as a recipe.** The test could be a `git grep` recipe in `just check`, next to
  `no-suppressions`.

## Rules with an indirect guard

- **Card totals in SEB credit.** No test has a wrong total on the second card only. A mutation that skips
  the check for each card after the first passes the tests. The Summa check still rejects such a file, but
  at another line.
- **Two rows on one line.** `UNIQUE (export_id, line)` is guarded only by the migration-hash test. No reader
  can give two rows on one line.
- **An `OSError` during a merchant import.** The CLI has a test that an `OSError` after the open is not
  caught for `ingest`, but not for `import-merchants`.
