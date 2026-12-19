# Architecture

Architectural decisions that the owner has **confirmed**. Anything not listed under
*Decided* is not a rule. Goals and ideas live in [direction.md](direction.md).

To change the meaning of a decided entry, give it a new number and delete the old entry. When an
Open item is decided, remove it from Open.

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

### D15 — The kind of a transaction is derived, not stored  (2026-12-18)
- **Why:** a transfer is a fact about two transactions on two own accounts, so one row cannot tell it.
  The link between the two transactions can change when the matching changes. A stored kind would have to
  change with each link, and a kind from an export reader would put transfer rules in every reader.
- **Means:** no table stores a kind, and no export reader sets one. A transaction that a transfer link names
  is a transfer. Each other transaction is income if its amount is zero or more, and expense if its amount is
  less than zero. Thus a refund is income until categories net it against the purchase. One SQL view gives the
  kind of each transaction, and the gold views read the kind from that view.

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

### D17 — The merchant of a transaction comes from aliases that the owner keeps  (2026-12-18)
- **Why:** sources spell one merchant in many ways (`COOP KALLEBACK`, `Coop`). A general rule cannot merge
  all of them without wrong merges, so the owner decides which spellings belong to which merchant. A rebuild
  replaces every stored transaction, and a reload can change a description (Revolut rewrites them). A merchant
  stored on a transaction would go stale each time the aliases, a description or the key rule changed, and a
  new alias would not reach older transactions.
- **Means:** the core makes a merchant key from each description with one rule for all sources. Export readers
  do not clean descriptions. The owner keeps merchants and their aliases, each alias a merchant key, as owner
  data that a rebuild does not touch. A merchant key has at most one merchant, and an alias matches the whole
  key only. No transaction stores its merchant: one SQL view gives the merchant of each transaction from its
  merchant key and the aliases, so a change to the aliases applies to old and new transactions alike. A key
  without an alias has no merchant.

### D18 — The category of a transaction is the category of its merchant  (2026-12-19)
- **Why:** the owner decides what a merchant is, so one decision for each merchant covers all its
  transactions. A category stored on a transaction would go stale each time the owner changed the category of
  a merchant or an alias. It would then need a command to categorize again, after each ingest and rebuild too.
- **Means:** the owner keeps a list of categories, as owner data that a rebuild does not touch, and gives each
  merchant at most one of them. No transaction stores its category: one SQL view gives the category of each
  transaction from its merchant, and the gold views read it from that view. A transaction without a merchant,
  or whose merchant has no category, has no category. The core has no categorizer port.

### D19 — Medallion data layout, bronze as the export file  (2026-12-19)
- **Why:** a fix in any part of an export reader, including decoding and splitting into rows, must reach
  exports that are already ingested, without uploading them again; trace every transaction to its source file;
  a clear step where deduplication happens.
- **Means:** **bronze** = the bytes of each export exactly as received, plus source-file tracking. Parsed rows
  are not stored: an export reader makes transactions from the bytes each time. **silver** = typed, deduplicated
  transactions that services work with. **gold** = plain SQL views over silver, added when a screen needs one; no
  materialized gold tables unless a view gets slow or a frozen snapshot is needed.

### D20 — An account has one type, and the type decides its export reader  (2026-12-19)
- **Why:** an export stored under the wrong kind of account gives wrong transactions, and a source stored on
  each export can disagree with its account.
- **Means:** the core lists the account types. An account gets its type when it is registered and keeps it. Each
  type has one export reader, which reads every format that its bank has used, because a rebuild reads old
  exports again. An export belongs to one account and stores no type of its own.

## Leaning

- **UI: FastAPI + Jinja2 + HTMX.** HTTP routes that only map requests to service calls keep the UI a thin
  adapter and teach the boundary best; partials fit upload-then-show-counts and inline recategorizing.
  Charts need a small JS lib or server-rendered Plotly (~10 lines).
  Considered: *Streamlit* (fastest for charts, but its rerun model and one-line SQL/pandas in pages pull
  logic into the UI; its editable table is hard to test); *NiceGUI* (FastAPI-based, event-driven, the
  strongest no-JS alternative). Decide when the UI is first built. A throwaway Streamlit viewer over the
  same services is fine for early data checks.

## Open

- PDF and OFX parsing approach.
- Charts library.
- Test layout and tooling.
