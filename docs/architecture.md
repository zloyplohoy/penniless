# Architecture

Architectural decisions that the owner has **confirmed**. Anything not listed under
*Decided* is not a rule. Goals and ideas live in [direction.md](direction.md).

Never edit a decided entry, not even its wording. To change one, write a replacement with a new number and
delete the old entry. When an Open item is decided, remove it from Open.

## Decided

### D3 — Hexagonal architecture (ports and adapters)  (2026-11-22)
- **Why:** learning goal, and cheap swaps of parsers, storage, categorizer and UI.
- **Means:** core (domain + services) uses each adapter only through a port, which is a `typing.Protocol`.

### D4 — Structure grows on demand  (2026-11-22)
- **Why:** empty packages teach nothing; a split made for a reason does.
- **Means:** a package or file appears with the first code that needs it. Interfaces start in one
  `ports.py` and split when it gets crowded. No predefined repo tree.

### D7 — Reloading reconciles, not only skips  (2026-11-22)
- **Why:** exports overlap and change over time: pending rows complete, Revolut rewrites merchant names,
  and SEB adds purchases late as they post (see [data-sources.md](data-sources.md)). A reload that only
  skips rows it has seen keeps stale data and can create duplicates.
- **Means:** any file can be reloaded at any time and ends in the same correct state. Rows are identified
  only by fields that stay the same across exports of that source (see `data-sources.md`). Changed rows are
  updated rather than skipped, and ingestion reports inserted/updated/skipped counts. Rows from an earlier
  export that are missing from a later one are left in place, never deleted.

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
  converts each expected failure into one of these types. Driving adapters
  catch only these types. Other exceptions are bugs and are not caught.

### D11 — One money convention in the core  (2026-12-06)
- **Why:** every source has its own sign rule, date meanings and number format. Comparing across sources
  (totals, transfers between own accounts) only works if the core sees a single convention.
- **Means:** an amount is the change to the balance of the account it belongs to: negative = money out,
  fees included, exact decimal (never a float). A transaction's date is when it was made, not when the bank
  posted it. All amounts are in one home currency (SEK); input in any other currency is rejected until
  multi-currency support is decided. Adapters translate each source into this convention; the core never sees
  source-specific rules.

### D12 — Custom migrations control the database schema  (2026-12-06)
- **Why:** the database holds real data that must survive when the schema changes. `CREATE TABLE IF NOT
  EXISTS` cannot change a table that exists. A migration tool such as Alembic needs SQLAlchemy, which is
  too large for one embedded database.
- **Means:** the storage adapter has its own ordered list of SQL migrations. A migration has no "down"
  step, and the app cannot go back to an earlier schema version. To undo a change, write a new migration.

### D13 — SQLite for storage (2026-12-10)
- **Why:** one local file and ordinary SQL are enough. An analytical engine does not earn a dependency for this app.
- **Means:** one local database file under `data/`.

### D14 — The export reader gives each transaction its identity  (2026-12-18)
- **Why:** no source gives a transaction ID. Only the rules of a source tell which of its fields stay the
  same across exports: Revolut rewrites `Description`, and SEB credit changes no field (see
  [data-sources.md](data-sources.md)). The fields of the core convention are not sufficient. `started_on` is
  a date without a time, so two identical tickets on the same day would become one transaction.
- **Means:** each export reader gives each transaction an identity key. The reader makes the key only from
  row fields that stay the same across exports of its source. If two rows of one export have the same key
  fields, the key also includes the occurrence number of the row among them (1st, 2nd, and so on). Thus an
  overlapping export gives the same keys again. Two transactions are the same transaction if they have the
  same account and the same key. The core does not make the key or take it apart. It can compare keys as
  whole text, for example to put transactions in a fixed order. When the key rules of a reader change, a
  rebuild applies the new keys to all stored transactions.

### D16 — A transfer pairs exactly opposite amounts on the same day  (2026-12-18)
- **Why:** in the owner's exports, both sides of each transfer between own accounts (card bills and Revolut
  top-ups) have the same started-on date and exactly opposite amounts. A wider date window found no more
  pairs, and from 5 days it paired an unrelated incoming Swish with a restaurant purchase. A wrong pair hides
  a real income or expense, so a missed pair is the safer error.
- **Means:** two transactions are a transfer pair if they are on different accounts, have the same started-on
  date, and their amounts add up to exactly zero. Each transaction is in at most one pair. For one date and
  amount, the transactions that pay out from one account are paired one to one, in a fixed order, with the
  transactions that pay in to one other account. Thus identical transfers on one day all get pairs, and a
  rebuild gives the same pairs. Extra transactions on one side stay unmatched. If the money can come from,
  or go to, more than one other account, no pair is made. Matching does not read descriptions and does not
  convert currencies.

### D20 — An account has one type, and the type decides its export reader  (2026-12-19)
- **Why:** an export stored under the wrong kind of account gives wrong transactions, and a source stored on
  each export can disagree with its account.
- **Means:** the core lists the account types. An account gets its type when it is registered and keeps it. Each
  type has one export reader, which reads every format that its bank has used, because a rebuild reads old
  exports again. An export belongs to one account and stores no type of its own.

### D21 — Medallion data layout, gold made by the core  (2026-12-19)
- **Why:** a fix in any part of an export reader must reach exports that are already ingested. Report rules in
  SQL would have to be repeated for each type of storage, and changing one means a migration.
- **Means:** **bronze** = the bytes of each export exactly as received, plus source-file tracking. Parsed rows
  are not stored. **silver** = typed, deduplicated transactions and transfer links, which a rebuild makes
  again. **gold** = reports that pure functions in the core make from the ledger. No report is stored, and no
  SQL calculates one.

### D22 — The kind of a transaction is derived, and its category can decide it  (2026-12-19)
- **Why:** a transfer is a fact about two transactions, and the link between them can change. The sign alone
  counts a refund as income, and also a transfer whose other side was never ingested. A stored kind would go
  stale with each change of a link, an alias or a category.
- **Means:** no table stores the kind of a transaction, and no export reader sets one. The ledger in the core
  gives it, and every report reads it from there. The first that applies wins: transfer if a transfer link
  names the transaction, the kind of its category, the sign of the amount. The owner gives each category its
  kind, and the app never guesses one. A refund in an expense category makes the expense smaller.

### D23 — Each description belongs to one merchant, and only the owner groups descriptions  (2026-12-20)
- **Why:** sources spell one merchant in many ways (`COOP KALLEBACK`, `Coop`). A general rule that merges
  spellings can merge wrongly, and it saved little: in the owner's exports, it reduced 328 descriptions to only
  306 merchant keys. Data that is stored in the form of such a rule also becomes wrong when the rule changes. A
  merchant stored on a transaction would go stale when an alias or a description changes.
- **Means:** an alias is a description that the owner gives to a merchant, stored as the owner or the source
  wrote it. Texts are compared without regard to case and extra spaces, and in no other way. The merchant of a
  transaction is the first that applies: the merchant that has its description as an alias, the merchant with
  the description as its name, or an automatic merchant named after the description. An alias belongs to one
  merchant, and no two merchants have the same name. A merchant without aliases is deleted. One with aliases but
  no transactions is kept and hidden. No transaction stores its merchant, and no automatic merchant is stored:
  the ledger in the core gives them. Ingest and rebuild never change merchants or aliases. The app never groups
  different descriptions without the owner.

### D24 — The category of a transaction is the category of its merchant  (2026-12-20)
- **Why:** the owner decides what a merchant is, so one decision for each merchant covers all its
  transactions. A category stored on a transaction would go stale each time the owner changed the category of
  a merchant or an alias. It would then need a command to categorize again, after each ingest and rebuild too.
- **Means:** the owner keeps a list of categories, as owner data that a rebuild does not touch, and gives each
  merchant at most one of them. No transaction stores its category: the ledger in the core gives the category
  of each transaction from its merchant, and every report reads it from there. A transaction whose merchant has
  no category has no category. An automatic merchant has none until the owner gives it one, and the app then
  stores that merchant. The core has no categorizer port.

## Leaning

- **UI: FastAPI + Jinja2 + HTMX.** HTTP routes that only map requests to service calls keep the UI a thin
  adapter and teach the boundary best; partials fit upload-then-show-counts and inline recategorizing.
  Charts need a small JS lib or server-rendered Plotly (~10 lines).
  Considered: *Streamlit* (fastest for charts, but its rerun model and one-line SQL/pandas in pages pull
  logic into the UI; its editable table is hard to test); *NiceGUI* (FastAPI-based, event-driven, the
  strongest no-JS alternative). The owner confirmed this choice on 2026-12-20. Delete this item when the first
  screen exists, because the code then shows it. A throwaway Streamlit viewer over the
  same services is fine for early data checks.

## Open

- PDF and OFX parsing approach.
- Charts library.
- Test layout and tooling.
