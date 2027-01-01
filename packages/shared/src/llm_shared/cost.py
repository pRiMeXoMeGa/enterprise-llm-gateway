"""The cost of a request: each unit x its price, added up. The one place this formula lives.

Money is exact: decimal numbers, never floating point, kept to ten decimals like usage.cost_lines.

A price may have steps for long requests, such as a higher price from 200,001 input tokens. As providers charge it,
the step is chosen by the input of one request, cached input included, and then applies to every unit of that
request, its output too.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

TENTH_DECIMAL = Decimal("0.0000000001")
MILLION = Decimal(1_000_000)
# Enough digits for any day: the default 28 would round large amounts at precise prices.
DIGITS = 80

# Everything that counts as input for the long-request step.
INPUT_UNITS = ("input_token", "cached_input_token", "cache_write_token", "audio_input_token", "image_input_token")


@dataclass(frozen=True)
class Line:
    """One line of a price: the dollars for a million of one unit, from a number of input tokens on."""

    unit: str
    from_input_tokens: int
    usd_per_million: Decimal


@dataclass(frozen=True)
class CostLine:
    unit: str
    quantity: Decimal
    from_input_tokens: int
    usd_per_million: Decimal
    cost_usd: Decimal


@dataclass(frozen=True)
class Cost:
    lines: list[CostLine]
    unpriced: list[str]  # units asked for that the price does not cover
    total_usd: Decimal | None  # None when a unit has no price: never shown as $0
    per_request_usd: Decimal | None


def _exact(value: Decimal) -> Decimal:
    if not isinstance(value, Decimal):
        raise TypeError("Money and quantities are decimal numbers, never floating point.")
    return value


def input_size(quantities: Mapping[str, Decimal]) -> Decimal:
    """The input of one request that chooses its step."""
    return sum((_exact(quantities.get(u, Decimal(0))) for u in INPUT_UNITS), Decimal(0))


def _money(value: Decimal) -> Decimal:
    return value.quantize(TENTH_DECIMAL, rounding=ROUND_HALF_EVEN)


def cost_of(prices: Sequence[Line], quantities: Mapping[str, Decimal], requests: int = 1) -> Cost:
    """What requests of these quantities each cost at these prices. Quantities are for one request."""
    with localcontext() as context:
        context.prec = DIGITS
        return _cost_of(prices, quantities, requests)


def _cost_of(prices: Sequence[Line], quantities: Mapping[str, Decimal], requests: int) -> Cost:
    size = input_size(quantities)
    lines: list[CostLine] = []
    unpriced: list[str] = []
    for unit, quantity in quantities.items():
        if _exact(quantity) == 0:
            continue
        steps = [p for p in prices if p.unit == unit and p.from_input_tokens <= size]
        if not steps:
            unpriced.append(unit)
            continue
        step = max(steps, key=lambda p: p.from_input_tokens)
        total = quantity * requests
        lines.append(
            CostLine(
                unit,
                total,
                step.from_input_tokens,
                step.usd_per_million,
                _money(total * step.usd_per_million / MILLION),
            )
        )
    if unpriced:
        return Cost(lines, unpriced, None, None)
    # The total is the sum of the lines as they are kept, so the lines of a request always add up to its cost.
    total = sum((q.cost_usd for q in lines), Decimal(0))
    return Cost(lines, [], _money(total), _money(total / requests))


def money_text(value: Decimal) -> str:
    """An exact amount as plain digits, such as 0.0000001000, never with an exponent such as 1.000E-7."""
    return format(_exact(value), "f")


def in_currency(usd: Decimal, units_per_usd: Decimal) -> Decimal:
    """A dollar amount shown in another currency, with two decimals. Only for showing: costs stay in dollars."""
    with localcontext() as context:
        context.prec = DIGITS
        return (_exact(usd) * _exact(units_per_usd)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
