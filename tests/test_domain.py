"""Tests for the core types."""

import random
import re
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from itertools import permutations

import pytest

from penniless.domain import (
    ExportRow,
    IngestedExport,
    Merchant,
    SourceRow,
    Transaction,
    TransferPair,
    check_merchant_list,
    match_transfers,
    merchant_key,
)


def make_transaction() -> Transaction:
    """Build one valid transaction. Tests change single fields."""
    return Transaction(
        account="account-a",
        started_on=date(2026, 10, 1),
        description="Transit",
        amount=Decimal("-38.00"),
        identity_key="2026-10-01 08:02:11|Card Payment|-38.00|0.00|1",
        source_row=SourceRow(sha256="a" * 64, line=2),
    )


def test_rejects_datetime_as_started_on() -> None:
    """A datetime is a kind of date, but the constructor raises TypeError."""
    with pytest.raises(TypeError, match="started_on"):
        replace(
            make_transaction(), started_on=datetime(2026, 10, 1, 18, 48, 18, tzinfo=UTC)
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("amount", Decimal("NaN"), id="nan"),
        pytest.param("amount", Decimal("Infinity"), id="infinity"),
        pytest.param("amount", Decimal("1.005"), id="three-decimal-places"),
        pytest.param("amount", Decimal("1E+16"), id="amount-at-limit"),
        pytest.param("amount", Decimal("-1E+16"), id="negative-amount-at-limit"),
        pytest.param("amount", Decimal("1E+30"), id="amount-above-precision"),
        pytest.param("account", "", id="empty-account"),
        pytest.param("account", "   ", id="blank-account"),
        pytest.param("identity_key", "", id="empty-identity-key"),
        pytest.param("identity_key", " \t", id="blank-identity-key"),
    ],
)
def test_rejects_bad_values(field: str, value: object) -> None:
    """A value of the correct type with bad content raises ValueError.

    The message names the field.
    """
    with pytest.raises(ValueError, match=field):
        replace(make_transaction(), **{field: value})


def test_allows_zero_amount_and_empty_description() -> None:
    """A zero amount and an empty description are valid."""
    t = replace(make_transaction(), amount=Decimal(0), description="")

    assert t.amount == Decimal(0)
    assert t.description == ""


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        pytest.param(Decimal("12.3"), "12.30", id="one-decimal-place"),
        pytest.param(Decimal(5000), "5000.00", id="no-decimal-places"),
        pytest.param(Decimal("1.000"), "1.00", id="trailing-zero"),
        pytest.param(Decimal("1E+2"), "100.00", id="positive-exponent"),
        pytest.param(
            Decimal("1234567890123456.78" + "0" * 25),
            "1234567890123456.78",
            id="many-trailing-zeros",
        ),
    ],
)
def test_stores_amount_with_two_decimal_places(amount: Decimal, expected: str) -> None:
    """An amount is valid if its value has at most 2 decimal places.

    The text of the amount can show fewer decimal places, or more decimal
    places if they are zeros. The constructor stores the same value with
    exactly 2 decimal places.
    """
    t = replace(make_transaction(), amount=amount)

    assert str(t.amount) == expected
    assert t.amount.as_tuple().exponent == -2


@pytest.mark.parametrize(
    "amount",
    [
        pytest.param(Decimal("9999999999999999.99"), id="largest"),
        pytest.param(Decimal("-9999999999999999.99"), id="smallest"),
    ],
)
def test_allows_amount_just_below_limit(amount: Decimal) -> None:
    """An amount is valid if its absolute value is less than 10^16."""
    t = replace(make_transaction(), amount=amount)

    assert t.amount == amount


def test_transactions_from_different_sources_are_equal() -> None:
    """Equality ignores the source. Each other field still counts."""
    t = make_transaction()
    from_other_export = replace(t, source_row=SourceRow(sha256="b" * 64, line=7))

    assert from_other_export == t
    assert hash(from_other_export) == hash(t)
    assert replace(from_other_export, description="Transit SL") != t


SHA256_OF_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def make_export() -> IngestedExport:
    """Build one valid ingested export. Tests change single fields."""
    return IngestedExport(
        sha256=SHA256_OF_ABC,
        name="revolut-export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="revolut-a",
        source="Revolut CSV",
    )


def test_ingested_export_allows_a_time_zone_other_than_utc() -> None:
    """Any time zone is valid. The time stays the same."""
    stockholm_winter = timezone(timedelta(hours=1))
    ingested_at = datetime(2026, 12, 17, 11, 0, tzinfo=stockholm_winter)

    export = replace(make_export(), ingested_at=ingested_at)

    assert export.ingested_at == datetime(2026, 12, 17, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("sha256", b"ab" * 32, id="sha256-bytes"),
        pytest.param("name", None, id="name-none"),
        pytest.param("account", None, id="account-none"),
        pytest.param("source", None, id="source-none"),
        pytest.param("ingested_at", date(2026, 12, 17), id="ingested-at-date"),
        pytest.param("ingested_at", "2026-12-17T10:00:00+00:00", id="ingested-at-str"),
    ],
)
def test_ingested_export_rejects_wrong_kinds(field: str, value: object) -> None:
    """A value of the wrong type raises TypeError. The message names the field."""
    with pytest.raises(TypeError, match=field):
        replace(make_export(), **{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("sha256", "", id="empty-sha256"),
        pytest.param("sha256", SHA256_OF_ABC[:-1], id="sha256-too-short"),
        pytest.param("sha256", SHA256_OF_ABC + "0", id="sha256-too-long"),
        pytest.param("sha256", SHA256_OF_ABC.upper(), id="sha256-uppercase"),
        pytest.param("sha256", "g" * 64, id="sha256-not-hexadecimal"),
        pytest.param("sha256", SHA256_OF_ABC[:-1] + "\n", id="sha256-newline"),
        pytest.param("name", "", id="empty-name"),
        pytest.param("name", "   ", id="blank-name"),
        pytest.param("account", "", id="empty-account"),
        pytest.param("account", "   ", id="blank-account"),
        pytest.param("source", "", id="empty-source"),
        pytest.param("source", "   ", id="blank-source"),
        pytest.param(
            "ingested_at",
            datetime.fromisoformat("2026-12-17T10:00:00"),
            id="ingested-at-no-time-zone",
        ),
    ],
)
def test_ingested_export_rejects_bad_values(field: str, value: object) -> None:
    """A value of the correct type with bad content raises ValueError.

    The message names the field.
    """
    with pytest.raises(ValueError, match=field):
        replace(make_export(), **{field: value})


def test_export_row_keeps_the_cells_in_column_order() -> None:
    """The cells keep their text and the order of the columns."""
    export_row = ExportRow(line=2, cells={"Type": "Deposit", "Amount": " 5000.00 "})

    assert export_row.line == 2
    assert list(export_row.cells.items()) == [
        ("Type", "Deposit"),
        ("Amount", " 5000.00 "),
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("line", True, id="line-bool"),
        pytest.param("line", 2.0, id="line-float"),
        pytest.param("line", "2", id="line-str"),
        pytest.param("cells", [("Type", "Deposit")], id="cells-list"),
        pytest.param("cells", {1: "Deposit"}, id="cells-column-int"),
        pytest.param("cells", {"Type": None}, id="cells-text-none"),
    ],
)
def test_export_row_rejects_wrong_kinds(field: str, value: object) -> None:
    """A value of the wrong type raises TypeError. The message names the field."""
    with pytest.raises(TypeError, match=field):
        replace(ExportRow(line=2, cells={}), **{field: value})


@pytest.mark.parametrize("line", [0, -1])
def test_export_row_rejects_a_line_before_the_first(line: int) -> None:
    """The first line of a file is line 1."""
    with pytest.raises(ValueError, match="line"):
        ExportRow(line=line, cells={})


def test_source_row_keeps_its_export_and_line() -> None:
    """A source row names the export by its sha256 and the row by its line."""
    source = SourceRow(sha256=SHA256_OF_ABC, line=2)

    assert source.sha256 == SHA256_OF_ABC
    assert source.line == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("sha256", b"ab" * 32, id="sha256-bytes"),
        pytest.param("sha256", None, id="sha256-none"),
        pytest.param("line", True, id="line-bool"),
        pytest.param("line", 2.0, id="line-float"),
        pytest.param("line", "2", id="line-str"),
    ],
)
def test_source_row_rejects_wrong_kinds(field: str, value: object) -> None:
    """A value of the wrong type raises TypeError. The message names the field."""
    with pytest.raises(TypeError, match=field):
        replace(SourceRow(sha256=SHA256_OF_ABC, line=2), **{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("sha256", "", id="empty-sha256"),
        pytest.param("sha256", SHA256_OF_ABC[:-1], id="sha256-too-short"),
        pytest.param("sha256", SHA256_OF_ABC.upper(), id="sha256-uppercase"),
        pytest.param("line", 0, id="line-zero"),
        pytest.param("line", -1, id="line-negative"),
    ],
)
def test_source_row_rejects_bad_values(field: str, value: object) -> None:
    """A value of the correct type with bad content raises ValueError.

    The message names the field.
    """
    with pytest.raises(ValueError, match=field):
        replace(SourceRow(sha256=SHA256_OF_ABC, line=2), **{field: value})


DAY = date(2026, 11, 3)


def make_movement(
    account: str, amount: str, key: str = "1", started_on: date = DAY
) -> Transaction:
    """Build a transaction on an account, with an amount and an identity key."""
    return Transaction(
        account=account,
        started_on=started_on,
        description="",
        amount=Decimal(amount),
        identity_key=key,
        source_row=SourceRow(sha256="a" * 64, line=2),
    )


def test_pairs_a_card_bill_with_its_payment() -> None:
    """Money out of one account and the same money in to a card account is a pair."""
    payment = make_movement("seb-debit", "-4321.50")
    bill = make_movement("seb-credit", "4321.50")

    assert match_transfers([payment, bill]) == (
        TransferPair(outgoing=payment, incoming=bill),
    )


def test_no_pair_one_day_apart() -> None:
    """The two sides of a transfer must have the same started-on date."""
    outgoing = make_movement("a", "-500.00")
    incoming = make_movement("b", "500.00", started_on=DAY + timedelta(days=1))

    assert match_transfers([outgoing, incoming]) == ()


def test_no_pair_when_amounts_differ_by_one_ore() -> None:
    """The amounts must add up to exactly zero."""
    outgoing = make_movement("a", "-500.00")
    incoming = make_movement("b", "500.01")

    assert match_transfers([outgoing, incoming]) == ()


def test_no_pair_on_the_same_account() -> None:
    """A refund of a purchase on the same account is not a transfer."""
    outgoing = make_movement("a", "-500.00", key="1")
    incoming = make_movement("a", "500.00", key="2")

    assert match_transfers([outgoing, incoming]) == ()


def test_zero_amounts_never_pair() -> None:
    """A zero amount moves no money."""
    zero_a = make_movement("a", "0.00")
    zero_b = make_movement("b", "0.00")

    assert match_transfers([zero_a, zero_b]) == ()


def test_two_identical_top_ups_on_one_day_give_two_pairs() -> None:
    """Identical transfers pair one to one, in the order of the identity key."""
    out_1 = make_movement("seb-debit", "-200.00", key="1")
    out_2 = make_movement("seb-debit", "-200.00", key="2")
    in_1 = make_movement("revolut", "200.00", key="1")
    in_2 = make_movement("revolut", "200.00", key="2")

    assert match_transfers([out_2, in_1, out_1, in_2]) == (
        TransferPair(outgoing=out_1, incoming=in_1),
        TransferPair(outgoing=out_2, incoming=in_2),
    )


def test_extra_outgoing_stays_unmatched() -> None:
    """Three outgoing against two incoming give two pairs.

    The outgoing transaction with the last identity key has no pair.
    """
    out_1 = make_movement("a", "-200.00", key="1")
    out_2 = make_movement("a", "-200.00", key="2")
    out_3 = make_movement("a", "-200.00", key="3")
    in_1 = make_movement("b", "200.00", key="1")
    in_2 = make_movement("b", "200.00", key="2")

    assert match_transfers([out_3, out_2, out_1, in_2, in_1]) == (
        TransferPair(outgoing=out_1, incoming=in_1),
        TransferPair(outgoing=out_2, incoming=in_2),
    )


def test_no_pair_when_the_money_can_go_to_two_accounts() -> None:
    """Outgoing on A with incoming on both B and C gives no pair."""
    outgoing = make_movement("a", "-500.00")
    incoming_b = make_movement("b", "500.00")
    incoming_c = make_movement("c", "500.00")

    assert match_transfers([outgoing, incoming_b, incoming_c]) == ()


def test_no_pair_when_the_money_can_come_from_two_accounts() -> None:
    """Outgoing on both A and C with incoming on B gives no pair."""
    outgoing_a = make_movement("a", "-500.00")
    outgoing_c = make_movement("c", "-500.00")
    incoming = make_movement("b", "500.00")

    assert match_transfers([outgoing_a, outgoing_c, incoming]) == ()


def test_incoming_on_the_same_account_does_not_block_a_pair() -> None:
    """Only incoming transactions on other accounts are candidates."""
    outgoing = make_movement("a", "-500.00", key="1")
    refund = make_movement("a", "500.00", key="2")
    incoming = make_movement("b", "500.00")

    assert match_transfers([outgoing, refund, incoming]) == (
        TransferPair(outgoing=outgoing, incoming=incoming),
    )


def test_pairs_do_not_depend_on_the_input_order() -> None:
    """Each order of the same transactions gives the same pairs."""
    transactions = [
        make_movement("a", "-200.00", key="1"),
        make_movement("a", "-200.00", key="2"),
        make_movement("b", "200.00", key="1"),
        make_movement("b", "200.00", key="2"),
        make_movement("b", "200.00", key="3"),
    ]
    expected = match_transfers(transactions)

    assert len(expected) == 2
    for order in permutations(transactions):
        assert match_transfers(order) == expected


def test_pairs_are_sorted_by_date_then_outgoing_account() -> None:
    """Pairs come by started-on date, then by the account of the outgoing side."""
    later = DAY + timedelta(days=1)
    a_later = make_movement("a", "-100.00", started_on=later)
    b_later = make_movement("b", "100.00", started_on=later)
    c_first = make_movement("c", "-300.00")
    d_first = make_movement("d", "300.00")
    a_first = make_movement("a", "-200.00")
    b_first = make_movement("b", "200.00")

    assert match_transfers([a_later, b_later, c_first, d_first, b_first, a_first]) == (
        TransferPair(outgoing=a_first, incoming=b_first),
        TransferPair(outgoing=c_first, incoming=d_first),
        TransferPair(outgoing=a_later, incoming=b_later),
    )


def test_each_pair_follows_the_rule_and_uses_a_transaction_once() -> None:
    """In random inputs, each pair is valid and no transaction is in two pairs."""
    pair_count = 0
    for seed in range(50):
        rng = random.Random(seed)
        transactions = [
            make_movement(
                account=rng.choice("abc"),
                amount=rng.choice(["-200.00", "-100.00", "0.00", "100.00", "200.00"]),
                key=str(number),
                started_on=DAY + timedelta(days=rng.randrange(2)),
            )
            for number in range(12)
        ]

        pairs = match_transfers(transactions)

        used = [t for pair in pairs for t in (pair.outgoing, pair.incoming)]
        assert len(used) == len(set(used))
        for pair in pairs:
            assert pair.outgoing.account != pair.incoming.account
            assert pair.outgoing.started_on == pair.incoming.started_on
            assert pair.outgoing.amount < 0
            assert pair.outgoing.amount + pair.incoming.amount == 0
        pair_count += len(pairs)

    assert pair_count > 0


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        pytest.param("Pizza Place", "pizza place", id="lowercase"),
        pytest.param("PIZZA PLACE", "pizza place", id="uppercase"),
        pytest.param("Västra Bageriet", "vastra bageriet", id="swedish-letters"),
        pytest.param("VASTRA BAGERIET", "vastra bageriet", id="without-accents"),
        pytest.param("Åre Café", "are cafe", id="ring-and-acute"),
        pytest.param("NYX*Pizza Place", "pizza place", id="three-letter-code"),
        pytest.param("Q*Pizza Place", "pizza place", id="one-letter-code"),
        pytest.param("bkg *Pizza Place", "pizza place", id="code-before-a-space"),
        pytest.param("*Pizza Place", "pizza place", id="nothing-before-star"),
        pytest.param("TAXI   *TRIP", "taxi", id="trip-after-star"),
        pytest.param("airline.example*Riga", "airline example", id="city-after-star"),
        pytest.param("BANKNAME**1234*", "bankname", id="card-number-after-stars"),
        pytest.param("Top-up by *1111", "top up by", id="words-before-star"),
        pytest.param("SHOP*ORDER", "shop", id="four-letters-before-star"),
        pytest.param("Pizza  &  Place!", "pizza place", id="punctuation-runs"),
        pytest.param("BAKERY 238", "bakery", id="store-number"),
        pytest.param("AIRLINE.EXAMPLE AB12C", "airline example", id="order-code"),
        pytest.param("Bakery 12 A1B2", "bakery", id="two-codes"),
        pytest.param("7-Eleven Central", "7 eleven central", id="digit-not-last"),
        pytest.param("46700000000", "46700000000", id="single-number-word"),
        pytest.param("", "", id="empty"),
        pytest.param(" -- *** ..", "", id="punctuation-only"),
        pytest.param("*", "", id="only-a-star"),
    ],
)
def test_merchant_key(description: str, expected: str) -> None:
    """The merchant key is the same for the spellings of one merchant."""
    assert merchant_key(description) == expected


def test_merchant_key_keeps_a_place_after_the_merchant() -> None:
    """A place after the name of the merchant gives a different key.

    A missed merge is the safer error, so the key does not guess which words
    are a place.
    """
    assert merchant_key("GROCER NORTHSIDE") != merchant_key("Grocer")


def test_a_merchant_can_have_no_aliases() -> None:
    """A merchant that the owner just added has no aliases."""
    assert Merchant("Grocer").aliases == frozenset()


@pytest.mark.parametrize(
    ("name", "message"),
    [
        pytest.param("", "name must not be blank, got ''", id="empty"),
        pytest.param(" \t", "name must not be blank, got ' \\t'", id="blank"),
        pytest.param(
            " Grocer",
            "name must not start or end with white space, got ' Grocer'",
            id="space-at-start",
        ),
        pytest.param(
            "Grocer\n",
            "name must not start or end with white space, got 'Grocer\\n'",
            id="newline-at-end",
        ),
    ],
)
def test_merchant_rejects_a_bad_name(name: str, message: str) -> None:
    """A name that is blank or not stripped raises ValueError."""
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        Merchant(name)


@pytest.mark.parametrize(
    ("alias", "message"),
    [
        pytest.param("", "alias must not be empty, got ''", id="empty"),
        pytest.param(
            "Grocer",
            "alias must be a merchant key, got 'Grocer', whose merchant key is"
            " 'grocer'",
            id="not-casefolded",
        ),
        pytest.param(
            "grocer 12",
            "alias must be a merchant key, got 'grocer 12', whose merchant key is"
            " 'grocer'",
            id="store-number",
        ),
        pytest.param(
            "***",
            "alias must be a merchant key, got '***', whose merchant key is ''",
            id="no-letters",
        ),
    ],
)
def test_merchant_rejects_an_alias_that_is_not_a_merchant_key(
    alias: str, message: str
) -> None:
    """Each alias must match a whole merchant key, so a transaction can have it."""
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        Merchant("Grocer", frozenset({"grocer", alias}))


def test_merchant_list_allows_different_names_and_aliases() -> None:
    """Merchants with different names and different aliases are a valid list."""
    check_merchant_list(
        (
            Merchant("Grocer", frozenset({"grocer", "grocer northside"})),
            Merchant("Bakery", frozenset({"bakery"})),
            Merchant("Cafe"),
        )
    )


def test_merchant_list_rejects_a_name_two_times() -> None:
    """Two merchants with one name raise ValueError, also with other aliases."""
    with pytest.raises(
        ValueError,
        match=r"^name must be different for each merchant, got 'Grocer' two times$",
    ):
        check_merchant_list(
            (Merchant("Grocer", frozenset({"grocer"})), Merchant("Grocer"))
        )


def test_merchant_list_rejects_an_alias_of_two_merchants() -> None:
    """A merchant key has at most one merchant. The message names both."""
    with pytest.raises(
        ValueError,
        match=r"^alias must belong to one merchant, got 'grocer' in 'Grocer' and in"
        r" 'Shop'$",
    ):
        check_merchant_list(
            (
                Merchant("Grocer", frozenset({"grocer"})),
                Merchant("Shop", frozenset({"shop", "grocer"})),
            )
        )
