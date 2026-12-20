# To do later

The work before the UI is done. Start the UI with item 1, together with item 11.

Nothing here is decided. If an item changes a decided entry in [architecture.md](architecture.md), show the owner
a replacement entry and get a yes before you write code. Items 1 to 3 and 11 to 13 belong to the UI. The others are
independent of each other, unless an item says so. Delete an item when it is done.

## Rules for every item

- Do one item at a time, on its own branch, and stop after it so that the owner can review.
- Start with a test that shows the problem. See it fail, then fix it.
- Remove the code, tests and docs that the item makes obsolete. Keep no compatibility layer.
- If an item has a question for the owner, ask it before you write code.
- **Real data stays out of git.** `data/` holds real exports. Never commit, quote or change them. When a real export
  shows a new case, write the smallest synthetic row with that case in `tests/`.
- **Check against the real exports** when an item touches readers, storage or the ledger. Copy them to a temporary
  folder, use a temporary database, and print only counts. On 2026-12-19, the 8 exports gave 1,256 transactions,
  31 transfer pairs and 25 rows in `report monthly`. Measure again before you start, because the owner can add
  exports.
- **Before a migration that deletes data,** count the rows in `data/penniless.sqlite`, read-only. If it has data, stop
  and ask. On 2026-12-20 the file did not exist.

Do not propose these again:

- Merchants, aliases and categories in a file that is edited by hand. The owner rejected it. They stay in SQLite, with
  a JSON backup.
- An in-memory repository for tests. It was deleted on purpose. Tests use SQLite in memory.
- A wider date window for transfer pairs. A search 1 to 4 days apart found no pair that the same-day rule missed. From 5
  days, it paired an unrelated incoming Swish with a restaurant purchase. A wrong pair hides a real income or expense,
  so a missed pair is the safer error.

## 1. Show transactions with their kind, merchant and category

**What.** Add a report method that returns the ledger entries, and show them as the transaction list of the UI.

**Why.** No service returns these facts for each transaction. `list` prints only the date, the account, the amount and
the description. The owner needs them to find a wrong category.

**Details.**

- `Ledger.entries` already holds a `LedgerEntry` for each transaction. `ReportService` builds the ledger but returns
  only totals and counts.
- Do not calculate a kind or a category in the web adapter. Every report reads them from the ledger (D22, D24).
- A transaction is named by its account and its identity key (D14). Item 2 needs both in the page.

**Done when.** The list shows the same kinds that `report monthly` sums.

## 2. Let the owner correct one transaction

**What.** Store a correction that gives one transaction a category and an optional note. It wins over the transfer pair
and the merchant.

**Why.** A category applies to every transaction of a merchant. The owner cannot change only one of them, undo a wrong
transfer pair or mark a missed one. Build it after item 1, because a click on a row names the transaction. `list`
prints no identifier that a command could use.

**Needs a decision.** This adds an exception to D22, D23 and D24. The order of the kind becomes: the category of
the correction, the transfer pair, the category of the merchant, the sign.

**Questions for the owner.**

- If a correction makes one side of a pair not a transfer, what happens to the other side? Recommended: it loses the
  pair too, and gets its kind from its own category or sign.
- Does the CLI need this command too, and how does it name the transaction?

**Details.**

- A correction names the transaction by account and identity key.
- Corrections are owner data. A rebuild does not change them. The backup file includes them, in a new version.
- If the key rules of a reader change, a correction can lose its transaction. Keep it and show it to the owner. Never
  delete it silently.
- When `move-export` moves a transaction to a different account, its correction moves too.

**Done when.** Tests cover the order of the kind, a rebuild, a moved export, a correction without its transaction, and
export and import of the backup.

## 3. Suggest a merchant for an automatic merchant

**What.** Add a screen that lists the automatic merchants, suggests a merchant of the owner for each one, and adds an
alias when the owner accepts.

**Why.** The app never groups descriptions (D23), so a new spelling of a known merchant starts as an automatic merchant.
The real exports had 328 descriptions on 2026-12-20, and it takes long to group them by hand.

**Details.**

- The owner confirms every alias. Accepting a suggestion without the owner would change D23.
- Start without suggestions. `uncategorized_totals` already ranks the merchants without a category by spend and leaves
  out transfers.
- Each row shows the name, the account, the count, the sum, and up to three suggestions with a short reason. The actions
  are accept, choose a different merchant, make a new merchant, and dismiss.
- A merchant page lists and removes aliases. It can also rename a merchant and merge two merchants.
- Dismissed descriptions are new owner data. A rebuild does not change them. Decide whether the backup file includes
  them.
- Put the matching behind a driven port, so that techniques can be compared:
  `suggest(descriptions, merchants) -> tuple[Suggestion(description, merchant, score, reason), ...]`.
- Try shared words first, with less weight for words that occur in many unrelated descriptions. Grouping by first word
  gave 32 groups on 2026-12-18, and about 25 were right by eye. The wrong ones came from payment processor prefixes,
  transfers next to a merchant of the same name, and descriptions that do not start with the merchant.
- Other techniques are fuzzy text (for example `rapidfuzz`), a classifier trained on the aliases of the owner, a local
  LLM, and an offline brand list. Add one only if it measures better.
- Measure before you show a score. Hide one alias, ask the matcher, and record whether the right merchant comes first.
  Repeat for all aliases.
- Matching runs on the machine of the owner. Use no cloud LLM and no commercial enrichment API unless the owner decides
  that separately.

**Questions for the owner.**

- Does a dismissed description come back when its spend grows?
- Should a suggestion also offer a new merchant when no known one fits?

**Done when.** Accepting a suggestion adds the alias and updates its row, and the measurement can be run again.

## 4. Remove the methods and docs that only repeat the port

**What.** Remove the service methods that only forward a port call, and write each contract once, on the port.

**Why.** The same contract is written on the port, the service and the adapter. Each change must be made three times.

**Details.**

- In `MerchantService`, the methods `delete_merchant`, `delete_category`, `remove_alias` and `set_category_kind` only
  forward. `set_category` also checks the name of the merchant, so it stays.
- Without them, a driving adapter calls `MerchantRepository` for some changes and the service for others. Ask the owner
  whether that is clearer before you do this part.
- Let the adapters inherit from the Protocol and mark the methods with `@override`. Ruff then needs no docstring there.
  An adapter documents only what is different.

**Done when.** No adapter repeats the contract of its port.

## 5. Use migrations only for data that cannot be made again

**What.** Keep versioned migrations for exports, accounts and owner data. Define the tables `transactions` and
`transfers` in one script that can be edited.

**Why.** A rebuild makes these two tables again, but each change to them still needs a frozen migration with a hash. Of
the 20 migrations before the list started again on 2026-12-20, 9 touched only derived tables or views.

**Details.**

- When the script changes, drop the two tables, create them again and rebuild.
- The storage adapter cannot rebuild, because the core makes the transactions. It reports that a rebuild is needed, and
  the composition root runs it.
- Add a migration that drops the old derived tables. Do not edit the existing migrations.

**Done when.** A test opens a database with an older script and finds the same transactions after it opens.

## 6. Share code between the export readers

**What.** Move the three readers into one package, `adapters/driven/export_readers/`, with shared modules for CSV and
for amounts.

**Why.** The two CSV readers repeat the code for the header, the rows and the cells. All three readers repeat the check
of amounts and `_identity_number`. A fix in one can be missed in the others.

**Details.**

- The CSV readers repeat `_rows`, `_checked_header`, `_row`, and the `_Row` methods `error`, `cell`, `non_empty_cell`
  and `decimal`. They differ in the account type, the delimiter, the encoding (`utf-8` or `utf-8-sig`) and the columns.
- The amount checks are `_Row.money` in Revolut and `_Row.amount` in both SEB readers.
- A shared module next to the readers breaks the import rule "Adapters do not import other adapters". Inside one
  package it passes. Add a rule that the readers do not import each other.
- About 11 tests for each CSV reader become one parametrized set. They still go through the `ExportReader` port.

**Done when.** The identity keys of all transactions in the real exports are the same as before.

## 7. Preview an export before it is stored

**What.** Add `IngestService.preview`, which reports what an ingest would do and stores nothing.

**Why.** Banks change their exports, and CI sees only synthetic fixtures. A preview lets the owner check a new export
first. It can wait, because a bad export already stores nothing, and `remove-export` undoes a wrong one.

**Details.**

- Use the same private step as `ingest`, up to the write. A separate check could disagree with `ingest`.
- Return the same `IngestReport`. An invalid export gives the same `InvalidExportError` with its line.
- Confirming does the full work again, because the stored data can change between preview and confirm.
- A different risk is a code change that alters the result for an older export. Approved results of real exports in
  `data/` would find it. Add that only if reader changes start to break older exports.

**Questions for the owner.**

- In the CLI, is it a separate command or `ingest --dry-run`?
- In the UI, where is the upload kept until the owner confirms?

**Done when.** A test shows that preview and `ingest` give the same report, and that preview stores nothing.

## 8. Test the promises that cover all transactions

**What.** Add tests that the two sides of each transfer pair add up to zero, and that the monthly report adds up to the
sum of all transactions.

**Why.** Branch coverage is 100%, but it does not prove that a result is correct. Coverage was also 100% when overlapping
ingests lost transactions.

**Details.** Test through the services, over several orders of events. The test that ingests three exports in every
order is the model. Prefer one test at the service over the same test in three layers.

**Done when.** Both tests pass, and each one fails when you break its rule on purpose.

## 9. Close two gaps in the tests

**What.** Test a wrong total on only the second card of an SEB credit export, and an `OSError` in the middle of
`import-merchants`.

**Why.** A change that checks only the total of the first card passes all tests of the reader today. The CLI must not
catch an `OSError` after the file is open, and only `ingest` has a test for that.

**Details.** The card totals are checked in `SebCreditExportReader.read` with `_check_total`. The test for `ingest` in
`tests/test_cli.py` that raises "disk full" is the model for the second test.

**Done when.** Both tests pass, and the first one fails when only the first card is checked.

## 10. Decide the small cleanups

**What.** Ask the owner about each point below, and do only the ones with a yes.

**Why.** Each one is small, but it changes a choice that was made on purpose or that the owner can see.

**Details.**

- **Type checks in `domain.py`.** `uv check` already proves most of them for the code in `src`, and only tests trigger
  them. Keep the check of `started_on`, because a `datetime` is also a `date`.
- **The time zone in the Revolut reader.** `_Row.started_at` sets the Stockholm time zone, but no code reads it. It is
  there so that the ruff rule DTZ007 passes.
- **`tests/test_code_words.py`.** It could be a `git grep` recipe in `just check`, next to `no-suppressions`.
- **`penniless --help`.** It creates `data/penniless.sqlite` in the current folder, because `main()` opens the database
  before it reads the arguments.

**Done when.** The owner has answered each point.

## 11. Build the services in one place for both adapters

**What.** Move the code that builds the repositories and the services out of `main()` into a function in `main.py`
that takes an open connection.

**Why.** `main()` builds everything for one command and then closes the database. The web app needs the same services
for each request. Without a shared function, the two lists of adapters can become different.

**When.** Do this with the first screen, [item 1](#1-show-transactions-with-their-kind-merchant-and-category). Only the
CLI would use the function before that (D4).

**Details.**

- `main.py` stays the only module that builds concrete adapters.
- In the web app, open one connection for each request, and use it in one thread only. A read from a second thread
  raised `sqlite3.ProgrammingError`. FastAPI can run a sync dependency and its route in different threads, so test
  this with the framework.
- `open_database` also applies migrations. Decide whether each request does that check, or only the start of the app.
- `DATABASE_PATH` is relative to the current folder. A web server that starts in a different folder would create a new
  empty database without a warning. Decide the path when you add the start command.

**Done when.** `main()` uses the function, the web app uses it too, and the CLI behaves as before.

## 12. Serve the web app on the domain of the owner, with TLS

**What.** Put Caddy in front of the web app. It gets and renews the Let's Encrypt certificate itself.

**Why.** The app stays free of certificates and listens only on this computer.

**Details.**

- Use the DNS-01 challenge through the [GoDaddy plugin](https://github.com/caddy-dns/godaddy). It needs no open port. The
  domain must use the nameservers of GoDaddy. Caddy does not include the plugin, so build Caddy with it and pin both
  versions.
- The plugin takes a GoDaddy API key as `KEY:SECRET`. Give it in an environment variable, and never commit it. GoDaddy will
  replace these keys with [personal access tokens](https://developer.godaddy.com/docs/api-users/auth).
- Test with the staging server of Let's Encrypt first.
- The web app trusts forwarded headers only from Caddy.
- **Until item 13 is done, the name resolves to a private address (LAN or VPN), never to a public one.**

**Questions for the owner.**

- Does it run on a machine at home or on a rented server?

**Done when.** A browser on another device opens the domain without a certificate warning.

## 13. Sign in with OIDC, outside the app

**What.** Let the proxy ask for a sign-in before a request reaches the web app: Caddy `forward_auth` with
[oauth2-proxy](https://oauth2-proxy.github.io/oauth2-proxy/configuration/integrations/caddy), and one allowed address.

**Why.** The app then stores no passwords and has no sign-in pages. Build it after item 12.

**Details.**

- The web app reads the user from one header of the proxy, in one dependency of the router that has all pages. It
  rejects a request without the header.
- Use a current Caddy. Older versions let a client forge the header.

**Questions for the owner.**

- Is Google the provider, or a provider of the owner, such as [Pocket ID](https://pocket-id.org/docs/introduction)?

**Done when.** A request without a sign-in gets no page, and neither does a different address.
