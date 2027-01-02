"""The cost of one answer, from the prices in the published settings, with the one formula in llm_shared.cost.

The price in force is the company's contract price at that moment, or else the region's public price, for the
service tier of the connected model. An answer whose units are not all priced has no total: never $0, never a guess.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from llm_gateway.adapters import Usage
from llm_shared.cost import Line, cost_of, money_text


@dataclass(frozen=True)
class Priced:
    total_usd: Decimal | None
    is_complete: bool

    def shown(self) -> dict[str, Any]:
        return {
            "total_usd": money_text(self.total_usd) if self.total_usd is not None else None,
            "is_complete": self.is_complete,
        }


def price_in_force(snapshot: dict[str, Any], model_id: str, tier: str, at: datetime) -> list[Line] | None:
    found = [
        p
        for p in snapshot.get("prices", [])
        if p["model_id"] == model_id and p["service_tier"] == tier and _during(p["valid_during"], at)
    ]
    chosen = next((p for p in found if p["kind"] == "contract"), None) or next(
        (p for p in found if p["kind"] == "public"), None
    )
    if chosen is None:
        return None
    return [Line(x["unit"], int(x["from_input_tokens"]), Decimal(x["usd_per_million"])) for x in chosen["lines"]]


def _during(period: dict[str, str | None], at: datetime) -> bool:
    start, end = period.get("from"), period.get("until")
    return (start is None or datetime.fromisoformat(start) <= at) and (end is None or at < datetime.fromisoformat(end))


def priced(lines: list[Line] | None, usage: Usage) -> Priced:
    if lines is None:
        return Priced(None, False)
    cost = cost_of(lines, usage.quantities({line.unit for line in lines}))
    # Counts the Gateway estimated, as a stream ended early, make a cost that is not complete.
    return Priced(cost.total_usd, cost.total_usd is not None and not usage.estimated)
