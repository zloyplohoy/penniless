# Refactoring after the MVP: brief (2026-12-19)

Context for an AI agent that refactors Penniless. It comes from a design review of commit `6f1544b`.

**Status: proposed.** Some steps contradict decided entries in `docs/architecture.md`. Each such step names the
entry. Before you build the step, show the owner a replacement entry and get a yes. Until then, the current
entry is the rule. All example values below are made up.

## Goal

Make the numbers correct, and correctable by the owner, then make the code cheaper to change. The main idea:
**store what cannot be made again (export files, accounts, owner data), and derive everything else in one
way, with pure functions in the core.**

## How to work

- Read `CLAUDE.md`, `docs/architecture.md`, `docs/glossary.md` and `docs/data-sources.md` first.
- Build one step at a time, in order, each on its own branch. Stop after each step so the owner can review.
- Start each step with the test that shows the problem. Run it, see it fail, then fix it in the same branch.
- `just check`, `just test` and `just coverage` must pass before a step is done. Suppression comments are banned.
- Remove the code, tests and docs that a step makes obsolete, in the same step. Keep no compatibility layer.
- Update the glossary when a step adds or removes a term.
- Where a step lists a question for the owner, ask it before you write code.
- Code in this document is a sketch. Names and file layout are yours to choose.

### Things that will trip you up

- **Applied migrations are frozen.** Never edit an entry of `MIGRATIONS`. Add one at the end, and add its hash to
  `tests/test_sqlite_migrations.py`.
- **Migration 12 calls the SQL function `merchant_key`.** `open_database` must keep registering it, even when no
  other SQL uses it.
- **Check the owner's database before you write a migration that deletes data.** `data/penniless.sqlite` had no
  exports, transactions or accounts on 2026-12-19. Count its rows again, read-only. If it has any, stop and
  ask.
- **`data/` holds real financial data.** Never commit it, quote it or write to it. To check against it, copy the
  exports to a temporary folder, use a temporary database, and print only counts.
- **The import rules in `pyproject.toml` are checked.** Adapters must not import each other, and only
  `sqlite_storage` may import `sqlite3`.

### Check against the real exports

After each step, load a copy of the exports into a new temporary database. On 2026-12-19 the 8 exports gave:

| Count | Value |
|---|---|
| Transactions | 1,256 |
| Transfer pairs | 31 |
| Rows in `report monthly` | 25 |
| Transactions with the kind income | 48 |

Save the output of `report monthly` before step 1, in the temporary folder. It must stay identical through every
step, because the temporary database has no categories and no corrections. If the owner has
added exports since, measure again before you start.

## Keep these

Do not change them as a side effect:

- Ports and adapters (D3), errors defined by the core (D10), one money convention (D11), SQLite (D13).
- The export reader makes the identity key (D14). Repeated transactions in the 8 exports were all recognized.
- The transfer matching rule (D16). A search for pairs 1 to 4 days apart found none that it missed.
- No transaction stores its kind, merchant or category (the principle of D17, D18 and D22).
- **Merchants, aliases and categories stay in SQLite tables, with a JSON backup.** The owner rejected moving them
  to a file that is edited by hand. Do not propose it again.
- Readers reject what they do not know, and check balances and totals.
- Tests use SQLite in memory. The in-memory repository was deleted on purpose.

## Target

```
STORED    exports (file bytes)    accounts    merchants, aliases, categories    corrections
              |                      |                       |                      |
              v                      |                       |                      |
DERIVED   reader.read() -> transactions -> match_transfers   |                      |
              |                                              |                      |
              v                                              v                      v
CORE      Ledger: kind, merchant and category of each transaction -> reports (pure functions)
```

The kind of a transaction, first match wins:

1. The kind of the category in the owner's correction (step 7).
2. Transfer, if a transfer pair names the transaction.
3. The kind of the category of its merchant (step 5).
4. The sign of the amount: income if zero or more, else expense.

## Steps

### 1. Build transactions in one way (done)

**Problem.** `ingest` updates stored transactions one by one, so the export loaded last wins. `rebuild` replaces
all of them in the order of first ingestion. The two disagree, which breaks D7:

```
ingest(old)  ingest(new)  ingest(old)   -> description from old
rebuild()                               -> description from new
```

With three overlapping exports on one account, 2 of the 27 sequences of three ingests differ after a rebuild.
Also, transactions and transfer links are stored in two database transactions, so a crash between them leaves
transfers counted as income or expense.

**Change.** `ingest` and `rebuild` share one function that makes all transactions and transfer pairs from all
exports. Store the new export, the transactions and the pairs in one database transaction. Ingesting a known
export changes nothing. `rebuild` stays as a command.

**Details.**
- Convert everything before storing anything, so a bad export still stores nothing.
- If two exports give the same transaction, the one later in the register wins.
- Keep the report of `ingest`. Find inserted and updated by comparing the transactions before and after, by
  account and identity key. The other transactions of the export are skipped.
- A full rebuild of the real exports took about 35 ms, so the extra work does not matter.

**Done when.**
- A test runs every sequence of three ingests over an old, a newer and an overlapping export. After each
  sequence, `rebuild` changes no transaction and no transfer pair.
- A test makes storing the transfer pairs fail, and finds no part of that ingest in the database.
- No code updates a single stored transaction.

**Architecture.** D7 keeps its meaning. Its "changed rows are updated" may need new words.

### 2. Store the export file, not its rows (done)

Done before step 1, as the owner asked. `exports` no longer prints a row count, and D19 replaced D5. The
migration rejects a database that has exports, because nobody stored their bytes.

**Problem.** `export_rows` holds cells that the reader has already decoded, split and converted to text. A bug in
that part survives a rebuild. The original file is not kept.

**Change.** Store the bytes of each export in `exports`. Drop `export_rows`, `ExportRow`, `list_rows` and the
separate `rows` step of the port:

```python
class ExportReader(Protocol):
    @property
    def source(self) -> str: ...
    def recognizes(self, content: bytes) -> bool: ...
    def read(
        self, content: bytes, export: IngestedExport
    ) -> tuple[Transaction, ...]: ...
```

**Details.**
- Keep `SourceRow` (sha256 and line). Store it as the export and a line number, without `export_row_id`.
- Errors must still name the source, the problem and the line.
- `exports` prints a row count today. **Ask the owner:** show the number of transactions, or drop the column?

**Done when.** A rebuild works from the stored bytes alone, and a test with a changed reader shows that its fix
reaches an export that was already ingested.

**Architecture.** Replaced D5 with D19: bronze is the export file as received.

### 3. Link accounts to sources, and let the owner undo (done)

Each account has an `AccountType`, which took the place of the source, so `recognizes` and the stored source are
gone (D20). `move-export` moves an export only between accounts of one type, because the reader of a different
type rejects it.

**Problem.** An account is only a name. An SEB export can be stored under a Revolut account. If the owner ingests a
file under the wrong account and then under the right one, both get its transactions, and the next rebuild
deletes the right copy. No command removes or moves an export.

**Change.**
- An account has a name and a source: `add-account NAME --source SOURCE`.
- An export belongs to exactly one account, through a foreign key.
- `ingest` refuses an export whose source is not the source of the account.
- `ingest` refuses a known export under a different account, and names the account that has it.
- New commands: `move-export SHA256 ACCOUNT` and `remove-export SHA256`. Both accept a unique start of the hash,
  as `exports` prints it, and derive everything again.

**Done when.** Tests cover both refusals, an unknown and an ambiguous hash, and that moving an export gives the
same result as ingesting it under the right account from the start.

**Architecture.** D20.

### 4. Move the rules from SQL views into the core (done)

**Problem.** The rules for kind, merchant, category and totals live in views inside migrations. Another storage
adapter would have to repeat them, and changing one means writing the whole view again. `monthly_totals` exists
three times in the migrations.

**Change.** Pure functions in the core calculate them. Storage only saves and loads. Drop the views and the
`merchant_key` column.

```python
ledger = Ledger(transactions, pairs, merchant_list)
monthly_totals(ledger)
category_totals(ledger)
uncategorized_totals(ledger)
```

The counts of `merchants`, `categories` and `merchant-keys` move too. `ReportQueries` then has no purpose, so
delete it. `ReportService` loads the ledger and calls these functions.

**Details.**
- Keep the sort order of every report. Two of them rely on SQL: NULL categories come last in their month, and
  `uncategorized_totals` sorts names with `COLLATE NOCASE`, which folds ASCII letters only.
- Move the cases of `test_sqlite_report_queries.py` to tests without a database. Do not lose a case.
- A prototype of `monthly_totals` in Python gave the same 25 rows as the view, in about 2.4 ms.

**Done when.** No view is left in the schema, and every report prints the same text as before for the same data.

**Architecture.** D21 replaced D19. D15, D17 and D18 name the ledger in place of the SQL views.

### 5. Give each category a kind (done)

Two choices of the owner differ from the text below. There is no default kind: `add-category` requires `--kind`,
because each default is wrong for some categories. A backup file of version 2 is rejected, because its categories
have no kind. `set-kind` changes the kind of a category.

**Problem.** A refund counts as income, and so does a top-up whose other side was never ingested. In the real
exports, 31 of the 48 income transactions are such top-ups, and 7 more look like refunds.

**Change.** A category has a kind: income, expense or transfer. Apply the order under [Target](#target).

**Details.**
- The sign still decides for a transaction without a category.
- A refund from a shop in an expense category makes the expense smaller. Income of that category stays 0.
- The category report leaves out every transaction of the kind transfer, as it does today.
- The 31 top-ups share one merchant key. One merchant in a category of the kind transfer corrects them all.
- The backup file gets a new version with the kind. Versions 1 and 2 must still import.
- **Ask the owner:** which kind does a category get from an old backup, and when `add-category` gets no `--kind`?
  Recommended: expense.

**Done when.** Tests cover a refund in an expense category, an unpaired top-up in a transfer category, a paired
transaction in an expense category (it stays a transfer), and the import of each older version.

**Architecture.** D22 replaced D15. Roadmap step 26 is affected: a transfer with one side can now be marked by its category.

### 6. Store the alias as the owner typed it

**Problem.** An alias is stored as a merchant key, the output of a rule in the code. When the rule changes, the
stored key no longer matches. In a test with a changed rule, the merchant lost its transactions,
`export-merchants` crashed with an uncaught `ValueError`, and an older backup could not be imported.

**Change.** Store the text. Make the merchant key from it when the list is loaded.

**Details.**
- A merchant key still has at most one merchant. Adding a text whose key another merchant has moves that key, as
  today: remove every text of the other merchant with the same key.
- `unalias` removes every text with the key of the given text.
- Aliases in older backups are merchant keys. They are valid texts, so import them as they are.
- After a rule change, two merchants can get the same key. Name both merchants in a core-defined error. The owner
  must still be able to run `unalias` and `export-merchants`.

**Done when.** A test changes the rule and shows that the merchant keeps its transactions, and that export and
import still work.

**Architecture.** Changes "each alias a merchant key" in D17.

### 7. Let the owner correct one transaction

**Problem.** One category applies to every transaction of a merchant, and the owner cannot undo a wrong transfer
pair or name a missed one.

**Change.** A correction names one transaction, by account and identity key, and gives it a category and an optional
note. It wins over the transfer pair and the merchant.

**Details.**
- Corrections are owner data. A rebuild does not change them, and the backup file includes them (a new version).
- If a key rule changes, a correction can lose its transaction. Keep it, and list it for the owner. Never delete
  it silently.
- When `move-export` moves a transaction, its correction moves with it.
- If a correction makes one side of a pair not a transfer, **ask the owner** what happens to the other side.
  Recommended: it loses the pair too, and gets its kind from its own category or sign.
- **Ask the owner** how the command line names a transaction, because `list` prints no identifier today.

**Done when.** Tests cover the order of precedence, a rebuild, a correction without its transaction, and a backup
round trip.

**Architecture.** Adds an exception to D16, D17 and D18.

### 8. Write migrations only for data that cannot be made again

**Problem.** Of the 15 migrations, 8 touch only derived tables or views. They are frozen and hashed all the same.

**Change.** Version only exports, accounts and owner data. One script that can be edited freely defines the
transactions and transfers tables. When the script changes, drop these tables, create them again and rebuild.

**Details.** Add a migration that drops the old derived tables. Leave the old migrations as they are. The storage
adapter cannot rebuild by itself, because the core derives the transactions. It must report that a rebuild is
needed, and the composition root runs it.

**Done when.** A test opens a database with an older derived script and finds the same transactions after it opens.

**Architecture.** Narrows D12.

### 9. Remove the services that only forward calls

**Problem.** Every method of `ListService` returns the result of one port call. The same contract is written on the
port, the adapter and the service.

**Change.** The command line calls the port for plain reads. Keep a service where there is something to decide. Write
the contract once, on the port. Adapters inherit from the Protocol and mark methods with `@override`, which ruff
accepts without a docstring. An adapter documents only what differs.

**Done when.** No service method only returns a port call, and no port contract is repeated in an adapter.

**Architecture.** None. D3 does not require a service for each read.

### 10. Let the export readers share code

**Problem.** The two CSV readers repeat the header and row code. All three repeat the amount check and
`_identity_number`. A shared module next to the readers breaks the rule "Adapters do not import other adapters".

**Change.** Move the readers into one package, `adapters/driven/export_readers/`, with shared modules for CSV and
money. The current import rules pass with this layout, because they treat the package as one adapter. Add a rule
that the readers do not import each other.

**Done when.** The identity keys of all transactions are the same as before, and the tests that repeat for each CSV
reader are one parametrized set.

**Architecture.** None. This step depends only on step 2.

## Tests

- Test each promise of `architecture.md` over many sequences of events, through the services. Step 1 is the model.
- Two more promises to test: the amounts of each transfer pair add up to zero, and the monthly report adds up to the
  sum of all transactions.
- Prefer one test at the service or command line over the same behavior tested in three layers.
- 100% branch coverage stays as the minimum. It does not prove that a behavior is correct: all 591 tests passed with
  the problems in steps 1, 3 and 6 present.

## Not part of this work

- A web screen, alias suggestions, PDF or OFX, multi-currency, and who made a purchase.
- A different database, an ORM or a migration tool.
- Two small problems, to fix only if the owner asks: `penniless --help` creates a database in the current folder,
  and the database path depends on the current folder.
- The other items in `docs/later/test-cleanup-todo.md`.
