"""The connection to Valkey, the fast store. Only commands that Redis also has are used."""

from typing import Annotated

from pydantic import BaseModel, Field
from redis.asyncio import Redis

from llm_shared.health import Check
from llm_shared.settings import Port, SecretFile

ValkeyUser = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_-]+$")]


class ValkeySettings(BaseModel, frozen=True):
    valkey_host: str = "valkey"
    valkey_port: Port = 6379
    # Each part has its own Valkey user with only what it needs. Each part's settings name it by default.
    valkey_user: ValkeyUser = "default"
    valkey_password: SecretFile


def connect(settings: ValkeySettings) -> Redis:
    return Redis(
        host=settings.valkey_host,
        username=settings.valkey_user,
        port=settings.valkey_port,
        password=settings.valkey_password.get_secret_value(),
        socket_connect_timeout=2,
        socket_timeout=2,
    )


def ping_check(client: Redis) -> Check:
    async def check() -> None:
        if not await client.ping():
            raise ConnectionError("Valkey did not answer")

    return check
