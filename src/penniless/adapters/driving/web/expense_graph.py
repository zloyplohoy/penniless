"""The shapes of the graph on the homepage, made from a month report.

It has no HTML. Amounts keep the sign of the core, so an expense is negative.
Only the heights in the graph turn the sign around.
"""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import accumulate, pairwise

from penniless.domain import MAX_CATEGORIES
from penniless.ledger import MonthReport

WIDTH, HEIGHT = 1000, 300
"""The size of the drawing. The page stretches it, so it has no unit."""

_LABELLED_DAYS = frozenset({1, 5, 10, 15, 20, 25, 30})
"""The days with a number below the graph. All of them fit on a phone."""

_SMALLEST_TOP = Decimal(5)


@dataclass(frozen=True, slots=True)
class CategoryExpense:
    """The expense of one category from the start of the month.

    Attributes:
        category: The name of the category, or None for no category.
        colour: The number of its colour, from 0 up, or None for no category.
        expense: The exact expense. It is more than 0 for a net refund.
    """

    category: str | None
    colour: int | None
    expense: Decimal


@dataclass(frozen=True, slots=True)
class Band:
    """The area of one category in the graph.

    Attributes:
        colour: The number of the colour of the category, from 0 up, or None
            for no category.
        points: The corners of a closed polygon, as x and y pairs.
    """

    colour: int | None
    points: tuple[tuple[float, float], ...]


@dataclass(frozen=True, slots=True)
class Details:
    """The expense from the start of the month up to the end of one day.

    Attributes:
        expense: The total expense.
        categories: Each category with an expense or a refund, in the order
            of the legend.
    """

    expense: Decimal
    categories: tuple[CategoryExpense, ...]


@dataclass(frozen=True, slots=True)
class Column:
    """One day of the graph. All columns have the same width.

    Attributes:
        day: The day.
        details: The expense up to this day, or None if the day did not come
            yet.
        has_label: If the number of the day is below the graph.
        opens_left: If the details of the day open to the left, because the
            right side of the graph is too near.
    """

    day: date
    details: Details | None
    has_label: bool
    opens_left: bool


@dataclass(frozen=True, slots=True)
class Tick:
    """One line across the graph with its amount.

    Attributes:
        value: The amount, without a sign.
        y: The distance from the top of the drawing.
    """

    value: Decimal
    y: float


@dataclass(frozen=True, slots=True)
class ExpenseGraph:
    """What the page draws.

    Attributes:
        bands: The areas, from the lowest one up, in the order of the legend.
        legend: Each category with an expense or a refund in the month, from
            the largest expense down. No category is always the last one.
        columns: All days of the month, from left to right.
        ticks: The lines, from the top one down to 0. The distances between
            them are equal.
    """

    bands: tuple[Band, ...]
    legend: tuple[CategoryExpense, ...]
    columns: tuple[Column, ...]
    ticks: tuple[Tick, ...]


def expense_graph(report: MonthReport) -> ExpenseGraph:
    """Make the graph of the month of a report.

    The graph adds up the expenses day by day, so it ends at the height of the
    total expense of the month.

    Args:
        report: The report.

    Returns:
        The graph. The value of a day is at the centre of its column. The first
        and the last value go on to the sides of their columns.
    """
    # The place in the report gives the colour, and not the place in the graph. So
    # a category has the same colour in each month. An older database can have more
    # categories than colours. Then the first colour comes again.
    drawn = sorted(
        (
            _Series(
                trend.category,
                None if trend.category is None else position % MAX_CATEGORIES,
                tuple(accumulate(trend.expenses)),
            )
            for position, trend in enumerate(report.trends)
            if any(trend.expenses)
        ),
        key=lambda series: (series.category is None, series.totals[-1]),
    )
    edges = [[Decimal(0)] * len(report.days)]
    for series in drawn:
        # A net refund has no height. An area below 0 would cover the other areas.
        edges.append(
            [
                edge + max(-total, Decimal(0))
                for edge, total in zip(edges[-1], series.totals, strict=True)
            ]
        )
    ticks = _ticks(max(edges[-1], default=Decimal(0)))
    length = monthrange(report.month.year, report.month.month)[1]
    # Without expenses there is nothing to draw, and maybe no day
    lines = [_line(edge, ticks[0].value, length) for edge in edges] if drawn else []
    return ExpenseGraph(
        bands=tuple(
            Band(series.colour, (*upper, *reversed(lower)))
            for series, (lower, upper) in zip(drawn, pairwise(lines), strict=True)
        ),
        legend=tuple(series.up_to(-1) for series in drawn),
        columns=tuple(
            Column(
                day=report.month.replace(day=number),
                details=(
                    _details(drawn, number - 1) if number <= len(report.days) else None
                ),
                has_label=number in _LABELLED_DAYS,
                opens_left=2 * number > length,
            )
            for number in range(1, length + 1)
        ),
        ticks=ticks,
    )


@dataclass(frozen=True, slots=True)
class _Series:
    category: str | None
    colour: int | None
    totals: tuple[Decimal, ...]

    def up_to(self, position: int) -> CategoryExpense:
        return CategoryExpense(self.category, self.colour, self.totals[position])


def _details(drawn: list[_Series], position: int) -> Details:
    categories = tuple(
        series.up_to(position) for series in drawn if series.totals[position]
    )
    return Details(
        sum((item.expense for item in categories), start=Decimal(0)), categories
    )


def _ticks(highest: Decimal) -> tuple[Tick, ...]:
    # The smallest round step with 5 steps or fewer up to the highest value. The
    # next smaller step is at least half of it, so there are always 3 or more.
    least = max(highest, _SMALLEST_TOP) / 5
    unit = Decimal(1).scaleb(least.adjusted())
    step = next(
        factor * unit
        for factor in map(Decimal, ("1", "2", "2.5", "5", "10"))
        if factor * unit >= least
    )
    steps = next(count for count in range(3, 6) if count * step >= highest)
    return tuple(
        Tick(step * count, HEIGHT * (steps - count) / steps)
        for count in range(steps, -1, -1)
    )


def _line(
    values: list[Decimal], top: Decimal, length: int
) -> list[tuple[float, float]]:
    ys = [round(float(HEIGHT * (1 - value / top)), 2) for value in values]
    centres = [
        round(WIDTH * (2 * position + 1) / (2 * length), 2)
        for position in range(len(ys))
    ]
    end = round(WIDTH * len(ys) / length, 2)
    return list(zip((0, *centres, end), (ys[0], *ys, ys[-1]), strict=True))
