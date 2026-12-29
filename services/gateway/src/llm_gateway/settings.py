"""The Gateway's settings. It has no database settings: it reads published settings and writes to the queue.
It reads provider secrets from the secret store, and can never write them."""

from llm_shared.secret_store import SecretStoreSettings
from llm_shared.settings import Port, ServiceSettings
from llm_shared.valkey import ValkeySettings


class GatewaySettings(ServiceSettings, ValkeySettings, SecretStoreSettings, frozen=True):
    port: Port = 8000
