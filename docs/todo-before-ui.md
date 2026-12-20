# To do before the UI

Work to finish before the first UI screen, in the order to do it. Work that can wait is in
[todo-later.md](todo-later.md).

Nothing here is decided. If an item changes a decided entry in [architecture.md](architecture.md), show the owner
a replacement entry and get a yes before you write code. Read
[Rules for every item](todo-later.md#rules-for-every-item) first. Delete an item when it is done. Delete this
document when it is empty.

## 1. Start the migrations again, and drop `merchant_key`

**What.** Replace all migrations with one that creates the current tables. Delete the `merchant_key` stand-in from
`open_database`.

**Why.** The old migrations build and drop tables, views and columns that no code uses now. Only migration 12 still
needs a `merchant_key` function, which nothing else uses.

**Ask the owner first.** A database on an older version cannot be opened after this change.

**Details.**

- Do this before `data/penniless.sqlite` holds real data. If the file exists, stop and ask. The exports can be ingested
  again, and `export-merchants` keeps the merchants and categories.
- Make sure that a database from before the change is rejected with a clear error. `migrate` compares only version
  numbers, so an old database at version 1 would look current.
- Delete the tests that open a database on an old migration, and store the hash of the new migration.
- Do not do [later item 5](todo-later.md#5-use-migrations-only-for-data-that-cannot-be-made-again) at the same time.
  It needs a new signal that a rebuild is necessary, and it saves less when there is only one
  migration. Update its count of migrations.
- Delete the rule about `merchant_key` in [todo-later.md](todo-later.md#rules-for-every-item).

**Done when.** A new database has the same tables as before, and `merchant_key` is in no file.

## 2. Make overlapping changes to the exports safe

**What.** Make `ingest`, `rebuild`, `move_export` and `remove_export` read the stored exports and replace the
transactions under one write lock.

**Why.** With a web UI, two requests can run at the same time, for example two quick uploads. Today the second
request can delete the transactions of the first one. In a forced overlap of two ingests, both exports were stored,
but all 6 transactions of the first one to finish were missing until the next rebuild. No error was raised.

**Details.**

- The cause is in `IngestService`. Each method reads the exports with `list_exports`, makes all transactions, and
  then calls a repository method that opens its own database transaction. A different connection can store an
  export between the read and the write.
- `database_transaction` in `sqlite_storage/database.py` uses `BEGIN`, which takes no lock until the first
  write. Use `BEGIN IMMEDIATE` before the first read.
- The service decides what belongs together, so the port must let it say so. One possible shape is a context manager
  on `TransactionRepository` that the service opens around the read and the write. The write methods now open their
  own database transaction, and SQLite does not allow one inside another.
- `merchant_list` in `merchant_repository.py` uses `database_transaction` only to read. It must not take the write
  lock, so reads and writes need different ways to begin.
- `add_alias`, `remove_alias` and `set_category` also use `database_transaction`. The first and the last read before
  they write, so two overlapping edits can probably fail at once with a lock error and not wait. This comes from
  reading the code. Test it.
- `sqlite3` waits 5 seconds for a lock by default. After that, `storage_failures` raises `StorageError`, which is
  the correct result.
- A report reads the transactions, the transfer pairs and the merchant list separately, so it can show a mixed state
  one time. It stores nothing wrong. Leave it.

**Done when.** A test with two connections to one database file starts a second ingest between the read and the write
of the first. Afterward, each export that was stored has its transactions, and `rebuild` changes nothing. Tests
cover the other three methods too.

## 3. Give invalid input an error type of its own

**What.** Raise an error that the core defines when the owner gives invalid input, and catch only that error in the
CLI.

**Why.** `cli.py` catches `ValueError` in three places and reports it as a mistake of the owner. A `ValueError` from a
bug in a service looks the same. D10 lets a driving adapter catch only errors that the core defines. The web adapter
would copy the problem and show bugs as invalid input.

**Details.**

- The three places are `_add_account`, `_alias` and `_add_category`.
- The invalid values are a name that `Account`, `Merchant` or `Category` rejects, and a blank alias.
- Convert the error in the service, and only around the step that checks the input of the owner. If the domain types
  raised the new error, invalid stored data would also look like a mistake of the owner.
- The domain types keep `ValueError` and their message pattern.

**Done when.** The messages and the exit code 2 are the same as before, and a test shows that the CLI does not catch
a `ValueError` from a bug in a service.
