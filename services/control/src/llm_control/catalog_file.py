"""The model catalog that comes with a release (data/catalog.toml), loaded into the database at each start.

Only what is missing is added. A model or a period of abilities already there is never changed: the platform owner
may have changed it since, and old requests keep the abilities of their time.
"""

import tomllib
from datetime import date
from importlib.resources import files
from typing import Annotated, Literal

from pydantic import AnyHttpUrl, BaseModel, Field

from llm_control.database import SYSTEM, Database

Kind = Literal["chat", "embedding", "speech_to_text", "text_to_speech", "rerank", "image", "live_voice"]


class Abilities(BaseModel, frozen=True, extra="forbid", populate_by_name=True):
    starts_on: Annotated[date, Field(alias="from")]
    context_tokens: Annotated[int, Field(gt=0)] | None = None
    max_output_tokens: Annotated[int, Field(gt=0)] | None = None
    input_media: list[str] = ["text"]
    supports_tools: bool = False
    supports_streaming: bool = False
    reasoning_levels: list[str] = []
    source_url: AnyHttpUrl | None = None


class CatalogModel(BaseModel, frozen=True, extra="forbid"):
    provider: str
    name: str
    made_by: str
    kind: Kind
    lifecycle: Literal["preview", "available", "deprecated", "retired"] = "available"
    vector_space: str | None = None
    is_open_weight: bool = False
    abilities: list[Abilities] = []


class Catalog(BaseModel, frozen=True, extra="forbid"):
    models: list[CatalogModel]


def read_catalog() -> Catalog:
    text = files("llm_control").joinpath("data/catalog.toml").read_text(encoding="utf-8")
    return Catalog.model_validate(tomllib.loads(text))


def load_catalog(platform_db: Database, catalog: Catalog) -> int:
    """Adds the models and periods of abilities that are missing. Returns how many rows it added."""
    added = 0
    with platform_db.region_wide("catalog.load", SYSTEM, writable=True) as tx:
        for m in catalog.models:
            provider = tx.row("select id from catalog.providers where code = %s", [m.provider])
            if provider is None:
                raise ValueError(f"The catalog names the provider {m.provider!r}, which the database does not have.")
            row = tx.row(
                "insert into catalog.models (provider_id, name, made_by, is_open_weight, kind, lifecycle,"
                " vector_space) values (%s, %s, %s, %s, %s, %s, %s)"
                " on conflict (provider_id, name) do nothing returning id",
                [provider["id"], m.name, m.made_by, m.is_open_weight, m.kind, m.lifecycle, m.vector_space],
            )
            if row is None:
                continue  # already there: whatever it says now stays
            added += 1
            tx.audit("catalog_model.load", "model", row["id"], after={"provider": m.provider, "name": m.name})
            ends = [a.starts_on for a in m.abilities[1:]] + [None]
            for a, until in zip(m.abilities, ends, strict=True):
                tx.execute(
                    "insert into catalog.model_capabilities (model_id, valid_during, context_tokens,"
                    " max_output_tokens, input_media, supports_tools, supports_streaming, reasoning_levels,"
                    " source_url) values (%s, tstzrange(%s::date, %s::date), %s, %s, %s, %s, %s, %s, %s)",
                    [
                        row["id"],
                        a.starts_on,
                        until,
                        a.context_tokens,
                        a.max_output_tokens,
                        a.input_media,
                        a.supports_tools,
                        a.supports_streaming,
                        a.reasoning_levels,
                        str(a.source_url) if a.source_url else None,
                    ],
                )
                added += 1
    return added
