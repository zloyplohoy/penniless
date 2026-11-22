# Penniless — Direction

> **This is direction, not a plan.** It says roughly where the project is heading and what it's meant to teach.
> Much of it has not been thought through. Nothing here is binding: confirmed decisions live in
> [architecture.md](architecture.md), and anything not recorded there is still open.

## Goal

A **local-first personal finance system** that takes bank statements and receipts, stores them in a small
analytical database, deduplicates and categorizes transactions, and shows trends and simple purchase planning.

It's built solo, with AI assistance, to **learn architecture by doing**: each piece of structure should
arrive when real code needs it, with the reasoning understood.

## What success looks like (eventually)

- Upload a bank CSV and see categorized transactions.
- Re-upload the same file and get zero duplicates (with inserted/skipped counts reported).
- View basic spending trends.
- Add a new parser or replace the categorizer by writing a new adapter and changing only the wiring.
- Be able to explain why the UI contains no business logic.

## Feature ideas

- Ingest CSV statements first; PDF, OFX and receipts later.
- Rule-based categorization, editable by the user; maybe smarter categorization later.
- Transaction list with recategorizing.
- Monthly spend, category breakdown, trends.
- Simple planning: projections, "can I afford X".
- **Data freshness (after the MVP)** — exports can be incomplete near their export date (see
  [data-sources.md](data-sources.md)):
  - A file that contains pending transactions (Revolut `PENDING`) marks its period as provisional, with a
    suggestion to reload it later.
  - SEB data is not trusted by default for the last ~7 days before its export time, since reserved
    purchases are left out of the export until they post. Those days count as provisional too.
  - Every source is idempotently reloadable: reloading any file, old or new, yields the right final state
    (no duplicates, pending rows replaced by their completed version, late-posted rows added).

## Concepts worth learning along the way

- **Ports and adapters:** core code talks to interfaces; concrete tech (DuckDB, parsers, UI) plugs in from outside.
- **Composition root:** one place that builds the concrete pieces and hands them to the core.
- **Dependency inversion:** high-level use cases don't depend on low-level details; both depend on abstractions.
- **Layered data (medallion):** raw data kept apart from cleaned data, with analytics on top, so the system can be reprocessed.
- **Idempotent ingestion:** loading the same input twice changes nothing.
- **Thin UI adapter:** the UI accepts input, calls a use case and renders the result, nothing more.

## A possible order (not binding)

Roughly how it might unfold. Reorder, merge or drop steps as the code teaches you things.

- A `Transaction` model and a repository interface, proven with an in-memory implementation and a test.
- A DuckDB-backed repository behind the same interface.
- One real CSV parser and an ingestion use case that's idempotent.
- Categorization.
- A minimal UI: upload, transaction list, one summary.
- Analytics and planning; then prove modularity by adding a second parser or swapping a component.

## Open questions

See [architecture.md → Open](architecture.md#open). New questions go there once they're worth tracking.
