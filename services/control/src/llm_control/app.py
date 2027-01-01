"""The Control application: the API behind the admin website."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, FastAPI

from llm_control.abilities import AbilityTests
from llm_control.access import SignedIn, signed_in
from llm_control.accounts import Accounts
from llm_control.api_keys import ApiKeys
from llm_control.api_keys_api import api_keys_router
from llm_control.audit_api import audit_router
from llm_control.audit_log import AuditLog, FingerprintFolder
from llm_control.auth_api import MailSender, auth_router
from llm_control.catalog_file import load_catalog, read_catalog
from llm_control.connection import ProviderCalls
from llm_control.database import Database, Unreachable, readiness
from llm_control.domain_proof import DomainProof
from llm_control.first_setup import FirstSetup
from llm_control.invitations import Invitations
from llm_control.mail import Mailer
from llm_control.me_api import me_router
from llm_control.microsoft import Microsoft
from llm_control.microsoft_accounts import MicrosoftAccounts
from llm_control.microsoft_api import microsoft_router
from llm_control.models import Models
from llm_control.models_api import models_router
from llm_control.my_account import MyAccount
from llm_control.operations import Guard, api_routes, check_routes
from llm_control.organizations import Organizations
from llm_control.organizations_api import organizations_router
from llm_control.origin import SameOriginOnly
from llm_control.passwords import leaked, stand_in_hash
from llm_control.pending_sign_in import PendingSignIns
from llm_control.people import People
from llm_control.permissions import NOT_ALLOWED, Permissions
from llm_control.prices import Prices
from llm_control.prices_api import prices_router
from llm_control.projects import Projects
from llm_control.projects_api import projects_router
from llm_control.providers import Providers
from llm_control.providers_api import providers_router
from llm_control.publisher import Publisher
from llm_control.releases import Releases
from llm_control.releases_api import releases_router
from llm_control.second_steps import SecondSteps
from llm_control.sessions import SessionLimits, Sessions
from llm_control.settings import ControlSettings
from llm_control.setup_api import setup_router
from llm_control.sign_in_settings import SignInSettings
from llm_control.sign_in_settings_api import sign_in_settings_router
from llm_control.throttle import Throttle
from llm_shared import valkey
from llm_shared.errors import install_error_handlers
from llm_shared.health import health_router
from llm_shared.logs import RequestIdMiddleware
from llm_shared.published_settings import Signer
from llm_shared.secret_store import open_store, readiness_check

log = logging.getLogger(__name__)


def create_app(settings: ControlSettings) -> FastAPI:
    store = valkey.connect(settings)
    secrets = open_store(settings, writable=True)
    db = Database(settings)
    sign_in_db = Database(settings.login("app_sign_in", settings.sign_in_database_password))
    platform_db = Database(settings.login("app_platform", settings.platform_database_password), size=2)
    publisher = Publisher(db, platform_db, store, Signer(settings.settings_signing_key))
    # Published settings follow every saved change of an organization, and of the whole region.
    db.after_change(publisher.changed)
    platform_db.after_change(publisher.changed)
    sessions = Sessions(
        sign_in_db,
        SessionLimits(
            idle=timedelta(hours=settings.session_idle_hours), at_most=timedelta(days=settings.session_max_days)
        ),
    )
    region = settings.region_settings().name
    second_steps = SecondSteps(sign_in_db, secrets, region)
    accounts = Accounts(sign_in_db, sessions.limits, second_steps, settings.leaked_passwords_file)
    setup = FirstSetup(sign_in_db, accounts, sessions.limits, region)
    throttle = Throttle(store, settings)
    mails = MailSender(settings, Mailer(settings))
    pending = PendingSignIns(store)
    microsoft = None
    if settings.microsoft_client_id is not None and settings.microsoft_client_secret is not None:
        microsoft = Microsoft(
            settings.microsoft_client_id,
            settings.microsoft_client_secret.get_secret_value(),
            str(settings.microsoft_sign_in_address),
            str(settings.public_url).rstrip("/") + "/api/v1/auth/microsoft/callback",
        )

    calls = ProviderCalls(settings.region_settings())
    providers = Providers(db, secrets, calls, settings.region_settings())
    models = Models(db, platform_db, providers, AbilityTests(calls), settings.region_settings(), mails.send)

    async def revoke_old_secrets() -> None:
        """Move 3 of a change of secret: once a minute, old secrets whose ten minutes are over are switched off."""
        while True:
            await asyncio.sleep(60)
            try:
                await asyncio.to_thread(providers.revoke_due)
            except Exception:
                log.exception("Old provider secrets could not be switched off; trying again in a minute")

    def load_the_catalog() -> bool:
        """The catalog of this release: only what is missing is added, so a change by the platform owner stays.
        Whether it worked: a copy starts even while its database cannot be reached, and says it is not ready."""
        try:
            load_catalog(platform_db, read_catalog())
        except Unreachable:
            log.warning("The model catalog could not be loaded yet; trying again in ten seconds")
            return False
        return True

    async def load_the_catalog_later() -> None:
        while not await asyncio.to_thread(load_the_catalog):
            await asyncio.sleep(10)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Ready before the first sign-in, so the first answer is not slower than the others.
        await asyncio.to_thread(stand_in_hash)
        await asyncio.to_thread(leaked, settings.leaked_passwords_file)
        # Tried once before the first answer, so the catalog is there from the start when the database answers.
        loaded = await asyncio.to_thread(load_the_catalog)
        loading = asyncio.create_task(asyncio.sleep(0) if loaded else load_the_catalog_later())
        revoking = asyncio.create_task(revoke_old_secrets())
        publishing = asyncio.create_task(publisher.run())
        yield
        for task in (publishing, revoking, loading):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if microsoft is not None:
            await microsoft.aclose()
        await store.aclose()
        db.close()
        sign_in_db.close()
        platform_db.close()

    app = FastAPI(title="Control API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.include_router(health_router({**readiness(db, store), "secret_store": readiness_check(secrets)}))

    app.include_router(auth_router(settings, accounts, sessions, throttle, mails, pending))
    permissions = Permissions(sign_in_db)
    sign_in_settings = SignInSettings(db, DomainProof(secrets))
    microsoft_accounts = MicrosoftAccounts(sign_in_db, sessions.limits)
    audit = AuditLog(db, FingerprintFolder(settings.audit_fingerprint_folder), settings.audit_copy_seconds)
    guard = Guard(settings, sessions, permissions, audit.refused)
    app.include_router(
        microsoft_router(
            settings,
            microsoft,
            microsoft_accounts,
            sessions,
            throttle,
            pending,
            store,
            permissions,
            sign_in_settings,
            guard,
        )
    )
    my = MyAccount(sign_in_db)
    app.include_router(me_router(settings, accounts, sessions, my, throttle, second_steps))
    app.include_router(setup_router(settings, sessions, setup, throttle, mails))
    app.include_router(sign_in_settings_router(guard, sign_in_settings))
    organizations = Organizations(platform_db, settings.region_settings())
    people = People(db, sessions.end_all_of)
    app.include_router(
        organizations_router(
            settings, sessions, guard, organizations, people, Invitations(sign_in_db), setup, mails, throttle
        )
    )
    app.include_router(audit_router(guard, audit))
    app.include_router(projects_router(guard, Projects(db, settings.region_settings(), str(settings.public_url))))
    app.include_router(providers_router(guard, providers))
    app.include_router(models_router(guard, models))
    app.include_router(prices_router(guard, models, Prices(db, platform_db)))
    app.include_router(releases_router(guard, Releases(db)))
    app.include_router(api_keys_router(guard, ApiKeys(db, settings.region), permissions))
    app.state.publisher = publisher
    app.state.providers = providers  # for the clean-up loop's test
    app.state.platform_database = platform_db  # for the test that loads the catalog again

    @app.get("/api/v1/stand-ins", name="listStandIns")
    async def list_stand_ins(
        session: Annotated[SignedIn, Depends(signed_in(settings.session_key, sessions))],
    ) -> dict[str, list[str]]:
        """Only for administrators: platform owners and those who manage an organization."""
        if not await asyncio.to_thread(my.is_administrator, session.user_id, session.session_id):
            raise NOT_ALLOWED
        return {"stand_ins": settings.stand_ins()}

    check_routes(api_routes(app))  # every route of an organization or the region has its permission check
    install_error_handlers(app)
    app.add_middleware(SameOriginOnly, website=settings.public_url)
    app.add_middleware(RequestIdMiddleware)  # added last, so it runs first and every answer has a request ID
    return app
