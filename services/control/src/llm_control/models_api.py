"""The model catalog, connected models, their abilities, the models of each project, and prices, as the API file
describes them. Every route depends on the one Guard (operations.py), which takes its permission from the API file
and asks for the second factor again where the API file says so."""

import asyncio
from datetime import date
from typing import Annotated, Any, ClassVar, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import AnyHttpUrl, AwareDatetime, BaseModel, Field, StringConstraints, model_validator

from llm_control.auth_api import Name
from llm_control.models import Models
from llm_control.operations import Acting, Guard
from llm_control.organizations_api import IfMatch, org_of, path_id
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

Code = Annotated[str, StringConstraints(max_length=60, pattern=r"^[a-z0-9][a-z0-9-]*$")]
# No line breaks or other control characters: a name goes into mail subjects and logs.
ModelName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")
]
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Tokens = Annotated[int, Field(gt=0, le=100_000_000)]
Kind = Literal["chat", "embedding", "speech_to_text", "text_to_speech", "rerank", "image", "live_voice"]
Lifecycle = Literal["preview", "available", "deprecated", "retired"]
Tier = Literal["standard", "batch", "priority", "reserved"]
Format = Literal["chat_completions", "responses", "messages", "converse", "generate_content", "embeddings"]
Unit = Literal[
    "input_token",
    "cached_input_token",
    "cache_write_token",
    "output_token",
    "reasoning_token",
    "audio_input_token",
    "audio_output_token",
    "image_input_token",
    "audio_minute",
    "character",
    "image",
    "search",
    "hour",
]
# US dollars as exact decimal text, never a floating-point number: at most 12 digits before the point and 8 after.
Dollars = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,12}(\.[0-9]{1,8})?$")]


class SomeChange(BaseModel, extra="forbid"):
    """A change sends at least one field, and only the fields listed in EMPTY_OK may be emptied."""

    EMPTY_OK: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def something_and_nothing_empty(self) -> SomeChange:
        if not self.model_fields_set:
            raise ValueError("Send at least one change.")
        for field in self.model_fields_set - self.EMPTY_OK:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty.")
        return self


class ProviderInput(BaseModel, extra="forbid"):
    code: Code
    name: Name
    status_page_url: AnyHttpUrl | None = None


class ProviderChange(SomeChange):
    EMPTY_OK = frozenset({"status_page_url"})
    code: Code | None = None
    name: Name | None = None
    status_page_url: AnyHttpUrl | None = None


class ModelInput(BaseModel, extra="forbid"):
    provider_id: UUID
    name: ModelName
    made_by: Name
    is_open_weight: bool = False
    kind: Kind
    lifecycle: Lifecycle = "preview"
    vector_space: ModelName | None = None
    released_on: date | None = None
    retires_on: date | None = None


class ModelChange(SomeChange):
    EMPTY_OK = frozenset({"vector_space", "released_on", "retires_on"})
    provider_id: UUID | None = None
    name: ModelName | None = None
    made_by: Name | None = None
    is_open_weight: bool | None = None
    kind: Kind | None = None
    lifecycle: Lifecycle | None = None
    vector_space: ModelName | None = None
    released_on: date | None = None
    retires_on: date | None = None


class Period(BaseModel, extra="forbid", populate_by_name=True):
    starts: Annotated[AwareDatetime | None, Field(alias="from")] = None
    until: AwareDatetime | None = None

    def given(self) -> dict[str, Any]:
        return {"from": self.starts, "until": self.until}


class Start(BaseModel, extra="forbid", populate_by_name=True):
    """When a period of abilities starts. It has no end of its own: the next period ends it."""

    starts: Annotated[AwareDatetime | None, Field(alias="from")] = None

    def given(self) -> dict[str, Any]:
        return {"from": self.starts}


class CapabilitiesInput(BaseModel, extra="forbid"):
    valid_during: Start = Start()
    context_tokens: Tokens | None = None
    max_output_tokens: Tokens | None = None
    input_media: list[Literal["text", "image", "audio", "video", "document"]] = ["text"]
    supports_tools: bool = False
    supports_streaming: bool = False
    reasoning_levels: list[Annotated[str, StringConstraints(max_length=30)]] = []
    extra: dict[str, Any] = {}
    source_url: AnyHttpUrl | None = None


class DeploymentInput(BaseModel, extra="forbid"):
    account_id: UUID
    model_id: UUID
    provider_model_name: ModelName
    service_tier: Tier = "standard"
    accepts_formats: Annotated[list[Format], Field(min_length=1, max_length=6)]
    processing_location: Code
    status: Literal["waiting", "preview", "enabled"] = "waiting"


class DeploymentChange(SomeChange):
    provider_model_name: ModelName | None = None
    service_tier: Tier | None = None
    accepts_formats: Annotated[list[Format], Field(min_length=1, max_length=6)] | None = None
    processing_location: Code | None = None
    status: Literal["waiting", "preview", "enabled", "disabled"] | None = None


class ProjectModelInput(BaseModel, extra="forbid"):
    model_id: UUID
    expires_at: AwareDatetime | None = None


class PriceLine(BaseModel, extra="forbid"):
    unit: Unit
    from_input_tokens: Annotated[int, Field(ge=0, le=2_147_483_647)] = 0  # the database keeps a 32-bit number
    usd_per_million: Dollars


class PriceInput(BaseModel, extra="forbid"):
    model_id: UUID
    service_tier: Tier = "standard"
    valid_during: Period = Period()
    basis: Literal["provider_price", "contract_price", "internal_rate"] | None = None
    source: Words
    lines: Annotated[list[PriceLine], Field(min_length=1, max_length=30)]

    def fields(self) -> dict[str, Any]:
        found = self.model_dump(exclude={"valid_during", "basis"})
        found["valid_during"] = self.valid_during.given()
        return found | ({"basis": self.basis} if self.basis else {})


def models_router(guard: Guard, models: Models) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    acting_as = Annotated[Acting, Depends(guard)]
    org = "/organizations/{organization_id}"

    # The catalog, for every signed-in person ---------------------------------------------------------------------

    @router.get("/models", name="listCatalogModels")
    async def list_catalog_models(
        acting: acting_as,
        search: Annotated[str, StringConstraints(max_length=100)] | None = None,
        kind: Kind | None = None,
        lifecycle: Lifecycle | None = None,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            models.list_catalog_models, acting.actor, search, kind, lifecycle, limit, cursor
        )
        return found.body()

    @router.get("/models/{model_id}", name="getCatalogModel")
    async def get_catalog_model(model_id: str, acting: acting_as, response: Response) -> dict[str, Any]:
        found = await asyncio.to_thread(models.catalog_model, acting.actor, path_id(model_id))
        response.headers["ETag"] = found["etag"]
        return found

    # The region's catalog, for the platform owner ----------------------------------------------------------------

    @router.get("/region/providers", name="listProviders")
    async def list_providers(acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, Any]:
        return (await asyncio.to_thread(models.list_region_providers, acting.actor, limit, cursor)).body()

    @router.post("/region/providers", status_code=201, name="createProvider")
    async def create_provider(body: ProviderInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(models.create_provider, acting.actor, body.model_dump(mode="json"))

    @router.patch("/region/providers/{provider_id}", name="changeProvider")
    async def change_provider(
        provider_id: str, body: ProviderChange, acting: acting_as, if_match: IfMatch = None
    ) -> dict[str, Any]:
        changes = body.model_dump(mode="json", exclude_unset=True)
        return await asyncio.to_thread(models.change_provider, acting.actor, path_id(provider_id), if_match, changes)

    @router.post("/region/models", status_code=201, name="addCatalogModel")
    async def add_catalog_model(body: ModelInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(models.add_catalog_model, acting.actor, body.model_dump(exclude_unset=True))

    @router.patch("/region/models/{model_id}", name="changeCatalogModel")
    async def change_catalog_model(
        model_id: str, body: ModelChange, acting: acting_as, if_match: IfMatch = None
    ) -> dict[str, Any]:
        changes = body.model_dump(exclude_unset=True)
        return await asyncio.to_thread(models.change_catalog_model, acting.actor, path_id(model_id), if_match, changes)

    @router.post("/region/models/{model_id}/capabilities", status_code=201, name="setCapabilities")
    async def set_capabilities(model_id: str, body: CapabilitiesInput, acting: acting_as) -> dict[str, Any]:
        fields = body.model_dump(mode="json", exclude={"valid_during"})
        fields["valid_during"] = body.valid_during.given()
        return await asyncio.to_thread(models.set_capabilities, acting.actor, path_id(model_id), fields)

    @router.get("/region/organizations/{organization_id}/models", name="listOrganizationModels")
    async def list_organization_models(
        acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(models.list_organization_models, acting.actor, org_of(acting), limit, cursor)
        return found.body()

    @router.put("/region/organizations/{organization_id}/models", status_code=204, name="replaceOrganizationModels")
    async def replace_organization_models(
        body: Annotated[list[UUID], Field(max_length=1000)], acting: acting_as
    ) -> Response:
        await asyncio.to_thread(models.replace_organization_models, acting.actor, org_of(acting), body)
        return Response(status_code=204)

    @router.post("/region/prices", status_code=201, name="proposePublicPrice")
    async def propose_public_price(body: PriceInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(models.propose_public_price, acting.actor, body.fields())

    @router.post("/region/prices/{price_id}/approve", name="approvePublicPrice")
    async def approve_public_price(price_id: str, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(models.approve_public_price, acting.actor, path_id(price_id))

    # An organization's models ------------------------------------------------------------------------------------

    @router.get(org + "/allowed-models", name="listAllowedModels")
    async def list_allowed_models(
        acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(models.list_allowed_models, org_of(acting), acting.actor, limit, cursor)
        return found.body()

    @router.get(org + "/locations", name="listApprovedLocations")
    async def list_approved_locations(acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(models.list_places, org_of(acting), acting.actor)

    @router.post(org + "/accounts/{account_id}/discover", name="discoverModels")
    async def discover_models(account_id: str, acting: acting_as) -> dict[str, Any]:
        return await models.discover(org_of(acting), acting.actor, path_id(account_id))

    @router.get(org + "/deployments", name="listDeployments")
    async def list_deployments(
        acting: acting_as,
        account_id: UUID | None = None,
        status: Literal["waiting", "preview", "enabled", "disabled", "retired"] | None = None,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            models.list_deployments, org_of(acting), acting.actor, account_id, status, limit, cursor
        )
        return found.body()

    @router.post(org + "/deployments", status_code=201, name="createDeployment")
    async def create_deployment(body: DeploymentInput, acting: acting_as, response: Response) -> dict[str, Any]:
        made = await asyncio.to_thread(models.create_deployment, org_of(acting), acting.actor, body.model_dump())
        response.headers["ETag"] = made["etag"]
        return made

    @router.get(org + "/deployments/{deployment_id}", name="getDeployment")
    async def get_deployment(deployment_id: str, acting: acting_as, response: Response) -> dict[str, Any]:
        found = await asyncio.to_thread(models.deployment, org_of(acting), acting.actor, path_id(deployment_id))
        response.headers["ETag"] = found["etag"]
        return found

    @router.patch(org + "/deployments/{deployment_id}", name="changeDeployment")
    async def change_deployment(
        deployment_id: str, body: DeploymentChange, acting: acting_as, response: Response, if_match: IfMatch = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            models.change_deployment,
            org_of(acting),
            acting.actor,
            path_id(deployment_id),
            if_match,
            body.model_dump(exclude_unset=True),
        )
        response.headers["ETag"] = found["etag"]
        return found

    @router.delete(org + "/deployments/{deployment_id}", status_code=204, name="removeDeployment")
    async def remove_deployment(deployment_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(models.remove_deployment, org_of(acting), acting.actor, path_id(deployment_id))
        return Response(status_code=204)

    @router.get(org + "/deployments/{deployment_id}/ability-tests", name="listAbilityTests")
    async def list_ability_tests(
        deployment_id: str, acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            models.list_ability_tests, org_of(acting), acting.actor, path_id(deployment_id), limit, cursor
        )
        return found.body()

    @router.post(org + "/deployments/{deployment_id}/ability-tests", name="testAbilities")
    async def test_abilities(deployment_id: str, acting: acting_as) -> dict[str, Any]:
        return await models.test_abilities(org_of(acting), acting.actor, path_id(deployment_id))

    @router.get(org + "/projects/{project_id}/models", name="listProjectModels")
    async def list_project_models(
        project_id: str, acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            models.list_project_models, org_of(acting), acting.actor, path_id(project_id), limit, cursor
        )
        return found.body()

    @router.post(org + "/projects/{project_id}/models", status_code=201, name="allowProjectModel")
    async def allow_project_model(project_id: str, body: ProjectModelInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(
            models.allow_project_model, org_of(acting), acting.actor, path_id(project_id), body.model_dump()
        )

    @router.delete(org + "/projects/{project_id}/models/{model_id}", status_code=204, name="removeProjectModel")
    async def remove_project_model(project_id: str, model_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(
            models.remove_project_model, org_of(acting), acting.actor, path_id(project_id), path_id(model_id)
        )
        return Response(status_code=204)

    @router.get(org + "/prices", name="listPrices")
    async def list_prices(
        acting: acting_as,
        model_id: UUID | None = None,
        status: Literal["proposed", "approved", "rejected"] | None = None,
        on_date: AwareDatetime | None = None,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            models.list_prices, org_of(acting), acting.actor, model_id, status, on_date, limit, cursor
        )
        return found.body()

    @router.post(org + "/prices", status_code=201, name="proposeContractPrice")
    async def propose_contract_price(body: PriceInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(models.propose_contract_price, org_of(acting), acting.actor, body.fields())

    @router.post(org + "/prices/{price_id}/approve", name="approveContractPrice")
    async def approve_contract_price(price_id: str, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(models.approve_contract_price, org_of(acting), acting.actor, path_id(price_id))

    return router
