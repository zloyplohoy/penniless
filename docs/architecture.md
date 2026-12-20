# Architecture

Architectural decisions that the owner has **confirmed**. Anything not listed under
*Decided* is not a rule. Goals and ideas live in [direction.md](direction.md).

Never edit a decided entry, not even its wording. To change one, write a replacement with a new number and
delete the old entry. When an Open item is decided, remove it from Open.

## Decided

### D4 — Structure grows on demand  (2026-11-22)
- **Why:** empty packages teach nothing; a split made for a reason does.
- **Means:** a package or file appears with the first code that needs it. Interfaces start in one
  `ports.py` and split when it gets crowded. No predefined repo tree.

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
