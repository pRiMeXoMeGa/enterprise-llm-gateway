"""Provider subscriptions, accounts and secrets, as the API file describes them. Every route depends on the one Guard
(operations.py), which also asks for the second factor again where the API file says so."""

import asyncio
from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import AfterValidator, BaseModel, Field, SecretStr, StringConstraints, model_validator

from llm_control.auth_api import Name
from llm_control.connection import sendable
from llm_control.operations import Acting, Guard
from llm_control.organizations_api import IfMatch, org_of, path_id, with_etag
from llm_control.providers import Providers
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

ConnectionType = Literal[
    "anthropic", "azure_foundry", "bedrock", "google", "openai", "openai_compatible", "sagemaker", "test_model"
]
SignInMethod = Literal["api_key", "cloud_identity", "private_network"]
# Only the server's name and port: the address rules in llm_shared.region say which ones are allowed.
Host = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
BasePath = Annotated[str, StringConstraints(max_length=200, pattern=r"^(/[A-Za-z0-9._~-]+)*$")]
PerMinute = Annotated[int, Field(ge=1, le=100_000_000)]


def _sendable(secret: SecretStr) -> SecretStr:
    if not sendable(secret):
        # Never the value itself: only what is wrong with it.
        raise ValueError("A secret holds only letters, digits and signs, without spaces or letters with accents.")
    return secret


Secret = Annotated[SecretStr, Field(min_length=1, max_length=4096), AfterValidator(_sendable)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SubscriptionInput(BaseModel, extra="forbid"):
    provider_id: UUID
    name: Name
    renews_on: date | None = None


class SubscriptionChange(BaseModel, extra="forbid"):
    provider_id: UUID | None = None
    name: Name | None = None
    renews_on: date | None = None  # the one field that may be emptied

    @model_validator(mode="after")
    def something_and_nothing_empty(self) -> SubscriptionChange:
        if not self.model_fields_set:
            raise ValueError("Send at least one change.")
        for field in self.model_fields_set - {"renews_on"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty.")
        return self


class AccountInput(BaseModel, extra="forbid"):
    subscription_id: UUID
    name: Name
    connection_type: ConnectionType
    sign_in_method: SignInMethod = "api_key"
    is_self_hosted: bool = False
    endpoint_host: Host
    base_path: BasePath = ""
    owner_id: UUID
    requests_per_minute: PerMinute | None = None
    tokens_per_minute: PerMinute | None = None
    plain_http: bool = False
    secret: Secret | None = None


class AccountChange(BaseModel, extra="forbid"):
    subscription_id: UUID | None = None
    name: Name | None = None
    connection_type: ConnectionType | None = None
    sign_in_method: SignInMethod | None = None
    is_self_hosted: bool | None = None
    endpoint_host: Host | None = None
    base_path: BasePath | None = None
    owner_id: UUID | None = None
    status: Literal["active", "disabled"] | None = None
    requests_per_minute: PerMinute | None = None  # may be emptied: no limit of our own
    tokens_per_minute: PerMinute | None = None
    plain_http: bool | None = None

    @model_validator(mode="after")
    def something_and_nothing_empty(self) -> AccountChange:
        if not self.model_fields_set:
            raise ValueError("Send at least one change.")
        for field in self.model_fields_set - {"requests_per_minute", "tokens_per_minute"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty.")
        return self


class CredentialInput(BaseModel, extra="forbid"):
    secret: Secret
    rotate_by: date | None = None


class RestoreInput(BaseModel, extra="forbid"):
    reason: Reason


def providers_router(guard: Guard, providers: Providers) -> APIRouter:
    router = APIRouter(prefix="/api/v1/organizations/{organization_id}")
    acting_as = Annotated[Acting, Depends(guard)]

    @router.get("/providers", name="listProviderChoices")
    async def list_provider_choices(
        acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(providers.list_providers, org_of(acting), acting.actor, limit, cursor)
        return found.body()

    # Subscriptions --------------------------------------------------------------------------------------------

    @router.get("/subscriptions", name="listSubscriptions")
    async def list_subscriptions(
        acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(providers.list_subscriptions, org_of(acting), acting.actor, limit, cursor)
        return found.body()

    @router.post("/subscriptions", status_code=201, name="createSubscription")
    async def create_subscription(body: SubscriptionInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(providers.create_subscription, org_of(acting), acting.actor, body.model_dump())

    @router.patch("/subscriptions/{subscription_id}", name="changeSubscription")
    async def change_subscription(
        subscription_id: str, body: SubscriptionChange, acting: acting_as, if_match: IfMatch = None
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            providers.change_subscription,
            org_of(acting),
            acting.actor,
            path_id(subscription_id),
            if_match,
            body.model_dump(exclude_unset=True),
        )

    @router.delete("/subscriptions/{subscription_id}", status_code=204, name="removeSubscription")
    async def remove_subscription(subscription_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(providers.remove_subscription, org_of(acting), acting.actor, path_id(subscription_id))
        return Response(status_code=204)

    # Accounts -------------------------------------------------------------------------------------------------

    @router.get("/accounts", name="listAccounts")
    async def list_accounts(
        acting: acting_as, subscription_id: UUID | None = None, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            providers.list_accounts, org_of(acting), acting.actor, subscription_id, limit, cursor
        )
        return found.body()

    @router.post("/accounts", status_code=201, name="createAccount")
    async def create_account(body: AccountInput, acting: acting_as, response: Response) -> dict[str, Any]:
        made = await providers.create_account(
            org_of(acting), acting.actor, body.model_dump(exclude={"secret"}), body.secret
        )
        return with_etag(made, response)

    @router.get("/accounts/{account_id}", name="getAccount")
    async def get_account(account_id: str, acting: acting_as, response: Response) -> dict[str, Any]:
        found = await asyncio.to_thread(providers.account, org_of(acting), acting.actor, path_id(account_id))
        return with_etag(found, response)

    @router.patch("/accounts/{account_id}", name="changeAccount")
    async def change_account(
        account_id: str, body: AccountChange, acting: acting_as, response: Response, if_match: IfMatch = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            providers.change_account,
            org_of(acting),
            acting.actor,
            path_id(account_id),
            if_match,
            body.model_dump(exclude_unset=True),
        )
        return with_etag(found, response)

    @router.delete("/accounts/{account_id}", status_code=204, name="removeAccount")
    async def remove_account(account_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(providers.remove_account, org_of(acting), acting.actor, path_id(account_id))
        return Response(status_code=204)

    @router.post("/accounts/{account_id}/test", name="testAccount")
    async def test_account(account_id: str, acting: acting_as) -> dict[str, Any]:
        answer = await providers.test_account(org_of(acting), acting.actor, path_id(account_id))
        return {"is_working": answer.is_working, "message": answer.message}

    # Secrets --------------------------------------------------------------------------------------------------

    @router.get("/accounts/{account_id}/credentials", name="listCredentials")
    async def list_credentials(
        account_id: str, acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            providers.list_credentials, org_of(acting), acting.actor, path_id(account_id), limit, cursor
        )
        return found.body()

    @router.post("/accounts/{account_id}/credentials", status_code=201, name="saveCredential")
    async def save_credential(account_id: str, body: CredentialInput, acting: acting_as) -> dict[str, Any]:
        return await providers.save_credential(
            org_of(acting), acting.actor, path_id(account_id), body.secret, body.rotate_by
        )

    @router.post("/accounts/{account_id}/credentials/{credential_id}/restore", name="restoreCredential")
    async def restore_credential(
        account_id: str, credential_id: str, body: RestoreInput, acting: acting_as
    ) -> dict[str, Any]:
        return await providers.restore_credential(
            org_of(acting), acting.actor, path_id(account_id), path_id(credential_id), body.reason
        )

    return router
