"""Tests for the shapes of the graph on the homepage. They use no HTML."""

from datetime import date
from decimal import Decimal
from itertools import pairwise

import pytest

from penniless.adapters.driving.web.expense_graph import (
    HEIGHT,
    WIDTH,
    Band,
    CategoryExpense,
    ExpenseGraph,
    expense_graph,
)
from penniless.ledger import CategoryTrend, MonthReport


def make_months(count: int, first: date = date(2024, 1, 1)) -> tuple[date, ...]:
    """Give the first days of the months from the first one on."""
    start = first.year * 12 + first.month - 1
    return tuple(date(n // 12, n % 12 + 1, 1) for n in range(start, start + count))


def make_graph(
    expenses: dict[str | None, tuple[str, ...]],
    *,
    selected: int = 0,
    first: date = date(2024, 1, 1),
) -> ExpenseGraph:
    """Make the graph of the expenses of each category, one for each month."""
    trends = tuple(
        CategoryTrend(category, tuple(map(Decimal, amounts)))
        for category, amounts in expenses.items()
    )
    months = make_months(len(trends[0].expenses), first)
    total = sum((trend.expenses[selected] for trend in trends), start=Decimal(0))
    return expense_graph(MonthReport(months[selected], total, (), months, trends))


def test_bands_lie_on_each_other_and_go_on_to_the_sides() -> None:
    """Each value is at the centre of its column. The corners go around the area."""
    graph = make_graph({"Food": ("-100", "-300"), None: ("-200", "-200")})

    assert graph.ticks[0].value == 500
    assert graph.bands == (
        Band(
            0,
            (
                *((0, 240), (250, 240), (750, 120), (1000, 120)),
                *((1000, 300), (750, 300), (250, 300), (0, 300)),
            ),
        ),
        Band(
            None,
            (
                *((0, 120), (250, 120), (750, 0), (1000, 0)),
                *((1000, 120), (750, 120), (250, 240), (0, 240)),
            ),
        ),
    )


def test_one_month_has_the_full_width() -> None:
    """A graph with one value is a rectangle, and not a line."""
    (band,) = make_graph({None: ("-5",)}).bands

    assert band.points == (
        *((0, 0), (WIDTH / 2, 0), (WIDTH, 0)),
        *((WIDTH, HEIGHT), (WIDTH / 2, HEIGHT), (0, HEIGHT)),
    )


def test_a_category_without_expenses_has_no_band_and_the_others_keep_their_colour() -> (
    None
):
    """The place of a category gives its colour. After the last colour, 0 is next."""
    graph = make_graph(
        {
            **{
                f"Category {n:02}": ("-1" if n in (0, 2, 17) else "0",)
                for n in range(18)
            },
            None: ("-1",),
        }
    )

    assert [band.colour for band in graph.bands] == [0, 2, 1, None]
    assert [(item.category, item.colour) for item in graph.legend] == [
        ("Category 00", 0),
        ("Category 02", 2),
        ("Category 17", 1),
        (None, None),
    ]


def test_a_net_refund_has_no_height_but_keeps_its_exact_amount() -> None:
    """The band above it starts at the same height, and no corner is below 0."""
    graph = make_graph(
        {"Clothes": ("50.25", "-100"), "Food": ("-300", "-300")}, selected=0
    )

    clothes, food = graph.bands
    assert clothes.points[:2] == ((0, HEIGHT), (250, HEIGHT))
    assert food.points[-2:] == ((250, HEIGHT), (0, HEIGHT))
    refund = CategoryExpense("Clothes", 0, Decimal("50.25"))
    assert graph.legend[0] == refund
    assert graph.columns[0].categories[0] == refund
    assert graph.columns[0].expense == Decimal("-249.75")


def test_the_details_of_a_month_have_only_the_categories_of_that_month() -> None:
    """The legend has them all, with the amounts of the selected month."""
    graph = make_graph({"Food": ("-10", "0"), None: ("-5", "-7")}, selected=1)

    food, other = (
        CategoryExpense("Food", 0, Decimal(0)),
        CategoryExpense(None, None, Decimal(-7)),
    )
    assert graph.legend == (food, other)
    assert graph.columns[1].categories == (other,)
    assert [column.expense for column in graph.columns] == [-15, -7]


def test_a_month_outside_the_graph_has_no_expense_in_the_legend() -> None:
    """The graph itself stays the same."""
    months = make_months(2)
    trends = (CategoryTrend(None, (Decimal(-1), Decimal(-2))),)
    inside, outside = (
        expense_graph(MonthReport(month, Decimal(0), (), months, trends))
        for month in (months[-1], date(9999, 12, 1))
    )

    assert outside.legend == (CategoryExpense(None, None, Decimal(0)),)
    assert (outside.bands, outside.columns) == (inside.bands, inside.columns)


@pytest.mark.parametrize(
    ("highest", "values"),
    [
        ("0", ["3", "2", "1", "0"]),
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
    """The lines are equally far from each other, also if all expenses are 0."""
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


@pytest.mark.parametrize("count", [1, 2, 9, 13, 14, 40, 130])
@pytest.mark.parametrize("place", [0.0, 0.4, 1.0])
def test_the_selected_month_has_its_name_and_no_labels_are_too_near(
    count: int, place: float
) -> None:
    """A phone has space for 8 labels, and a wider screen for 13."""
    selected = round((count - 1) * place)
    graph = make_graph({None: ("-1",) * count}, selected=selected)

    label = graph.columns[selected].month_label
    assert (label.on_phone, label.on_wide_screen) == (True, True)
    for screen, limit in (("on_phone", 8), ("on_wide_screen", 13)):
        for kind in ("month_label", "year_label"):
            shown = [
                position
                for position, column in enumerate(graph.columns)
                if getattr(getattr(column, kind), screen)
            ]
            distances = [b - a for a, b in pairwise(shown)]
            assert all(distance * limit >= count for distance in distances)
            if kind == "month_label" and count <= limit:
                assert len(shown) == count


def test_the_year_is_at_the_first_month_and_at_each_january() -> None:
    """The first month gives way to a January that is too near to it."""
    far, near = (
        make_graph({None: ("-1",) * 13}, first=first).columns
        for first in (date(2025, 10, 1), date(2025, 12, 1))
    )

    assert [c.month.month for c in far if c.year_label.on_phone] == [10, 1]
    assert [c.month.month for c in near if c.year_label.on_phone] == [1]
    assert [c.month.month for c in near if c.year_label.on_wide_screen] == [12, 1]


@pytest.mark.parametrize(
    ("count", "opens_left"),
    [(1, [True]), (2, [False, True]), (3, [False, True, True])],
)
def test_details_open_to_the_side_with_more_space(
    count: int, opens_left: list[bool]
) -> None:
    """From the centre of its column, each month has half of the graph or more."""
    graph = make_graph({None: ("-1",) * count})

    assert [column.opens_left for column in graph.columns] == opens_left
