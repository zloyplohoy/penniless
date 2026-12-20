# To do before the UI

Work to finish before the first UI screen, in the order to do it. Work that can wait is in
[todo-later.md](todo-later.md).

Nothing here is decided. If an item changes a decided entry in [architecture.md](architecture.md), show the owner
a replacement entry and get a yes before you write code. Read
[Rules for every item](todo-later.md#rules-for-every-item) first. Delete an item when it is done. Delete this
document when it is empty.

## 1. Make overlapping changes to the exports safe

**What.** Make `ingest`, `rebuild`, `move_export` and `remove_export` read the stored exports and replace the
transactions under one write lock.

**Why.** With a web UI, two requests can run at the same time, for example two quick uploads. Today the second
request can delete the transactions of the first one. In a forced overlap of two ingests, both exports were stored,
but all 6 transactions of the first one to finish were missing until the next rebuild. No error was raised. This
breaks D7.

**Details.**

- The cause is in `IngestService`. Each method reads the exports with `list_exports`, makes all transactions, and
  then calls a repository method that opens its own database transaction. A different connection can store an
  export between the read and the write.
- `database_transaction` in `sqlite_storage/database.py` uses `BEGIN`, which takes no lock until the first
  write. Use `BEGIN IMMEDIATE` before the first read.
- The service decides what belongs together, so the port must let it say so. One possible shape is a context manager
  on `TransactionRepository` that the service opens around the read and the write. The write methods now open their
  own database transaction, and SQLite does not allow one inside another.
- `sqlite3` waits 5 seconds for a lock by default. After that, `storage_failures` raises `StorageError`, which is
  the correct result.
- A report reads the transactions, the transfer pairs and the merchant list separately, so it can show a mixed state
  one time. It stores nothing wrong. Leave it.

**Done when.** A test with two connections to one database file starts a second ingest between the read and the write
of the first. Afterward, each export that was stored has its transactions, and `rebuild` changes nothing. Tests
cover the other three methods too.

## 2. Give invalid input an error type of its own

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
- The domain types keep `ValueError` and the message pattern of D9.

**Done when.** The messages and the exit code 2 are the same as before, and a test shows that the CLI does not catch
a `ValueError` from a bug in a service.

## 3. Delete `ListService`

**What.** Delete `ListService`, and let the `list`, `accounts` and `exports` commands call `TransactionRepository`.

**Why.** Each of its three methods only returns the result of one port call. The web adapter would become a second
caller of a class that decides nothing.

**Details.**

- The import rules already let a driving adapter import `penniless.ports`. D3 does not require a service for each
  read.
- Give `cli.run` the repository in place of the service. Update `main.py` and `tests/cli_runner.py`.
- The other methods that only forward a call are a
  [later item](todo-later.md#4-remove-the-other-methods-and-docs-that-only-repeat-the-port).

**Done when.** `list_service.py` is gone, and the three commands print the same text as before.

## 4. Build the services in one place for both adapters

**What.** Move the code that builds the repositories and the services out of `main()` into a function in `main.py`
that takes an open connection.

**Why.** `main()` builds everything for one command and then closes the database. The web app needs the same services
for each request. Without a shared function, the two lists of adapters can become different.

**Details.**

- `main.py` stays the only module that builds concrete adapters.
- In the web app, open one connection for each request, and use it in one thread only. A read from a second thread
  raised `sqlite3.ProgrammingError`. FastAPI can run a sync dependency and its route in different threads, so test
  this with the framework.
- `open_database` also applies migrations. Decide whether each request does that check, or only the start of the app.
- `DATABASE_PATH` is relative to the current folder. A web server that starts in a different folder would create a new
  empty database without a warning. Decide the path when you add the start command.

**Done when.** `main()` uses the function, and the CLI behaves as before. Add the web part with the first screen (D4).
