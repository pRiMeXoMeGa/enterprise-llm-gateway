"""The Gateway's settings. It has no database settings: it reads published settings and writes to the queue.
It reads provider secrets from the secret store, and can never write them."""

import socket
from pathlib import Path

from pydantic import Field

from llm_shared.secret_store import SecretStoreSettings
from llm_shared.settings import Port, SecretFile, ServiceSettings
from llm_shared.valkey import ValkeySettings


class GatewaySettings(ServiceSettings, ValkeySettings, SecretStoreSettings, frozen=True):
    port: Port = 8000
    # The public half of Control's signing key, one per line while a key is being changed. Not a secret, but
    # given to the copy as a file, like its secrets.
    settings_public_key: SecretFile
    # Where this copy keeps the last good version of every organization, so it can start without Valkey.
    settings_folder: Path = Path("/var/lib/llm-gateway/settings")
    # The name this copy reports, so each copy can be seen apart.
    gateway_name: str = Field(
        default_factory=socket.gethostname, min_length=1, max_length=63, pattern=r"^[A-Za-z0-9._-]+$"
    )
