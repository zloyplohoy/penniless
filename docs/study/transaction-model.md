# Transaction domain model — study plan

> **Status:** not started · **Created:** 2026-11-22 · **Project state at creation:** MVP step 3 done (pytest + smoke test); no domain code yet
> **Sandbox:** `sandbox/transaction-model/` · **Touches:** `src/penniless/domain.py` (new), `tests/test_domain.py` (new), `tests/test_import.py` (deleted)

This plan covers **MVP step 4** in [mvp-roadmap.md](../mvp-roadmap.md): *Domain model: `Transaction` value object, Decimal for money. Check: a test builds one.*

## At a glance

**End result.** `src/penniless/domain.py` holds a frozen, slotted dataclass `Transaction(account, started_on, description, amount: Decimal)`. It is a validated value object: it refuses floats, NaN, `datetime`s and blank accounts. It carries one documented convention: `amount` is the change to *this account's* balance in SEK, fee included, negative = money out. The domain imports nothing from the project or from third-party libraries (D3), so every later layer can depend on it. Tests in `tests/test_domain.py` pin the convention, including the real transfer pairs from `data-sources.md`.

**Route.**
1. **S1 — A frozen value object:** refresh `@dataclass(frozen, slots)`, learn value object vs entity, build `Transaction`.
2. **S2 — Money as `Decimal` and one sign convention:** why floats are banned, how a sign rule makes transfers visible, executable examples.
3. **S3 — Invariants in `__post_init__`:** make an invalid `Transaction` impossible to build, and see what the type checker can't catch.

**Concepts you'll learn.**

| Concept | One-line meaning | Introduced in |
|---|---|---|
| Value object | Defined only by its values; immutable; equal values are interchangeable | S1 |
| Entity | Has an identity that survives changes to its values | S1 |
| `frozen` / `slots` | No assignment after creation / no `__dict__`, so no stray attributes | S1 |
| Equality ≠ identity | Two equal `Transaction`s can be two real purchases | S1 |
| Exact decimal money | `Decimal` from strings, never from floats | S2 |
| Normalize at the edge | Adapters convert source quirks; the core sees one convention | S2 |
| Invariant / always-valid object | The constructor refuses bad state, so no code downstream re-checks it | S3 |
| Static vs runtime checks | ty catches what's typed; `__post_init__` catches what arrives as `Any` | S3 |

**Progress**
- [ ] S1 — A frozen value object
- [ ] S2 — Money as `Decimal` and one sign convention
- [ ] S3 — Invariants in `__post_init__`

## Decisions & assumptions

Agreed in discussion (2026-11-22):

- **Stdlib frozen dataclass, not Pydantic or NamedTuple.** The core has no dependencies. You write the validation yourself, which teaches more. Parsing libraries, if any, belong in adapters.
- **Fields:** `account: str`, `started_on: date`, `description: str`, `amount: Decimal`.
- **`account` comes from ingest config, never from the file**, and is per account, not per card. SEB credit `Inbetalning` rows have no card, so `seb-credit-1111` would not work. Example IDs: `revolut-a`, `seb-debit`, `seb-credit`. Who a card belongs to stays an open question (`data-sources.md`).
- **`started_on` = when the transaction started**, not when the bank posted it. Mapping: Revolut `Started Date` (date part), SEB credit `Datum` (not `Bokfört`), SEB debit `Value date` (not `Booking date`). Chosen over `transaction_date` (standard but repetitive), `initiated_on` (implies the owner acted, which is wrong for incoming money), `registered_on` (reads as posting) and `start_date` (collides with date-range filters). It pairs naturally with a later `completed_on`.
- **`amount` = change to this account's balance, from the owner's point of view; negative = money out.** Adapters flip SEB credit's sign, so a purchase is negative and a payment or refund is positive.
- **Fees are folded into `amount`.** Revolut `-153.21` with fee `1.53` becomes `-154.74`. The fee is an unavoidable part of the cost. The raw `Fee` will be kept in bronze (step 15).
- **All amounts are SEK; no `currency` field and no `Money` type.** Every account the owner has is in SEK. A foreign purchase still lands as SEK (SEB's `Utl. belopp` is extra information and stays in bronze), and a Revolut export is in the account's currency. A currency field would always read `"SEK"`, and a `Money` type would guard against a mix that can't happen, which is scaffolding ahead of need (D4). Instead, **adapters reject any row whose currency isn't SEK** (Revolut's `Currency` column at step 7; SEB credit's `Belopp` is always SEK, and its `Valuta` only describes the purchase, so nothing to check there). If a non-SEK account ever appears (e.g. a Revolut EUR pocket), that error is the moment to introduce `Money(amount, currency)`.
- **Only settled transactions; pending is deferred to step 18.** The Revolut parser (step 7) drops `PENDING` and `REVERTED` rows. At step 18, when D7 reconciliation exists, add `pending: bool` and let "changed rows are updated" turn a pending row into a completed one. Before that, check whether foreign-currency pending rows change their amount (open question in `data-sources.md`).
- **No `kind` / transfer flag on `Transaction`.** The sign can't tell the kind (a refund is positive but not income; a card-bill payment is positive on the credit account but is a transfer). Being a transfer only shows when two accounts are compared. Derived at steps 22–25, never parsed.
- **Value equality, and "equal ≠ same transaction".** Two identical `-38.00` tickets on one day are equal objects. Identity is the Open dedup question (step 17). Until then, never put `Transaction`s in a `set` or use them as dict keys.
- **No quantizing.** `Decimal("-849.000") == Decimal("-849.00")` and the two hash the same. Rounding floats is the adapter's job.
- **Architecture:** the sign/fee/date/currency rule is decided as **D8 — One money convention in the core** in `architecture.md`. This plan applies it to the concrete fields above.
- **Assumed:** you know pytest basics (`assert`, `pytest.raises`, `parametrize`) and type hints. Dataclasses get a short refresher, mostly on `slots` and `__post_init__`.
- **Out of scope:** pending rows (step 18), `kind` (step 22), merchant key (step 27), a transaction ID / dedup identity (step 17), person attribution, multiple currencies / a `Money` value object, property-based tests.

## Before you start

- `uv run pytest` → `1 passed` (the smoke test from step 3).
- `uv run ty check` → `All checks passed!`
- `python --version` inside the venv is 3.14 (verified: 3.14.8).
- `sandbox/` is already in `.gitignore`.

Run sandbox files with `uv run python sandbox/transaction-model/<file>.py`.

---

## S1 — A frozen value object

**Goal:** a `Transaction` you can build, can't change, and whose equality you understand.

### Concept

**Value object vs entity.** An *entity* has an identity that outlives its data: a bank account stays the same account when its balance changes. A *value object* **is** its data: `5000 SEK` is `5000 SEK`, and any two of them are interchangeable. You never "change" one; you make a new one.

A parsed transaction is a value: "this account, this day, this text, this amount". Making it immutable buys you something concrete. A service that receives it can't change it behind your back, so it can be passed around freely and compared safely. Once storage gives transactions an identity (step 17), the repository may wrap or key them. The value itself stays a value.

**The catch, specific to this data:** two real purchases can have identical values. `data-sources.md` records two `-38.00` transit tickets on the same day. With a date-only `started_on` they produce **equal** `Transaction`s. Value equality answers "do these hold the same data?", not "is this the same purchase?". The second question is identity, which stays Open until step 17. Practical rule: keep transactions in lists, never in sets or as dict keys.

**Dataclass refresher.**
- `@dataclass` generates `__init__`, `__repr__` and `__eq__` from the annotated fields.
- `frozen=True` makes `__setattr__` raise `FrozenInstanceError`. Because the object can't change, it also gets a `__hash__`, so it *can* go in a set. That's exactly the trap above.
- `slots=True` stores fields in fixed slots instead of a per-instance `__dict__`. You can't add an attribute that isn't a field, so a typo like `t.ammount = …` fails, and each object is smaller and slightly faster to access. With `frozen=True` assignment is already blocked; `slots` adds the smaller footprint and blocks setting a stray attribute through `object.__setattr__`.
- `dataclasses.replace(obj, field=new)` builds a modified copy. That is how you "change" a value object.

### Try it — sandbox
`sandbox/transaction-model/s1_dataclass.py`
```python
from dataclasses import FrozenInstanceError, dataclass, replace
from decimal import Decimal


@dataclass
class Plain:
    description: str
    amount: Decimal


@dataclass(slots=True)
class Slotted:
    description: str
    amount: Decimal


@dataclass(frozen=True, slots=True)
class Ticket:
    description: str
    amount: Decimal


# 1. A plain dataclass: mutable, and it accepts any new attribute
p = Plain("Transit", Decimal("-38.00"))
p.amount = Decimal("0")
p.ammount = Decimal("1")  # typo: silently creates a new attribute
print("1 plain:", p, "| has __dict__:", hasattr(p, "__dict__"))

# 2. slots=True: no __dict__, so a typo'd attribute is an error
s = Slotted("Transit", Decimal("-38.00"))
print("2 slots:", Slotted.__slots__, "| has __dict__:", hasattr(s, "__dict__"))
try:
    s.ammount = Decimal("1")
except AttributeError as e:
    print("2 slots, typo:", type(e).__name__, "-", e)

# 3. frozen=True: any assignment is an error
t = Ticket("Transit", Decimal("-38.00"))
try:
    t.amount = Decimal("0")
except FrozenInstanceError as e:
    print("3 frozen:", type(e).__name__, "-", e)
print("3 replace:", replace(t, amount=Decimal("-40.00")), "| original:", t)

# 4. Value equality: two real tickets, same day, same price
first, second = (
    Ticket("Transit", Decimal("-38.00")),
    Ticket("Transit", Decimal("-38.00")),
)
print("4 equal:", first == second, "| same object:", first is second)
print("4 in a list:", len([first, second]), "| in a set:", len({first, second}))
```
Run: `uv run python sandbox/transaction-model/s1_dataclass.py` → expect:
```
1 plain: Plain(description='Transit', amount=Decimal('0')) | has __dict__: True
2 slots: ('description', 'amount') | has __dict__: False
2 slots, typo: AttributeError - 'Slotted' object has no attribute 'ammount' and no __dict__ for setting new attributes
3 frozen: FrozenInstanceError - cannot assign to field 'amount'
3 replace: Ticket(description='Transit', amount=Decimal('-40.00')) | original: Ticket(description='Transit', amount=Decimal('-38.00'))
4 equal: True | same object: False
4 in a list: 2 | in a set: 1
```
Line 1 shows the typo went through silently: `p.ammount` exists now, and `repr` doesn't show it. The last line is the bug you're guarding against: a set silently lost a real purchase.

Experiments:
1. Run `uv run ty check sandbox/transaction-model/s1_dataclass.py`. Predict first: which of the three deliberate mistakes does ty flag? (Verified: all three, the two `ammount` typos as `missing-attribute` and the frozen assignment as `invalid-assignment`. The type checker catches these before runtime; the runtime errors are the safety net for untyped code.)
2. Add `eq=False` to `Ticket`. Predict `first == second` and the set size. (Verified: `False`, `2`. Equality falls back to "same object", which is what an entity does. Why is that still wrong for us?)
3. Put a `list` field into `Ticket` and call `hash(t)`. What does "frozen" really promise?

### Apply it — in the app
Files: `src/penniless/domain.py` (new), `tests/test_domain.py` (new), `tests/test_import.py` (delete)

1. **S1.1** Create `src/penniless/domain.py` with a frozen, slotted `Transaction`:
   ```python
   class Transaction:
       account: str
       started_on: date
       description: str
       amount: Decimal
   ```
   Give it a docstring that states what each field *means*: the mapping for `started_on`, the sign and fee rule for `amount` (and that it's SEK), where `account` comes from. That docstring is where a future parser author looks first. Imports: stdlib only.
2. **S1.2** Write tests in `tests/test_domain.py`:
   - `test_builds_a_transaction`: build one from Revolut-like values and assert each field reads back. (This is the roadmap's step 4 check.)
   - `test_is_immutable`: assigning to `amount` raises `FrozenInstanceError`.
   - `test_equal_values_are_equal`: two transactions built from the same values compare equal.
   - `test_identical_purchases_both_survive_in_a_list`: two identical `-38.00` tickets in a list → `len == 2`, and they are `==`. This documents "equal ≠ same transaction".
3. **S1.3** Delete `tests/test_import.py`. Importing `penniless.domain` in the new tests already proves the package imports.

<details><summary>Hint for S1.2: less repetition</summary>
Most tests need "a valid transaction, except for one field". A module-level helper that returns one valid `Transaction`, combined with `dataclasses.replace(...)`, keeps each test to one line of setup. `replace` runs `__init__`, so in S3 it also runs your validation.
</details>

### Done when
- [ ] `uv run pytest` passes with the four tests above (and no `test_import.py`).
- [ ] `uv run ty check` passes.
- [ ] `domain.py` imports nothing outside the standard library.

### Checkpoint 🛑
1. Why is `Transaction` hashable at all, and why is that dangerous here?
   <details><summary>Answer</summary>frozen + eq makes dataclasses generate <code>__hash__</code> from the fields, so a set or dict accepts it. But equal values aren't the same purchase (two −38.00 tickets), so a set would silently merge them and the spend total would be wrong.</details>
2. If `Transaction` were mutable, what bug could the ingest service (step 8) or the categorizer (step 29) introduce?
   <details><summary>Answer</summary>Any code holding a reference could change it in place, e.g. a "cleanup" that rewrites <code>description</code> or flips a sign, and every other holder of that object (repository list, report) would see the change without knowing who made it.</details>
3. What does `slots=True` add on top of `frozen=True`?
   <details><summary>Answer</summary>No per-instance <code>__dict__</code>: smaller objects, and even a deliberate <code>object.__setattr__(t, "extra", …)</code> can't attach a stray attribute. Normal assignment is already blocked by frozen.</details>

**Stop here if** you want a break: the app is green, and the model exists. **Re-read** "The catch" in the concept if question 1 felt shaky.

---

## S2 — Money as `Decimal` and one sign convention

**Goal:** understand why money is `Decimal`, and pin the sign and fee convention with executable examples.

### Concept

**Floats can't represent most decimal fractions.** `0.1` is stored as the nearest binary fraction, so `0.1 + 0.2 != 0.3`. In money code that shows up as totals that are off by 0.00000001 and comparisons that fail. `Decimal` stores decimal digits exactly. It's exact only if you **build it from a string** (`Decimal("0.1")`). `Decimal(0.1)` faithfully copies the float's binary error.

This is not theoretical here: `openpyxl` returns SEB credit amounts as floats like `5595.030000000001`. The fix belongs in the **adapter**, at the edge: `Decimal(str(round(x, 2)))`. The core never sees a float. S3 enforces that.

**Scale doesn't matter for equality.** SEB debit writes `-849.000`, Revolut `-849.00`. As `Decimal` they are equal and hash the same, so nothing has to be quantized. Only `str()` shows the difference.

**One sign convention makes transfers visible.** Each source has its own sign rule. If every adapter converts to "change to this account's balance, negative = money out", the two sides of a transfer between your own accounts sum to zero across two accounts. That's exactly what pair matching (step 24) looks for:

| Real event | Account | In the file | Domain `amount` |
|---|---|---|---|
| Top up Revolut from SEB card …1111 | `revolut-a` | `Deposit` `Top-up by *1111` **+5000.00** | **+5000.00** |
| | `seb-credit` | `REVOLUT**1111*` **5000.00** | **−5000.00** (flipped) |
| Pay the card bill | `seb-debit` | `SEB KORT BANK AB` **−12000.000** | **−12000.000** |
| | `seb-credit` | `Inbetalning` **−12000.00** | **+12000.00** (flipped) |
| Refund at a shop | `seb-credit` | **−24.80** | **+24.80** (flipped) |
| Revolut purchase with a fee | `revolut-a` | Amount **−153.21**, Fee **1.53** | **−154.74** (fee folded in) |

The refund and card-bill rows also show why `kind` isn't derived from the sign: both are positive and neither is income.

### Try it — sandbox
`sandbox/transaction-model/s2_decimal.py`
```python
from decimal import Decimal

print("1 float:  ", 0.1 + 0.2)
print("1 Decimal:", Decimal("0.1") + Decimal("0.2"))

print("2 from float:", Decimal(0.1))
print("2 from str:  ", Decimal("0.1"))

cell = 5595.030000000001  # what openpyxl hands back for an SEB amount
print("3 raw cell:   ", Decimal(cell))
print("3 at the edge:", Decimal(str(round(cell, 2))))

seb, other = Decimal("-849.000"), Decimal("-849.00")
print(
    "4 equal:",
    seb == other,
    "| same hash:",
    hash(seb) == hash(other),
    "| str:",
    seb,
    other,
)

amount, fee = Decimal("-153.21"), Decimal("1.53")
print("5 fee folded in:", amount - fee)
print("5 sum:", sum([Decimal("-237.00"), Decimal("5000.00"), amount - fee]))

nan = Decimal("NaN")
print(
    "6 NaN == NaN:",
    nan == nan,
    "| finite:",
    nan.is_finite(),
    Decimal("Infinity").is_finite(),
)
print("7 Decimal vs float:", Decimal("0.1") == 0.1, Decimal("0.5") == 0.5)
```
Run: `uv run python sandbox/transaction-model/s2_decimal.py` → expect:
```
1 float:   0.30000000000000004
1 Decimal: 0.3
2 from float: 0.1000000000000000055511151231257827021181583404541015625
2 from str:   0.1
3 raw cell:    5595.030000000000654836185276508331298828125
3 at the edge: 5595.03
4 equal: True | same hash: True | str: -849.000 -849.00
5 fee folded in: -154.74
5 sum: 4608.26
6 NaN == NaN: False | finite: False False
7 Decimal vs float: False True
```
Line 6 is why S3 rejects NaN: a value that isn't equal to itself breaks equality, dedup and totals. Line 7 shows a comparison with a float that only *sometimes* works (0.5 is exact in binary, 0.1 isn't). That's why floats are banned rather than tolerated.

Experiments:
1. Predict `round(2.675, 2)` before running it. (Verified: `2.67`, because the float is really 2.67499…). SEB's values are already two-decimal amounts with tiny noise, so `round(x, 2)` is right for them, but this is why rounding stays in the adapter, next to a test with the real cell values.
2. Predict `sum([])` and `sum([], Decimal("0"))`. Which one would you want in a report of an empty month?

### Apply it — in the app
Files: `src/penniless/domain.py`, `tests/test_domain.py`

1. **S2.1** Make sure the `Transaction` docstring states the convention in full: sign, fee folded in, always SEK, the `started_on` mapping per source. If the docstring and the table above disagree, fix the docstring.
2. **S2.2** Write tests in `tests/test_domain.py`:
   - `test_amount_scale_does_not_affect_equality`: two transactions that differ only in `-849.000` vs `-849.00` are equal.
   - `test_amounts_sum_exactly`: summing `Decimal("0.10")` three times (via `sum(..., Decimal("0"))` over transaction amounts) equals `Decimal("0.30")`.
   - `test_transfer_pairs_net_to_zero`: parametrized over the two transfer rows of the table. Build both sides as `Transaction`s with their **domain** amounts; assert they're on different accounts and their amounts sum to zero.
3. **S2.3** Read the parametrized test out loud. It doesn't test logic yet (there is none). It's **executable documentation**: at step 7 and 19, the parsers' fixture tests must produce exactly these domain values. Add a comment saying so.

<details><summary>Hint for S2.2: parametrize shape</summary>
One case per pair: <code>pytest.param(first_side, second_side, id="revolut-topup")</code>, where each side is a small tuple <code>(account, amount_str)</code>. Build the transactions inside the test with your S1 helper and <code>replace</code>.
</details>

### Done when
- [ ] `uv run pytest` passes, including both `test_transfer_pairs_net_to_zero` cases.
- [ ] The `Transaction` docstring states sign, fee, SEK and `started_on` mapping.
- [ ] `uv run ty check` passes.

### Checkpoint 🛑
1. Where exactly should `Decimal(str(round(x, 2)))` live, and why not in `Transaction`?
   <details><summary>Answer</summary>In the SEB credit adapter, because the float is a quirk of that source's reader (openpyxl). If <code>Transaction</code> accepted floats and rounded them, every adapter would get silent rounding, and a bad parse (wrong column, a float that isn't money) would be hidden instead of failing.</details>
2. Revolut charged a 1.53 fee on a top-up of +5000. With the fee folded in, what does pair matching see, and which later decision has to handle it?
   <details><summary>Answer</summary>+4998.47 on Revolut vs −5000.00 on SEB credit: the pair no longer sums to zero. Step 23 (the matching rule: amount tolerance) has to decide whether a small difference still counts as a transfer.</details>
3. Why isn't "amount > 0" a good rule for income?
   <details><summary>Answer</summary>Refunds and card-bill payments on the credit account are positive too, and a Revolut top-up is positive but a transfer. Kind needs context (counterpart account, description rules), which is why it's derived at step 22, not stored by parsers.</details>

**Stop here if** the convention table makes sense to you: S3 is independent. **Re-read** the table if question 3 felt shaky.

---

## S3 — Invariants in `__post_init__`

**Goal:** an invalid `Transaction` can't be built; parser bugs fail loudly at the point of construction.

### Concept

An **invariant** is a rule that's true for every instance, always. If the constructor enforces it, nothing downstream has to re-check it: the repository, services and reports can trust any `Transaction` they get. This is the "always-valid domain object" idea, and it's why bad data from a parser fails at the parser instead of as a wrong number in a report three steps later.

**Why not just trust the type hints?** ty checks *your* code, where types are known. But data from files arrives as `Any`. `csv` gives `str`, and `openpyxl` cells are typed loosely, so ty can't see a float flowing into `amount`. And some wrong values have the *right* type: `datetime` is a subclass of `date`, so ty accepts it, yet `date(2026, 10, 1) == datetime(2026, 10, 1)` is `False` and `<` between them raises. Runtime checks cover exactly the gap the type checker can't see.

**`__post_init__`** runs right after the generated `__init__`. It's the hook for validation. In a frozen class you **can't assign** there (`self.account = self.account.strip()` raises `FrozenInstanceError`). The workaround, `object.__setattr__(self, …)`, exists, but here **reject, don't repair**: a blank or padded account means an adapter or the config is wrong, and silently fixing it hides that.

Use `TypeError` for "wrong kind of thing" (float, datetime) and `ValueError` for "right kind, bad value" (NaN, blank account), as the stdlib does.

Rules for `Transaction`:

| Field | Rule | Error |
|---|---|---|
| `account` | non-empty, not just whitespace | `ValueError` |
| `started_on` | a `date` but **not** a `datetime` | `TypeError` |
| `description` | any `str`, empty allowed (don't guess what a source may leave blank) | none |
| `amount` | a `Decimal` (not `float`, not `int`) | `TypeError` |
| `amount` | finite (no NaN / Infinity); zero is allowed | `ValueError` |

### Try it — sandbox
`sandbox/transaction-model/s3_post_init.py`
```python
from collections.abc import Callable
from dataclasses import FrozenInstanceError, dataclass
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class Payment:
    account: str
    paid_on: date
    amount: Decimal

    def __post_init__(self) -> None:
        if not self.account.strip():
            raise ValueError(f"account must not be blank, got {self.account!r}")
        if isinstance(self.paid_on, datetime) or not isinstance(self.paid_on, date):
            raise TypeError(
                f"paid_on must be a date, got {type(self.paid_on).__name__}"
            )
        if not isinstance(self.amount, Decimal):
            raise TypeError(
                f"amount must be a Decimal, got {type(self.amount).__name__}"
            )
        if not self.amount.is_finite():
            raise ValueError(f"amount must be finite, got {self.amount}")


def attempt(label: str, build: Callable[[], Payment]) -> None:
    try:
        print(f"{label:<9} ok:", build())
    except (TypeError, ValueError) as e:
        print(f"{label:<9} {type(e).__name__}: {e}")


day = date(2026, 10, 1)
attempt("valid", lambda: Payment("revolut-a", day, Decimal("-237.00")))
attempt("float", lambda: Payment("revolut-a", day, 5595.030000000001))  # ty: ignore[invalid-argument-type]
attempt("nan", lambda: Payment("revolut-a", day, Decimal("NaN")))
attempt("blank", lambda: Payment("  ", day, Decimal("1")))
attempt(
    "datetime",
    lambda: Payment("revolut-a", datetime(2026, 10, 1, 18, 48, 18), Decimal("1")),
)

# Why reject datetime? It IS a date (subclass), but it doesn't behave like one:
d, dt = date(2026, 10, 1), datetime(2026, 10, 1)
print(
    "isinstance(datetime, date):", isinstance(dt, date), "| date == datetime:", d == dt
)
try:
    print(d < dt)
except TypeError as e:
    print("date < datetime:", type(e).__name__, "-", e)


# __post_init__ in a frozen class cannot assign:
@dataclass(frozen=True, slots=True)
class Normalizing:
    account: str

    def __post_init__(self) -> None:
        self.account = self.account.strip()


try:
    Normalizing(" revolut-a ")
except FrozenInstanceError as e:
    print("normalize in frozen:", type(e).__name__, "-", e)
```
Run: `uv run python sandbox/transaction-model/s3_post_init.py` → expect:
```
valid     ok: Payment(account='revolut-a', paid_on=datetime.date(2026, 10, 1), amount=Decimal('-237.00'))
float     TypeError: amount must be a Decimal, got float
nan       ValueError: amount must be finite, got NaN
blank     ValueError: account must not be blank, got '  '
datetime  TypeError: paid_on must be a date, got datetime
isinstance(datetime, date): True | date == datetime: False
date < datetime: TypeError - '<' not supported between instances of 'datetime.date' and 'datetime.datetime'
normalize in frozen: FrozenInstanceError - cannot assign to field 'account'
```

Experiments:
1. Remove the `# ty: ignore[...]` comment and run `uv run ty check sandbox/transaction-model/s3_post_init.py`. Predict: which bad calls does ty flag? (Verified: the float, but **not** the datetime, since a subclass is a valid argument, and the `Normalizing` assignment as `invalid-assignment`.) That one line of output is the whole argument for runtime checks.
2. Swap the order of the two `isinstance` checks on `paid_on` to `not isinstance(…, date) or isinstance(…, datetime)`. Does the behavior change? Then remove the `datetime` part and predict the `datetime` row.
3. Comment out the `is_finite` check and predict `Payment("a", d, Decimal("NaN")) == Payment("a", d, Decimal("NaN"))`. (Verified: `False`, even if both use the *same* `Decimal("NaN")` object.)

### Apply it — in the app
Files: `src/penniless/domain.py`, `tests/test_domain.py`

1. **S3.1** Add `__post_init__` to `Transaction` enforcing the rules in the table. Error messages should name the field and show the bad value; a parser author will read them.
2. **S3.2** Write tests (one parametrized test for each error type works well):
   - `test_rejects_wrong_types`: cases `amount=float`, `amount=int`, `started_on=datetime` → `TypeError`.
   - `test_rejects_bad_values`: cases `amount=NaN`, `amount=Infinity`, `account=""`, `account="   "` → `ValueError`.
   - `test_allows_zero_amount_and_empty_description`: both build fine.
   - Use `pytest.raises(..., match="amount")` (or the field name) so a test fails if the *wrong* rule fires.
3. **S3.3** Run `uv run ty check`. Deliberately wrong arguments in tests get flagged. Silence each one with `# ty: ignore[invalid-argument-type]` on that line, not with a file-wide ignore: each suppression then documents "this is intentional".

<details><summary>Hint for S3.1: keeping it readable</summary>
Five checks in one method gets long. Small module-level helpers (e.g. one that checks an amount) keep <code>__post_init__</code> a readable list of rules.
</details>

<details><summary>Hint for S3.2: do you need ty: ignore with replace?</summary>
Check what ty says when you pass a float via <code>dataclasses.replace(valid, amount=1.5)</code> versus the constructor directly. Use whichever form the test reads best in, and only add ignores ty actually asks for.
</details>

### Done when
- [ ] `uv run pytest` passes, with every rule in the table covered by at least one case.
- [ ] `uv run ty check` passes, with ignores only on intentionally wrong lines.
- [ ] `Transaction(…, amount=5595.03, …)` raises `TypeError` in a REPL (`uv run python`).

### Checkpoint 🛑
1. Why reject `int` amounts even though ints are exact?
   <details><summary>Answer</summary>One simple rule ("money is Decimal") is easier to trust than a list of exceptions. An int in <code>amount</code> most likely means a parser skipped its conversion step, so it should fail there.</details>
2. ty already checks types. Name the two ways a wrong value still reaches `Transaction` in this project.
   <details><summary>Answer</summary>(1) Values that arrive untyped from file readers (<code>Any</code> from openpyxl, strings from csv that someone forgot to convert). (2) Values of a valid subtype that misbehave: <code>datetime</code> passes as a <code>date</code>.</details>
3. Why "reject, don't repair" for `"sek"`?
   <details><summary>Answer</summary>Repairing hides which adapter produced bad data, and the next quirk (say <code>"kr"</code>) would need another repair rule in the core. Rejecting keeps source knowledge in the adapters and makes the bug visible where it is.</details>

**Stop here:** the plan is complete, and `Transaction` is ready for steps 5–9. **Re-read** the "why not just trust the type hints" paragraph if question 2 felt shaky.

---

## Where this leaves you

You can explain the difference between a value object and an entity, why equal transactions aren't necessarily the same transaction, why money is a `Decimal` built from strings, and why some invariants need runtime checks even with a type checker. The app has a validated `Transaction` with one documented convention, which steps 5–9 build on:

- **Step 5** (`TransactionRepository` port) stores and returns `Transaction`s. Remember: a list, not a set.
- **Step 7** (Revolut parser) is where the convention gets applied: fee folded in, `PENDING`/`REVERTED` dropped, non-SEK rows rejected, `Started Date` → `started_on`, strings → `Decimal`. Its fixture tests should reproduce the S2 table values.
- **Step 17** answers the identity question that S1 left open.
- **Step 18** adds `pending: bool` (deferred here).
- **Steps 22–25** derive kind and transfers from the convention S2 pinned.
- **A non-SEK account**, if one ever appears, is the trigger for a `Money(amount, currency)` value object. Until then, the adapters' SEK check is the guard.

## Pitfalls

- **`Decimal(some_float)`.** It copies the binary error (`5595.0300000000006548…`). Convert via `str` (after `round` for openpyxl cells) in the adapter.
- **Putting `Transaction`s in a set or using them as dict keys.** Identical real purchases collapse silently. Use lists until step 17 gives identity.
- **Trusting `isinstance(x, date)`.** A `datetime` passes. Check for `datetime` explicitly.
- **Assigning in a frozen `__post_init__`.** It raises `FrozenInstanceError`. Here, reject bad input instead of normalizing it.
- **Inferring kind from the sign.** Refunds and card-bill payments are positive and aren't income.
- **Real data in tests.** Fixtures and test values are made up (roadmap rule). Never paste values from a real statement.

## Further reading

- `dataclasses`: https://docs.python.org/3/library/dataclasses.html. The sections on `frozen`, `slots`, `__post_init__` and `replace`.
- `decimal`: https://docs.python.org/3/library/decimal.html. The quick-start tour shows the float vs string constructor difference.
- Martin Fowler, *ValueObject*: https://martinfowler.com/bliki/ValueObject.html. A short essay on value objects vs reference objects.

## Notes & log

*Append dated notes, questions and deviations here.*
