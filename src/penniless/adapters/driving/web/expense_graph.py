"""The shapes of the graph on the homepage, made from a month report.

It has no HTML. Amounts keep the sign of the core, so an expense is negative.
Only the heights in the graph turn the sign around.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise

from penniless.ledger import CategoryTrend, MonthReport

WIDTH, HEIGHT = 1000, 300
"""The size of the drawing. The page stretches it, so it has no unit."""

_COLOURS = 16
"""The number of colours for categories. After the last one, the first is next."""

_LABELS_ON_PHONE, _LABELS_ON_WIDE_SCREEN = 8, 13
"""How many month names fit next to each other below the graph."""

_SMALLEST_TOP = Decimal(5)


@dataclass(frozen=True, slots=True)
class CategoryExpense:
    """The expense of one category in one month.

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
class Shown:
    """The screens that have space for a label.

    Attributes:
        on_phone: If a phone shows it.
        on_wide_screen: If each wider screen shows it.
    """

    on_phone: bool
    on_wide_screen: bool


@dataclass(frozen=True, slots=True)
class Column:
    """One month of the graph. All columns have the same width.

    Attributes:
        month: The first day of the month.
        expense: The total expense of the month.
        categories: Each category with an expense or a refund in the month.
        month_label: Where the name of the month is shown.
        year_label: Where the year is shown.
        opens_left: If the details of the month open to the left, because the
            right side of the graph is too near.
    """

    month: date
    expense: Decimal
    categories: tuple[CategoryExpense, ...]
    month_label: Shown
    year_label: Shown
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
        bands: The areas, from the lowest one up. A category without an
            expense in all months has none.
        legend: The category of each band, with its expense in the selected
            month.
        columns: The months, from left to right.
        ticks: The lines, from the top one down to 0. The distances between
            them are equal.
    """

    bands: tuple[Band, ...]
    legend: tuple[CategoryExpense, ...]
    columns: tuple[Column, ...]
    ticks: tuple[Tick, ...]


def expense_graph(report: MonthReport) -> ExpenseGraph:
    """Make the graph of all months of a report.

    Args:
        report: The report. It has one month or more.

    Returns:
        The graph. The value of a month is at the centre of its column, and
        the first and the last value go on to the sides.
    """
    drawn = [
        (None if trend.category is None else position % _COLOURS, trend)
        for position, trend in enumerate(report.trends)
        if any(trend.expenses)
    ]
    edges = [[Decimal(0)] * len(report.months)]
    for _, trend in drawn:
        # A net refund has no height. An area below 0 would cover the other areas.
        edges.append(
            [
                edge + max(-expense, Decimal(0))
                for edge, expense in zip(edges[-1], trend.expenses, strict=True)
            ]
        )
    ticks = _ticks(max(edges[-1]))
    lines = [_line(edge, ticks[0].value) for edge in edges]
    selected = (
        report.months.index(report.month) if report.month in report.months else None
    )
    return ExpenseGraph(
        bands=tuple(
            Band(colour, (*upper, *reversed(lower)))
            for (colour, _), (lower, upper) in zip(drawn, pairwise(lines), strict=True)
        ),
        legend=tuple(
            CategoryExpense(
                trend.category,
                colour,
                Decimal(0) if selected is None else trend.expenses[selected],
            )
            for colour, trend in drawn
        ),
        columns=_columns(report.months, drawn, selected),
        ticks=ticks,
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


def _line(values: list[Decimal], top: Decimal) -> list[tuple[float, float]]:
    ys = [round(float(HEIGHT * (1 - value / top)), 2) for value in values]
    centres = [
        round(WIDTH * (2 * position + 1) / (2 * len(ys)), 2)
        for position in range(len(ys))
    ]
    return list(zip((0, *centres, WIDTH), (ys[0], *ys, ys[-1]), strict=True))


def _columns(
    months: tuple[date, ...],
    drawn: list[tuple[int | None, CategoryTrend]],
    selected: int | None,
) -> tuple[Column, ...]:
    count = len(months)
    limits = (_LABELS_ON_PHONE, _LABELS_ON_WIDE_SCREEN)
    named = [_months_with_name(count, selected, limit) for limit in limits]
    dated = [_months_with_year(months, limit) for limit in limits]
    columns = []
    for position, month in enumerate(months):
        categories = tuple(
            CategoryExpense(trend.category, colour, trend.expenses[position])
            for colour, trend in drawn
            if trend.expenses[position]
        )
        columns.append(
            Column(
                month=month,
                expense=sum((c.expense for c in categories), start=Decimal(0)),
                categories=categories,
                month_label=Shown(*(position in shown for shown in named)),
                year_label=Shown(*(position in shown for shown in dated)),
                opens_left=2 * position + 1 >= count,
            )
        )
    return tuple(columns)


def _months_with_name(count: int, selected: int | None, limit: int) -> set[int]:
    # Count from the selected month, so that it always has its name and no other
    # name is too near to it.
    step = -(-count // limit)
    start = count - 1 if selected is None else selected
    return set(range(start % step, count, step))


def _months_with_year(months: tuple[date, ...], limit: int) -> set[int]:
    # Go from right to left, so that the first month gives way to a January that
    # is too near to it.
    shown: list[int] = []
    for position in reversed(range(len(months))):
        starts_a_year = position == 0 or months[position].month == 1
        if starts_a_year and (
            not shown or (shown[-1] - position) * limit >= len(months)
        ):
            shown.append(position)
    return set(shown)
