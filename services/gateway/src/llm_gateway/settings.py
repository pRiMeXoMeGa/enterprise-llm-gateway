"""The Gateway's settings. It has no database settings: it reads published settings and writes to the queue.
It reads provider secrets from the secret store, and can never write them."""

import socket
from pathlib import Path
from typing import Annotated

from pydantic import AnyHttpUrl, Field, field_validator

from llm_shared.secret_store import SecretStoreSettings
from llm_shared.settings import Port, SecretFile, ServiceSettings
from llm_shared.valkey import ValkeySettings, ValkeyUser


class GatewaySettings(ServiceSettings, ValkeySettings, SecretStoreSettings, frozen=True):
    port: Port = 8000
    valkey_user: ValkeyUser = "gateway"
    # The public half of Control's signing key, one per line while a key is being changed. Not a secret, but
    # given to the copy as a file, like its secrets.
    settings_public_key: SecretFile
    # Where this copy keeps the last good version of every organization, so it can start without Valkey.
    settings_folder: Path = Path("/var/lib/llm-gateway/settings")
    # Whether to believe the X-Real-IP header of the proxy in front of this copy, for the caller's address. Off:
    # the address the connection comes from, which a caller cannot choose.
    trust_proxy: bool = False
    # The largest body a call may send, in bytes. Images sent inside a request make it large.
    max_body_bytes: Annotated[int, Field(ge=1024, le=100 * 1024 * 1024)] = 20 * 1024 * 1024
    # Where traces are sent, over OpenTelemetry's web format, for example http://collector:4318/v1/traces. Off
    # when empty. Like every address, it must be inside the region.
    traces_url: AnyHttpUrl | None = None
    # The name this copy reports, so each copy can be seen apart.
    gateway_name: str = Field(
        default_factory=socket.gethostname, min_length=1, max_length=63, pattern=r"^[A-Za-z0-9._-]+$"
    )

    @field_validator("traces_url", mode="before")
    @classmethod
    def empty_means_off(cls, value: object) -> object:
        return None if value == "" else value
