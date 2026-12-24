"""Tests for the shapes of the graph on the homepage. They use no HTML."""

from datetime import date
from decimal import Decimal

import pytest

from penniless.adapters.driving.web.expense_graph import (
    HEIGHT,
    WIDTH,
    Band,
    CategoryExpense,
    Details,
    ExpenseGraph,
    expense_graph,
)
from penniless.ledger import CategoryTrend, MonthReport

APRIL = date(2026, 4, 1)


def make_graph(
    expenses: dict[str | None, tuple[str, ...]], *, month: date = APRIL
) -> ExpenseGraph:
    """Make the graph of the expenses of each category, one for each day."""
    trends = tuple(
        CategoryTrend(category, tuple(map(Decimal, amounts)))
        for category, amounts in expenses.items()
    )
    days = tuple(month.replace(day=n + 1) for n in range(len(trends[0].expenses)))
    total = sum((sum(t.expenses, Decimal(0)) for t in trends), Decimal(0))
    return expense_graph(MonthReport(month, total, (), (month,), days, trends))


def test_bands_add_up_the_expenses_up_to_the_last_day_that_came() -> None:
    """Each value is at the centre of its column. The corners go around the area.

    April has 30 days, so the third day ends at a tenth of the width.
    """
    graph = make_graph({"Food": ("-100", "0", "-200"), None: ("0", "-200", "0")})

    assert graph.ticks[0].value == 500
    assert graph.bands == (
        Band(
            0,
            (
                *((0, 240), (16.67, 240), (50, 240), (83.33, 120), (100, 120)),
                *((100, 300), (83.33, 300), (50, 300), (16.67, 300), (0, 300)),
            ),
        ),
        Band(
            None,
            (
                *((0, 240), (16.67, 240), (50, 120), (83.33, 0), (100, 0)),
                *((100, 120), (83.33, 120), (50, 240), (16.67, 240), (0, 240)),
            ),
        ),
    )


def test_a_complete_month_has_the_full_width() -> None:
    """The last day goes on to the right side."""
    (band,) = make_graph({None: ("-1",) * 30}).bands

    assert max(x for x, _ in band.points) == WIDTH


def test_the_largest_category_is_first_in_the_legend_and_lowest_in_the_graph() -> None:
    """The total of the month counts, and not one day. No category is the last one."""
    graph = make_graph(
        {
            "Books": ("-50", "0"),
            "Clothes": ("20", "0"),
            "Food": ("-40", "-40"),
            "Rent": ("0", "-900"),
            None: ("-5000", "0"),
        }
    )

    legend = [(item.category, item.expense) for item in graph.legend]
    assert legend == [
        ("Rent", -900),
        ("Food", -80),
        ("Books", -50),
        ("Clothes", 20),
        (None, -5000),
    ]
    colours = [3, 2, 0, 1, None]
    assert [item.colour for item in graph.legend] == colours
    assert [band.colour for band in graph.bands] == colours
    assert graph.bands[0].points[-1] == (0, HEIGHT)
    last = graph.columns[1].details
    assert last is not None
    assert last.categories == graph.legend


def test_a_category_keeps_its_colour_if_others_have_no_expenses() -> None:
    """The place of a category gives its colour. After the last colour, 0 is next."""
    graph = make_graph(
        {f"Category {n:02}": ("-1" if n in (0, 2, 17) else "0",) for n in range(18)}
    )

    assert [(item.category, item.colour) for item in graph.legend] == [
        ("Category 00", 0),
        ("Category 02", 2),
        ("Category 17", 1),
    ]
    assert [band.colour for band in graph.bands] == [0, 2, 1]


def test_a_net_refund_has_no_height_but_keeps_its_exact_amount() -> None:
    """The band above it starts at the same height, and no corner is below 0."""
    graph = make_graph({"Clothes": ("50.25", "-100"), "Food": ("-300", "0")})

    food, clothes = graph.bands
    assert clothes.points[:2] == food.points[:2]
    assert graph.columns[0].details == Details(
        Decimal("-249.75"),
        (
            CategoryExpense("Food", 1, Decimal(-300)),
            CategoryExpense("Clothes", 0, Decimal("50.25")),
        ),
    )
    assert graph.legend[1] == CategoryExpense("Clothes", 0, Decimal("-49.75"))


def test_the_details_of_a_day_have_only_the_categories_up_to_that_day() -> None:
    """A day that did not come yet has no details, but it has its column."""
    graph = make_graph({"Food": ("0", "-10"), None: ("-5", "-7")})

    other = CategoryExpense(None, None, Decimal(-5))
    assert [column.details for column in graph.columns] == [
        Details(Decimal(-5), (other,)),
        Details(
            Decimal(-22),
            (
                CategoryExpense("Food", 0, Decimal(-10)),
                CategoryExpense(None, None, Decimal(-12)),
            ),
        ),
        *[None] * 28,
    ]


@pytest.mark.parametrize("amounts", [(), ("0", "0")])
def test_a_month_without_expenses_has_only_its_days_and_lines(
    amounts: tuple[str, ...],
) -> None:
    """A month that did not start yet has no day with a value."""
    graph = make_graph({"Food": amounts, None: amounts})

    assert (graph.bands, graph.legend) == ((), ())
    assert len(graph.columns) == 30
    assert [tick.value for tick in graph.ticks] == [3, 2, 1, 0]


@pytest.mark.parametrize(
    ("month", "length"),
    [(date(2026, 2, 1), 28), (APRIL, 30), (date(9999, 12, 1), 31)],
)
def test_the_graph_has_each_day_of_the_month(month: date, length: int) -> None:
    """The details open to the side with more space."""
    columns = make_graph({None: ("-1",)}, month=month).columns

    assert [column.day.day for column in columns] == list(range(1, length + 1))
    labelled = [column.day.day for column in columns if column.has_label]
    assert labelled == [n for n in (1, 5, 10, 15, 20, 25, 30) if n <= length]
    assert [column.opens_left for column in columns] == [
        n > length / 2 for n in range(1, length + 1)
    ]


@pytest.mark.parametrize(
    ("highest", "values"),
    [
        ("0.01", ["3", "2", "1", "0"]),
        ("4", ["4", "3", "2", "1", "0"]),
        ("12.5", ["12.5", "10", "7.5", "5", "2.5", "0"]),
        ("12.51", ["15", "10", "5", "0"]),
        ("10000", ["10000", "8000", "6000", "4000", "2000", "0"]),
        ("10000.01", ["12500", "10000", "7500", "5000", "2500", "0"]),
        ("26000", ["30000", "20000", "10000", "0"]),
    ],
)
def test_ticks_go_from_a_round_top_down_to_zero(
    highest: str, values: list[str]
) -> None:
    """The lines are equally far from each other."""
    ticks = make_graph({None: (f"-{highest}",)}).ticks

    assert [tick.value for tick in ticks] == list(map(Decimal, values))
    assert [tick.y for tick in ticks] == [
        HEIGHT * n / (len(ticks) - 1) for n in range(len(ticks))
    ]


def test_there_are_4_to_6_ticks_for_each_highest_value() -> None:
    """The highest value is never above the top."""
    for highest in range(1, 3000):
        ticks = make_graph({None: (f"-{highest}.37",)}).ticks

        assert 4 <= len(ticks) <= 6
        assert ticks[0].value >= Decimal(f"{highest}.37")
