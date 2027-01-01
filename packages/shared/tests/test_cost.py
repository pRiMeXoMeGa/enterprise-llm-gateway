"""The one cost formula, checked against examples worked out by hand (docs/dashboard-formulas.md)."""

from decimal import Decimal

import pytest

from llm_shared.cost import Line, cost_of, in_currency, input_size, money_text


def line(unit: str, usd: str, from_input_tokens: int = 0) -> Line:
    return Line(unit, from_input_tokens, Decimal(usd))


LUNA = [line("input_token", "2.00"), line("cached_input_token", "0.20"), line("output_token", "10.00")]


def test_a_day_of_the_example_on_the_prices_page() -> None:
    # 5,000 requests of 1,200 tokens in and 300 out: 6,000,000 x $2 + 1,500,000 x $10, per million = $12 + $15.
    found = cost_of(LUNA, {"input_token": Decimal(1200), "output_token": Decimal(300)}, requests=5000)
    assert [(c.unit, c.quantity, c.cost_usd) for c in found.lines] == [
        ("input_token", Decimal(6_000_000), Decimal("12.0000000000")),
        ("output_token", Decimal(1_500_000), Decimal("15.0000000000")),
    ]
    assert found.total_usd == Decimal("27.0000000000")
    assert found.per_request_usd == Decimal("0.0054000000")
    assert found.unpriced == []


def test_one_call_keeps_every_decimal_up_to_the_tenth() -> None:
    # 1,234 x $2.50 = $3,085 per million = $0.003085; 17 x $0.33 = $5.61 per million = $0.00000561.
    prices = [line("input_token", "2.50"), line("cached_input_token", "0.33")]
    found = cost_of(prices, {"input_token": Decimal(1234), "cached_input_token": Decimal(17)})
    assert found.total_usd == Decimal("0.0030906100")
    assert isinstance(found.total_usd, Decimal)


def test_a_tenth_decimal_is_rounded_half_to_even() -> None:
    # 1 token x $0.00000005 per million = $0.00000000000005, far below the tenth decimal: it rounds to zero.
    # 3 tokens x $0.00005 per million = $0.00000000015, exactly half: it rounds to the even $0.0000000002.
    assert cost_of([line("input_token", "0.00000005")], {"input_token": Decimal(1)}).total_usd == Decimal(0)
    assert cost_of([line("input_token", "0.00005")], {"input_token": Decimal(3)}).total_usd == Decimal("0.0000000002")


LONG = [
    line("input_token", "3.00"),
    line("output_token", "15.00"),
    line("input_token", "6.00", 200_001),
    line("output_token", "22.50", 200_001),
]


def test_up_to_the_step_every_token_has_the_first_price() -> None:
    found = cost_of(LONG, {"input_token": Decimal(200_000), "output_token": Decimal(1000)})
    # 200,000 x $3 = $0.60, and 1,000 x $15 = $0.015.
    assert found.total_usd == Decimal("0.6150000000")
    assert [c.from_input_tokens for c in found.lines] == [0, 0]


def test_over_the_step_every_token_of_the_request_has_the_long_price_as_providers_charge() -> None:
    found = cost_of(LONG, {"input_token": Decimal(200_001), "output_token": Decimal(1000)})
    # 200,001 x $6 = $1.200006, and 1,000 x $22.50 = $0.0225: the output too, not only the tokens over the step.
    assert found.total_usd == Decimal("1.2225060000")
    assert [c.from_input_tokens for c in found.lines] == [200_001, 200_001]


def test_the_step_counts_all_input_cached_and_written_to_cache_too() -> None:
    prices = [*LONG, line("cached_input_token", "0.30"), line("cached_input_token", "0.60", 200_001)]
    asked = {"input_token": Decimal(1), "cached_input_token": Decimal(200_000), "output_token": Decimal(0)}
    assert input_size(asked) == 200_001
    found = cost_of(prices, asked)
    assert {c.unit: c.usd_per_million for c in found.lines}["cached_input_token"] == Decimal("0.60")


def test_the_step_is_chosen_per_request_not_for_the_whole_day() -> None:
    # 1,000 requests of 1,000 tokens: each one is small, however many tokens the day has.
    found = cost_of(LONG, {"input_token": Decimal(1000)}, requests=1000)
    assert found.lines[0].usd_per_million == Decimal("3.00")


def test_a_unit_without_a_price_is_named_never_counted_as_zero() -> None:
    found = cost_of(LUNA, {"input_token": Decimal(100), "reasoning_token": Decimal(50)})
    assert found.unpriced == ["reasoning_token"]
    assert found.total_usd is None  # the page shows a notice, never $0
    assert found.lines[0].cost_usd == Decimal("0.0002000000")


def test_a_unit_asked_for_nothing_needs_no_price() -> None:
    found = cost_of(LUNA, {"input_token": Decimal(100), "reasoning_token": Decimal(0)})
    assert found.unpriced == []
    assert found.total_usd == Decimal("0.0002000000")


def test_hours_of_a_model_we_host_are_priced_like_any_unit() -> None:
    found = cost_of([line("hour", "1500000")], {"hour": Decimal("2.5")})
    assert found.total_usd == Decimal("3.7500000000")  # $1.50 an hour, written per million like every price


def test_no_floating_point_number_is_accepted() -> None:
    with pytest.raises(TypeError):
        cost_of(LUNA, {"input_token": 1.5})  # type: ignore[dict-item]


def test_a_huge_day_at_a_precise_price_loses_no_digit() -> None:
    # 10,000,000 requests of 1,000,000,000,000 tokens at $12,345,678.12345678 per million, worked out by hand.
    found = cost_of([line("input_token", "12345678.12345678")], {"input_token": Decimal(10**12)}, requests=10_000_000)
    assert found.total_usd == Decimal("123456781234567800000.0000000000")


def test_an_amount_is_shown_in_another_currency_with_two_decimals() -> None:
    assert in_currency(Decimal("1.2000000000"), Decimal("3.67250000")) == Decimal("4.41")  # 4.407
    assert in_currency(Decimal("0.125"), Decimal("1")) == Decimal("0.12")  # half to even


def test_the_lines_always_add_up_to_the_total() -> None:
    # Two lines of exactly half a tenth decimal each round to 0, so the total is 0 too, never a tenth decimal more.
    prices = [line("input_token", "0.00005"), line("output_token", "0.00005")]
    found = cost_of(prices, {"input_token": Decimal(1), "output_token": Decimal(1)})
    assert [c.cost_usd for c in found.lines] == [Decimal(0), Decimal(0)]
    assert found.total_usd == sum(c.cost_usd for c in found.lines)


def test_an_amount_is_written_as_plain_digits_never_with_an_exponent() -> None:
    assert money_text(Decimal("0E-10")) == "0.0000000000"
    assert money_text(Decimal("1.000E-7")) == "0.0000001000"
    assert money_text(Decimal("0E-8")) == "0.00000000"
