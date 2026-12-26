# Glossary

One word per meaning. Use these terms in code, docstrings and docs, and do not use the "Avoid" words for
the same idea. Terms are taken from `docs/architecture.md` and `docs/data-sources.md`. Where a term
depends on something still Open, it is marked **(provisional)**.

## Core terms

| Term | Meaning | Avoid |
|---|---|---|
| **account** | A place that holds money or debt and has its own balance: a bank account or a credit card account. A transaction belongs to exactly one account. An account must be registered with its account type (`account add`) before an export of it can be ingested. | wallet, card (for the account), source |
| **account type** | Revolut, SEB debit or SEB credit. It decides which export reader reads the exports of an account. The owner gives it when the account is registered, and it does not change. It names the kind of account, not a file format. | source (for the type in code), kind (kind is income, expense or transfer) |
| **card** | A payment card of an account. One account can have several cards, for example one SEB credit card for each cardholder. A transaction belongs to the account, not to the card. | account (for the card) |
| **transaction** | One movement of money on one account, in the core convention. | row (a row is a line in a source file), entry, record, payment, database transaction (a group of database changes) |
| **amount** | The change to the balance of the account the transaction belongs to. Negative = money out, positive = money in. Fees are included. Exact decimal, never a float. Always in SEK. | value, sum, total (a total is a sum of amounts) |
| **kind** | Income, expense or transfer. It is not stored on a transaction. The first of these that applies gives it: transfer if a transfer link names the transaction, the kind of its category, the sign of the amount. | type (Revolut `Type` is a column), class, direction |
| **income** | A transaction of the kind income. If no transfer link names it, the kind of its category decides. Without a category, a transaction that is not a transfer is income if its amount is zero or more, so a refund without a category is income. | money in (for this meaning: money in also includes transfers), revenue, deposit |
| **expense** | A transaction of the kind expense. If no transfer link names it, the kind of its category decides. Without a category, a transaction that is not a transfer is an expense if its amount is less than zero. A refund in an expense category is an expense with a positive amount, and makes the total expense smaller. | money out (for this meaning: money out also includes transfers), spending, withdrawal |
| **transfer** | Money moved between two own accounts. The app finds it as a pair of transactions on different accounts, on the same started-on date, whose amounts add up to zero. If only one side is ingested, the owner can mark it with a category of the kind transfer. A transfer is not income or expense. | internal transfer, movement, top-up (a top-up is one kind of transfer) |
| **balance** | The money on an account after a transaction, as the bank reports it. Not part of `Transaction` today. | saldo, running total |
| **started on** (`started_on`) | The date the transaction was made, not the date the bank posted it. | transaction date, purchase date, date (alone) |
| **posted on** | The date the bank booked the transaction. It can be later than the started-on date. Not part of the core convention. | booking date (use only for the SEB debit column name), settled |
| **description** | The text the source gives for the counterparty or purpose. Sources spell it differently, and Revolut changes it later. | name, merchant (a merchant is the shop that the owner adds), text, memo |
| **merchant** | A shop or a counterparty. Each transaction has one, which its description gives. The owner makes a merchant by giving it an alias or a category. It is not stored on a transaction. | payee, vendor, store, description (the text the source gives) |
| **automatic merchant** | The merchant of a description that the owner has not given to a merchant. The description is its name, and it has no aliases and no category. It is not stored. | default merchant, unknown merchant, unassigned |
| **alias** | A description that the owner gives to one merchant, stored as it was written. Each transaction with that description is a transaction of that merchant. Case and extra spaces do not matter. | mapping, rename rule, pattern |
| **category** | A label with a kind that the owner keeps in a list and gives to merchants, such as groceries (expense) or salary (income). A merchant has at most one category, and it is the category of each transaction of that merchant. It is not stored on a transaction. | tag, group, kind (a category has a kind), budget |
| **ledger** | All transactions, each with its kind, its merchant and its category. The core makes it from the stored transactions, the transfer links and the merchant list each time, and makes every report from it. It is not stored. | journal, gold (in code), view |
| **merchant list** | All categories and merchants of the owner, with the aliases and the category of each merchant. It has no automatic merchants. The file of `merchant export` holds all of it, and an import replaces all of it. | rules, mapping |
| **backup** | An encrypted copy of the whole database, stored on Google Drive. Its timestamp, in UTC, is its name. | dump, archive, snapshot (the copy before it is encrypted), merchant list file |
| **private key** | The text that decrypts the backups. Only the owner has it, and the app never stores it. The app encrypts with the public key, which is not a secret. | password, passphrase, secret key |
| **home currency** | SEK, the only currency the core accepts. Input in any other currency is rejected until multi-currency is decided. | base currency, local currency |

## Ingestion terms

| Term | Meaning | Avoid |
|---|---|---|
| **source** | The system that the exports of one account type come from, such as Revolut or SEB debit. Code names it with the account type. | provider, bank (a bank can offer several sources) |
| **export** | One file taken from a source at one time. Exports of the same source can overlap. | statement, dump, download |
| **period** | The days that the owner asked the bank for in an export, from the first day to the last day, with both days in it. The owner gives it when the export is ingested. A transaction of the export can have a date just outside the period. An export from before the app stored periods has none. | date range, range |
| **row** | One line in an export, in the source's own format and sign rule. | transaction (until the export reader has converted it) |
| **export reader** | A driven adapter that reads the exports of one account type, in each format that the bank has used, and turns each row into a transaction in the core convention. The core never sees source rules. | reader (alone, for this meaning), parser, importer, converter |
| **ingestion** | Reading a new export, and making all transactions again from all exports. Ingesting a stored export only replaces its period, so the owner can correct it. It reports inserted, updated and skipped counts. | import, load, sync |
| **source row** (`source_row`) | The row of an ingested export that gave the stored values of a transaction. It is the export's SHA-256 hash and the line of the row. If several exports give the transaction, it is the first row that gave these values. | origin, lineage (in code), source (alone, for this meaning: a source is a kind of file) |
| **rebuild** | Reading the stored bytes of all exports again, and replacing all stored transactions and transfer links with the result. The stored exports do not change. A fix in an export reader then applies to exports that are already ingested. | reprocess, replay, re-ingest (ingestion reads the export file again) |
| **deduplication** | Keeping one transaction when several exports give the same one. The export that is later in the register gives the values. Two transactions are the same if they have the same account and the same identity key. | merge, dedupe (in prose), filtering |
| **identity key** | Text that the export reader makes for each transaction, only from row fields that stay the same across exports of its source. If two rows of one export have the same fields, it includes the occurrence number of the row. The core does not make it or take it apart, but it can compare keys as whole text. | ID, hash, fingerprint, natural key |
| **pending** | A transaction the bank has not finished yet (Revolut `PENDING`). It can change before it completes. | reserved (SEB reserved purchases are not exported at all), provisional |
| **completed** | A transaction the bank has finished. Its fields are final. | settled, posted (posted is a date, not a state) |

## Code structure terms

| Term | Meaning | Avoid |
|---|---|---|
| **service** | Core code that does one task of the app, such as ingestion, from start to end. It calls ports and domain types only. It does not know the rules of a source and does not open files or databases. The composition root gives it its adapters. | use case, manager, handler, interactor |
| **port** | An interface that the core defines and uses, for a task that needs something outside the core, such as storage or reading an export. It is a `typing.Protocol` in `ports.py`. The core knows only the port, not the adapter that implements it. | interface (alone, for this meaning), gateway, abstraction |
| **adapter** | Code outside the core that connects the core to one thing outside the app, such as a database, a file format or a user. Each adapter is a driving adapter or a driven adapter. | plugin, integration, connector |
| **driving adapter** | An adapter that starts the work. It accepts input from a user or from a different system and calls a service. It contains no business rules. Example: the command line. | primary adapter, controller |
| **driven adapter** | An adapter that the core uses through a port. It implements one port with one technology. Examples: a repository, an export reader. | secondary adapter, backend, driver |
| **database transaction** | A group of changes to the database between BEGIN and COMMIT. The database stores all of them or none of them. | transaction (alone, for this meaning: a transaction is a movement of money), tx, DB transaction |

## Source column names

These names exist only inside export readers. They are listed so nobody mistakes them for core terms.

| Source | Column | Core term |
|---|---|---|
| Revolut | `Started Date` | started on |
| Revolut | `Completed Date` | posted on (only when completed) |
| Revolut | `Amount`, `Fee` | amount (the export reader must apply the fee) |
| SEB debit | `Booking date` | posted on |
| SEB debit | `Value date` | started on |
| SEB credit | `Datum` | started on |
| SEB credit | `Bokfört` | posted on |
| SEB credit | `Belopp` | amount, with the sign flipped (SEB credit: positive = purchase) |
