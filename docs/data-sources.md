# Data sources

What the bank exports look like, from inspecting real files in `data/` (2026-11-22, October 2026 exports).
**All example values below are made up.** Real statements live only in `data/`, which is gitignored.

This is the spec for the export readers and the input to the `Transaction` model.

## Summary

| Source | File | Use as | Parse effort | Per-person info |
|---|---|---|---|---|
| Revolut account | CSV | **primary** | trivial | none in file — owner comes from config |
| SEB credit (SEB Kort) transactions | XLSX "Transaktionsexport" | **primary** | moderate (sectioned sheet) | **yes — one section per card, with cardholder name** |
| SEB credit invoice ("Kontoutdrag") | PDF | reconciliation only | hard (text loses spaces) | yes, per card |
| SEB debit (Privatkonto) | CSV "kontoutdrag" | **primary** | trivial | none in file — owner comes from config |
| SEB debit (Privatkonto) | PDF "utskrift" | not needed | moderate | n/a |

**Periods.** Revolut, SEB debit CSV and SEB credit XLSX can be exported for **any period**, so
overlapping exports are normal — ingestion must expect overlap (see "Cross-source observations"). SEB credit
invoices instead follow fixed billing cycles (~20th–19th) and are **cumulative**: each one carries the
previous balance, the payment and the new period's transactions.

## Revolut — account statement CSV

- Export: app → account → Statement → Excel/CSV, per month. Filename `account-statement_<from>_<to>_<lang>_<id>.csv`.
  Some files have a name without the dates, such as `5C1D7A20-3B4E-4F6A-9D8C-0A1B2C3D4E5F.csv`. Then the upload
  page guesses the period from the first and the last transaction.
- UTF-8, no BOM, `,` delimiter, `\n` line endings, `.` decimal point, no thousands separator, no quoting seen.
- One currency per file (one row per currency pocket would need one export each).

| Column | Type | Notes |
|---|---|---|
| Type | text | seen: `Card Payment`, `Deposit` (others exist: `Transfer`, `Exchange`, `Topup`, …— not yet seen) |
| Product | text | `Current` or `Savings` (a pocket). Each product has its own `Balance` chain. A pocket move shows as two `Transfer` rows at the same second with opposite amounts, one on each product. The money stays in the account, so the reader skips both rows. Other pocket rows (for example interest) are transactions of the account. |
| Started Date | `YYYY-MM-DD HH:MM:SS` | when the payment happened; no time zone given, but the time is Swedish local time (`Europe/Stockholm`; checked 2026-12-02), so the date part is the Swedish date |
| Completed Date | `YYYY-MM-DD HH:MM:SS` | **empty for `REVERTED` rows** |
| Description | text | merchant name, cleaned (`Foodora`, `Coop`); top-ups read `Top-up by *NNNN` (last 4 of the funding card) |
| Amount | decimal | **negative = money out** |
| Fee | decimal | positive; subtracted from balance |
| Currency | ISO code | account currency only — **the original currency of a foreign purchase is lost** |
| State | text | seen: `COMPLETED`, `REVERTED` (a cancelled payment: no balance, no completed date) |
| Balance | decimal | running balance; empty when reverted |

Verified (Oct and Nov files): in file order, `Balance = previous Balance + Amount − Fee` for every
`COMPLETED` row. That is a free integrity check for the parser. `REVERTED` rows must be dropped (or kept in
bronze and filtered in silver).

`REVERTED` is a state of the payment row, not a separate event: the row keeps its original negative
`Amount`, and no row with the opposite amount cancels it. A retry is a new row: a payment reverted at 20:15
was followed by a `COMPLETED` row with the same amount at 23:51, with a different description spelling
(`Amazon` / `amazon.se`).

**Pending rows** (seen in an export taken the same day as the purchases, 2026-11-22):
- `State = PENDING`, `Completed Date` empty, `Balance` empty, but `Amount` and `Fee` filled.
- They sit outside the balance chain (the check above skips them and still holds).
- A foreign-currency purchase shows a provisional SEK amount plus an FX fee while pending; whether amount or
  fee change on completion is **not yet verified** (needs a re-export of the same period a few days later).

**Re-export comparison** (verified 2026-11-22): the same September period exported on 2026-09-08 (28 rows,
6 `PENDING`) and on 2026-11-22 (full month):
- All 28 old rows are present in the new export; no row disappeared, none was added inside the old window.
- All 6 pending rows became `COMPLETED` with the **same `Started Date`, `Amount` and `Fee`** (all SEK).
  `Completed Date` and `Balance` got filled in.
- **Row order changed**: completed rows are ordered by completion time, so settled rows moved.
- **`Description` changed on an already completed row**: `JOE & THE JUICE` → `Joe & the Juice`, same
  timestamp, amount and balance. Revolut cleans merchant names retroactively.
- Consequence for dedup: **`Description` is not a stable identity field**, nor is row position or
  `Balance`/`Completed Date` of a pending row. Stable across both exports: account + `Started Date`
  (to the second) + `Amount` (+ `Fee`, `Currency`, `Type`).
- A small authorization charge to the same merchant seconds later showed up as `REVERTED` immediately.
- Consequence: a pending row must not be treated as final — skip it at ingest, or store it as provisional
  and replace it when the completed version arrives.

Identical purchases do happen: two `-38.00` transit tickets on the same day, told apart only by the
`Started Date` time.

No owner, account number or IBAN appears anywhere in the file: which person/account it belongs to must come
from ingest configuration (e.g. `account add revolut-<person> --type revolut` one time, then
`export add --account revolut-<person> --from 2026-10-01 --to 2026-10-31 file.csv`).

Example (made up):
```csv
Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance
Card Payment,Current,2026-10-01 18:48:18,2026-10-02 13:50:16,Pizza Place,-237.00,0.00,SEK,COMPLETED,4685.33
Card Payment,Current,2026-10-06 20:15:50,,Online Shop,-1690.00,0.00,SEK,REVERTED,
Deposit,Current,2026-10-07 14:54:52,2026-10-07 14:55:10,Top-up by *1111,5000.00,0.00,SEK,COMPLETED,7685.33
Card Payment,Current,2026-10-11 15:15:58,2026-10-14 11:06:23,Software Co,-153.21,1.53,SEK,COMPLETED,7530.59
```

## SEB credit card — transactions XLSX ("Transaktionsexport")

- Export: SEB Kort / Mitt Kort web → transactions → export for a period. Filename
  `transactions-<to>-to-<from>.xlsx`. One sheet, `Transaktioner`.
- Real Excel types: dates are datetime cells (`yyyy-mm-dd`), amounts are numeric cells. **Amounts come back as
  floats** (`5595.030000000001`) — round to 2 places / convert via `Decimal(str(round(x, 2)))` at the edge.
- **Labels follow the web UI language.** The October file was exported in Swedish, the November file in
  English — same layout, different words:

  | Swedish | English |
  |---|---|
  | sheet `Transaktioner` | sheet `Transactions` |
  | `Transaktionsexport` | `Transactions Export` |
  | `Totalt övriga händelser` | `Total other events` |
  | `Köp/uttag` | `Purchases/withdrawals` |
  | `Summa köp/uttag` | `Total purchases/withdrawal` |
  | `Totalt belopp` | `Total sum` |
  | `Datum, Bokfört, Specifikation, Ort, Valuta, Utl. belopp, Belopp` | `Date, Posted, Specification, City, Currency, Foreign amount, Amount` |

  The parser should rely on **structure** (card-number pattern in column A, date cells in column A, fixed
  column positions A–G), not on label text — or accept both languages explicitly. The sheet has 8 columns:
  column H is always empty.
- **Not a flat table**: it is a report with sections.

Layout (rows are illustrative):
```
Transaktionsexport                                   <export timestamp>
Totalt övriga händelser                              ← section: account-level events (payments)
Datum | Bokfört | Specifikation | Ort | Valuta | Utl. belopp | Belopp
2026-10-22 | 2026-10-22 | Inbetalning | | SEK | 0 | -12000.00
           |            | Summa köp/uttag |   |   |   | 9500.00
Totalt belopp                                        -2500.00
541256******1111 | Cardholder A                      ← section: one per card
Köp/uttag
Datum | Bokfört | Specifikation | Ort | Valuta | Utl. belopp | Belopp
2026-10-01 | 2026-10-02 | GROCERY STORE 12 | GOTEBORG | SEK | 0 | 330.00
2026-10-02 | 2026-10-03 | GROCERY STORE 12 | GOTEBORG | SEK | 0 | -24.80   ← refund
Totalt belopp                                        305.20
541256******2222 | Cardholder B
Köp/uttag
...
```

| Column | Meaning |
|---|---|
| Datum | purchase date |
| Bokfört | posting date (usually Datum + 0–1 day) |
| Specifikation | merchant as the card network sends it (UPPERCASE, truncated, e.g. `REVOLUT**NNNN*`, `UBER   *TRIP`) |
| Ort | merchant city (spelling varies: `GOTEBORG` / `GOETEBORG` / `GÖTEBORG`) |
| Valuta | currency of the purchase |
| Utl. belopp | amount in foreign currency; `0` for SEK purchases |
| Belopp | amount in SEK. **Positive = purchase (debt grows), negative = refund or payment** — opposite of Revolut |

Parsing approach: walk rows top to bottom; a row whose column A matches `\d{6}\*+\d{4}` starts a card section
and carries the cardholder in column B; header rows (`Datum`) and total rows (`Totalt belopp`, `Summa …`) are
skipped; data rows are those whose column A is a date. The `Summa köp/uttag` label is in column C, and every
total is in column G. Integrity check, verified on three real exports:

- the `Belopp` of a card section's rows sum to that section's `Totalt belopp`;
- the card section totals sum to `Summa köp/uttag` (0 if the file has no card section);
- the first `Totalt belopp` is the `Belopp` of the account-level rows plus `Summa köp/uttag`.

The export reader checks all three and rejects any row that is not part of this layout. Its identity key is
the section (masked card number, or `account` for the account-level events), then `Datum`, `Bokfört`,
`Specifikation`, `Ort`, `Valuta`, `Utl. belopp` and `Belopp`, plus the occurrence number counted in file
order. The cardholder name stays out of the key.

**This is the answer to per-person spending**: one credit account, many cards, each card section names its
holder. The masked card number (last 4) is the stable key; the name is a label.

Edge cases seen in November: the "other events" section can be empty (only its summary line appears, when no
payment fell in the period); `City` can be a placeholder like `X`; purchases abroad (a hotel booked via an
Amsterdam site, a Copenhagen attraction) were charged **in SEK** with `Foreign amount = 0` — so "abroad" does
not imply a foreign currency.

Pending purchases: **reserved (not yet posted) purchases are not exported.** Verified 2026-11-22: a purchase
shown as *reserved* in the SEB credit web UI was absent from an export taken at the same time; every
exported row has a `Posted` date. So this source only ever delivers final rows — nothing provisional to
replace later. A reserved purchase simply appears in a later export once posted.

**Per-card exports.** The export can be filtered to a single card: two September exports contained only one
card section each. The card header row is still there, so the card is always known — but a per-card file
says nothing about the other card, and it must not be read as "the other card had no purchases".

**Stability across exports** (verified 2026-11-22): exports of early September taken on 2026-09-08 and on
2026-11-22 agree on **every field of every overlapping row** — date, posted date, text, city, currency,
amounts. Exports taken an hour apart are identical. Unlike Revolut, SEB did not rewrite merchant texts.

**Foreign-currency purchases** (September, EUR):
- `Currency` = `EUR`, `Foreign amount` = amount in EUR, `Amount` = amount charged in SEK.
- Directly below each such row is an **extra note row** with text in column A and nothing else, e.g.
  `Exchange Rate: 11.470909 – Currency markup added by 1,65 %` (English UI) or
  `Valutakurs: 11.243781 Valutapåslag ingår med 1,65 %` (Swedish UI). The rate uses `.`, the markup uses `,`
  and a non-breaking space before `%`. The parser must skip it (or attach it to the purchase above).
- A tiny EUR refund (`-0.01` EUR / `-0.11` SEK) had no note row — don't rely on every foreign row having one.

Same merchant, same day, different amounts is common (a purchase and a return at the same shop: `348` and
`-599`). Fully identical rows within one file do happen: the largest export has one such pair. The September invoice shows EUR purchases with foreign amount
and rate; check an export covering September to confirm `Valuta`/`Utl. belopp` are filled the same way.

## SEB credit card — invoice PDF ("Kontoutdrag", SEB Credit)

- 2 pages; billing period runs ~20th to ~19th, not calendar month.
- Contains the same transactions as the XLSX, per cardholder, plus foreign amount and FX rate, opening
  balance, payment, closing balance, minimum payment.
- Text extraction (pdfplumber) **drops most spaces** (merchant and cardholder names run together, e.g. `GROCERYSTORE12`), dates
  are `YYMMDD`, amounts use `,` decimal. Parsing is possible but brittle.
- Use: reconciliation only (does the sum of ingested card transactions for the period equal the invoice
  total?). Ingesting both invoice and XLSX would double-count unless dedup handles it — don't.

## SEB debit account — transactions CSV ("kontoutdrag")

- Export: internet bank → account → transactions → export, **any period**. Filename
  `kontoutdrag <YYYYMMDD-HHMM>.csv` (export time, not period, so the upload page guesses the period from the
  first and the last transaction). SEB offers this for the debit account only — there is no equivalent for the credit card (use the XLSX there).
- **UTF-8 with BOM** (`EF BB BF`; strip it or the first header becomes `﻿Booking date`), `;` delimiter,
  `\n` line endings, `.` decimal point with **3 decimals** (`-849.000`), no thousands separator.
- English headers even though the content is Swedish. **Rows are newest first.**

| Column | Type | Notes |
|---|---|---|
| Booking date | `YYYY-MM-DD` | when the bank posted it |
| Value date | `YYYY-MM-DD` | when the transaction was made; can be earlier than booking date (weekend Swish). The export reader uses it as the started-on date |
| Voucher number | text | **not unique** — it identifies the transaction *type/channel* (same number on many rows); keep as text (leading zeros) |
| Text | text | UPPERCASE counterparty: `SKATTEVERKET`, `LÖN` (salary), `SEB KORT BANK AB` (card bill), Swish shows the phone number |
| Amount | decimal | **negative = money out** |
| Balance | decimal | running balance after the row |

Verified: reading newest first, `Balance = next-older Balance + Amount` for every row.
The export reader checks this chain. Its identity key is Booking date, Value date, Voucher number and
Amount, plus the occurrence number counted from the oldest row. Text stays out of the key until we know
whether SEB debit texts change between exports (see Open questions).
No account number or owner in the file — comes from ingest configuration, as with Revolut.

Compared with the PDF printout: same rows, but the CSV has the full counterparty (`SEB KORT BANK AB` vs
`Seb Kort Ban`) and machine-friendly numbers; the PDF has account number and opening balance. **CSV is the
primary source.**

Example (made up):
```csv
Booking date;Value date;Voucher number;Text;Amount;Balance
2026-10-30;2026-10-30;5490990825;PHONE COMPANY;-849.000;65308.210
2026-10-26;2026-10-23;5490990789;46700000000;-680.000;66157.210
2026-10-23;2026-10-23;5490990543;LÖN;53722.000;66837.210
2026-10-22;2026-10-22;6294900005;SEB KORT BANK AB;-12000.000;13115.210
```

## SEB debit account — PDF printout ("SEB utskrift")

Superseded by the CSV export above; kept for reference.

- HTML-to-PDF print from internet banking, English UI. One page per month here.
- Header: account owner, account name and number, currency, period.
- Table: `Posting date | Value date | Voucher number | Text | Amount | Balance`, then `Opening balance` /
  `Closing balance` lines. Last row of the period is prefixed `***`.
- Numbers are Swedish format: `75 032,05` (space thousands separator — check whether it is a regular or
  non-breaking space — and comma decimal). **Negative = money out.**
- `Text` is short: counterparty (`Skatteverket`, `Lön`), Swish phone numbers (`467…`), card bill
  (`Seb Kort Ban`).
- Better option: the internet bank's own CSV/Excel export of the account transactions (files named
  `kontoutdrag <timestamp>.csv` exist in the owner's Downloads — move one into `data/` and inspect it before
  writing the parser).

## Cross-source observations (for later steps)

- **Transfers are clearly visible**:
  - Revolut `Deposit` `Top-up by *NNNN` +5000 ↔ SEB credit `REVOLUT**NNNN*` 5000 on card …NNNN, same day.
    The `*NNNN` in Revolut is the funding card's last 4 → it even tells which SEB card paid.
  - SEB debit `Seb Kort Ban` −X ↔ SEB credit `Inbetalning` −X, same day (paying the card bill).
- **Sign conventions differ per source** — normalize in the adapter, so the domain sees one convention.
- **Dates**: Revolut has timestamps (started/completed); SEB has dates only (purchase/posting). The domain
  `Transaction` needs a date; keeping both dates in bronze costs nothing.
- **Account ≠ person**: a credit account is shared, a card belongs to a person, a Revolut account belongs to
  one person who is not named in the file. See "Open questions".

- **No source has a transaction ID.** With arbitrary, overlapping export periods this is the core of the
  dedup decision (D14):
  - Two genuinely identical purchases (same day, merchant, amount — two coffees) are normal. A key of
    date + text + amount alone would merge them.
  - Revolut and SEB debit have a **running balance**, which makes each row unique within an account — but
    a Revolut pending row has no balance yet. Revolut's `Started Date` has second precision, which is
    unique enough on its own; its `Description` can change between exports (see above), so keep it out of
    the key.
  - SEB credit XLSX has **no balance**, but its rows are stable across exports, so the whole row
    (card + date + posted + text + amount) is a usable key. The remaining risk is two truly identical
    purchases. The usual fix is occurrence counting: within one file, number rows
    that share the same key (1st, 2nd, …) and include that number in the key. An overlapping export then
    produces the same keys again.
  - Recent rows may still change, but only in Revolut (`PENDING` rows). SEB credit exports only posted
    rows. Exporting only up to a few days ago, or skipping/replacing pending rows, avoids keys that later
    shift.
  - The flip side of SEB hiding reserved purchases: **re-exporting a period already ingested can contain
    new rows** (a purchase dated the 21st that got posted after the first export). So idempotency must work
    per row, not per file — "skip this file, I've seen this period" would lose them.

## Open questions

- How a transaction is attributed to a person: by card (SEB credit), by account config (Revolut, SEB debit).
  Not decided — candidate for an architecture entry when the model needs it.
- Revolut pending rows in a **foreign currency**: do `Amount`/`Fee` change on completion? (SEK pending rows
  don't — verified. Re-export 2026-11-01..22 in a few days and compare the pending foreign purchase.)
- Revolut: can a `PENDING` row become `REVERTED` in a later export? Not seen yet (no reverted row was caught
  while still pending). If it can, a reload must update a stored pending row, not keep it.
- Revolut refunds: how does a refund of a completed payment look (a separate positive row, and which
  `Type`)? Only `Card Payment` and `Deposit` seen so far.
- Do SEB **debit** texts change between exports? (SEB credit texts don't — verified over 2½ months.)
- SEB debit: are card reservations (not yet booked) included in the CSV? Not checked yet.
- Whether to try an open-banking API later instead of files (see conversation notes).
