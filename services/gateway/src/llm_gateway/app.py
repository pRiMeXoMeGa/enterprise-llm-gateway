"""The Gateway application. AI calls run through the frame of nine steps; chat answers from step 1.19."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from llm_gateway.call.attempt import Attempter
from llm_gateway.call.check import Checker
from llm_gateway.call.identify import Identifier
from llm_gateway.call.reply import Replier
from llm_gateway.call.route import Chooser
from llm_gateway.calls import Running, calls_router
from llm_gateway.errors import install_errors
from llm_gateway.frame import stages
from llm_gateway.limits import START, TimeLimits
from llm_gateway.providers import Providers
from llm_gateway.published import PublishedSettings
from llm_gateway.secrets import SecretCache
from llm_gateway.settings import GatewaySettings
from llm_gateway.tokens import Tokens, web_fetch
from llm_gateway.traces import start_traces
from llm_shared import valkey
from llm_shared.health import health_router
from llm_shared.logs import RequestIdMiddleware
from llm_shared.provider_route import LookUp, look_up
from llm_shared.published_settings import Verifier
from llm_shared.secret_store import open_store, readiness_check

STOPPING_SECONDS = 10.0


def create_app(
    settings: GatewaySettings,
    *,
    provider_transport: httpx.AsyncBaseTransport | None = None,
    look_up: LookUp = look_up,
    limits: TimeLimits = START,
) -> FastAPI:
    """provider_transport and look_up replace the network in tests only, and shorter limits are for tests too."""
    store = valkey.connect(settings)
    secrets = open_store(settings, writable=False)
    verifier = Verifier(settings.settings_public_key.get_secret_value().splitlines())
    published = PublishedSettings(verifier, settings.settings_folder, settings.gateway_name)
    tracer, stop_traces = start_traces(settings)
    region = settings.region_settings()
    # Only to fetch the signing keys of approved token issuers, which the region file lists.
    issuers = httpx.AsyncClient(timeout=5, follow_redirects=False)
    identifier = Identifier(published, region.name, Tokens(published, region.token_issuer_hosts, web_fetch(issuers)))
    providers = Providers(region, SecretCache(secrets), transport=provider_transport, look_up=look_up, limits=limits)
    running = Running()
    steps = stages(
        identifier,
        check_step=Checker(published).run,
        route_step=Chooser(published, region).run,
        attempt_step=Attempter(providers, limits).run,
        reply_step=Replier(published, region.name, limits).run,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        published.load_from_disk()  # before Valkey, so a restart works while Valkey is away
        following = asyncio.create_task(published.follow(store))
        yield
        await running.wait(STOPPING_SECONDS)  # calls that are still streaming, or recording what they used
        following.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await following
        await store.aclose()
        stop_traces()
        await issuers.aclose()
        await providers.aclose()

    app = FastAPI(title="Gateway API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.published = published
    install_errors(app)
    app.include_router(
        calls_router(
            tracer, identifier, published, settings.trust_proxy, steps, settings.max_body_bytes, running, limits
        )
    )
    app.include_router(health_router({"valkey": valkey.ping_check(store), "secret_store": readiness_check(secrets)}))
    app.add_middleware(RequestIdMiddleware)
    return app
