"""Prices, the calculator, price files, exchange rates and hosting costs, as the API file describes them. Every route
depends on the one Guard (operations.py), which takes its permission from the API file."""

import asyncio
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, BeforeValidator, Field, StringConstraints, model_validator

from llm_control.models import Models
from llm_control.models_api import Dollars, Tier, Unit, Words
from llm_control.operations import Acting, Guard
from llm_control.organizations_api import org_of, path_id
from llm_control.prices import Prices
from llm_shared.errors import ApiError
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

LARGEST_FILE = 1_000_000  # bytes
TOO_LARGE = ApiError(413, "file_too_large", "A price file may be up to 1 MB.")
NOT_CSV = ApiError(415, "not_csv", "Send the file as text/csv.")


def _no_float(value: Any) -> Any:
    if isinstance(value, float):
        raise ValueError("Send a whole number or decimal text, never a floating-point number.")
    return value


# A quantity for one request: a whole number, or text with up to four decimals, such as minutes of audio.
Quantity = Annotated[Decimal, BeforeValidator(_no_float), Field(ge=0, le=10**12, max_digits=17, decimal_places=4)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


class EstimateInput(BaseModel, extra="forbid"):
    model_id: UUID
    service_tier: Tier = "standard"
    quantities: Annotated[dict[Unit, Quantity], Field(min_length=1)]
    requests: Annotated[int, Field(strict=True, ge=1, le=10_000_000)] = 1
    at: AwareDatetime | None = None


# Saved in the audit log: no line breaks or other control characters.
ReasonText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00-\x1f\x7f]+$")
]


class Reason(BaseModel, extra="forbid"):
    reason: ReasonText


class ExchangeRateInput(BaseModel, extra="forbid"):
    currency: Currency
    rate_date: date
    units_per_usd: Dollars
    source: Words

    @model_validator(mode="after")
    def another_currency(self) -> ExchangeRateInput:
        if self.currency == "USD":
            raise ValueError("Costs are kept in US dollars, so a rate is for another currency.")
        if Decimal(self.units_per_usd) <= 0:
            raise ValueError("A rate is more than zero.")
        return self


class HostingCostInput(BaseModel, extra="forbid"):
    deployment_id: UUID
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    servers: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,6}(\.[0-9]{1,2})?$")]
    cost_usd: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,10}(\.[0-9]{1,10})?$")]
    source: Literal["cloud_bill", "estimate", "manual"] = "manual"

    @model_validator(mode="after")
    def some_servers(self) -> HostingCostInput:
        if Decimal(self.servers) <= 0:
            raise ValueError("At least part of one server.")
        return self


def _file(text: str, name: str) -> Response:
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return Response(text, media_type="text/csv; charset=utf-8", headers=headers)


def prices_router(guard: Guard, models: Models, prices: Prices) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    acting_as = Annotated[Acting, Depends(guard)]
    org = "/organizations/{organization_id}"
    Accept = Annotated[str, Header(max_length=500)]

    @router.get(org + "/prices", name="listPrices", response_model=None)
    async def list_prices(
        acting: acting_as,
        model_id: UUID | None = None,
        status: Literal["proposed", "approved", "rejected"] | None = None,
        on_date: AwareDatetime | None = None,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Cursor = None,
        accept: Accept = "application/json",
    ) -> dict[str, Any] | Response:
        if "text/csv" in accept:
            text = await asyncio.to_thread(prices.export, org_of(acting), acting.actor, model_id, status, on_date)
            return _file(text, "prices.csv")
        found = await asyncio.to_thread(
            models.list_prices, org_of(acting), acting.actor, model_id, status, on_date, limit, cursor
        )
        return found.body()

    @router.post(org + "/prices/import", status_code=201, name="importPrices")
    async def import_prices(acting: acting_as, request: Request) -> dict[str, Any]:
        if not request.headers.get("content-type", "").startswith("text/csv"):
            raise NOT_CSV
        body = bytearray()
        async for part in request.stream():
            body += part
            if len(body) > LARGEST_FILE:
                raise TOO_LARGE
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise NOT_CSV from None
        made = await asyncio.to_thread(prices.import_file, org_of(acting), acting.actor, text)
        return {"items": made}

    @router.post(org + "/prices/{price_id}/decline", name="declineContractPrice")
    async def decline_contract_price(price_id: str, body: Reason, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(
            prices.decline_contract_price, org_of(acting), acting.actor, path_id(price_id), body.reason
        )

    @router.post(org + "/cost-estimate", name="estimateCost")
    async def estimate_cost(body: EstimateInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(
            prices.estimate,
            org_of(acting),
            acting.actor,
            body.model_id,
            body.service_tier,
            {str(k): v for k, v in body.quantities.items()},
            body.requests,
            body.at,
        )

    @router.get(org + "/hosting-costs", name="listHostingCosts", response_model=None)
    async def list_hosting_costs(
        acting: acting_as,
        since: Annotated[AwareDatetime | None, Query(alias="from")] = None,
        until: AwareDatetime | None = None,
        deployment_id: UUID | None = None,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Cursor = None,
        accept: Accept = "application/json",
    ) -> dict[str, Any] | Response:
        if "text/csv" in accept:
            text, more = await asyncio.to_thread(
                prices.export_hosting_costs, org_of(acting), acting.actor, since, until, deployment_id, cursor
            )
            answer = _file(text, "hosting-costs.csv")
            if more is not None:
                answer.headers["X-Next-Cursor"] = more  # the file holds part of what was found
            return answer
        found = await asyncio.to_thread(
            prices.list_hosting_costs, org_of(acting), acting.actor, since, until, deployment_id, limit, cursor
        )
        return found.body()

    @router.post(org + "/hosting-costs", status_code=201, name="addHostingCost")
    async def add_hosting_cost(body: HostingCostInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(prices.add_hosting_cost, org_of(acting), acting.actor, body.model_dump())

    # The region's exchange rates and public prices, for platform owners ------------------------------------------

    @router.get("/region/exchange-rates", name="listExchangeRates")
    async def list_exchange_rates(
        acting: acting_as, currency: Currency | None = None, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(prices.list_exchange_rates, acting.actor, currency, limit, cursor)
        return found.body()

    @router.post("/region/exchange-rates", status_code=201, name="addExchangeRate")
    async def add_exchange_rate(body: ExchangeRateInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(prices.add_exchange_rate, acting.actor, body.model_dump())

    @router.post("/region/prices/{price_id}/decline", name="declinePublicPrice")
    async def decline_public_price(price_id: str, body: Reason, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(prices.decline_public_price, acting.actor, path_id(price_id), body.reason)

    return router
