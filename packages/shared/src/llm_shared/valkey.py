"""The connection to Valkey, the fast store. Only commands that Redis also has are used."""

from pydantic import BaseModel
from redis.asyncio import Redis

from llm_shared.health import Check
from llm_shared.settings import Port, SecretFile


class ValkeySettings(BaseModel, frozen=True):
    valkey_host: str = "valkey"
    valkey_port: Port = 6379
    valkey_password: SecretFile


def connect(settings: ValkeySettings) -> Redis:
    return Redis(
        host=settings.valkey_host,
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
