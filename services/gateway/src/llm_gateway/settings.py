"""The Gateway's settings. It has no database settings: it reads published settings and writes to the queue."""

from llm_shared.settings import Port, ServiceSettings
from llm_shared.valkey import ValkeySettings


class GatewaySettings(ServiceSettings, ValkeySettings, frozen=True):
    port: Port = 8000
