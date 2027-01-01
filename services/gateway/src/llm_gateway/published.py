"""The settings this Gateway copy uses: one checked version for each organization.

Control puts each new version in Valkey and says so on a channel. This copy hears it at once, and also looks for
itself every 5 seconds in case a message was missed. It checks the signature, then switches to the whole new
version at once: a call sees either the old version or the new one, never a mix. It saves a copy on its own disk,
so a restart works even while Control, the database and Valkey are all stopped.

A version that is broken, changed or signed with an unknown key is never used: the old one stays, the problem is
logged without any of the settings, and it is reported so the Worker raises an alert.
"""

import asyncio
import contextlib
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from llm_shared.published_settings import (
    CHANNEL,
    INDEX,
    BadRelease,
    Release,
    Verifier,
    instance_key,
    release_key,
    to_text,
)

log = logging.getLogger(__name__)
LOOK_EVERY = 5  # seconds
REPORT_KEEPS = 60  # seconds: a copy that stops reporting disappears from Valkey after this


@dataclass(frozen=True)
class Refusal:
    version: int | None
    reason: str
    at: float


class PublishedSettings:
    def __init__(self, verifier: Verifier, folder: Path, name: str) -> None:
        self._verifier, self._folder, self.name = verifier, folder, name
        self._held: dict[UUID, Release] = {}
        self.refused: dict[UUID, Refusal] = {}
        # Who each key fingerprint and each workload belongs to, across every organization held.
        self._keys: dict[str, UUID] = {}
        self._workloads: dict[tuple[str, str, str], UUID] = {}
        self._keys_by_org: dict[UUID, list[str]] = {}
        self._workloads_by_org: dict[UUID, list[tuple[str, str, str]]] = {}

    def get(self, organization_id: UUID) -> Release | None:
        return self._held.get(organization_id)

    def key(self, fingerprint: str) -> tuple[Release, dict[str, Any]] | None:
        """The version and the key with this fingerprint, if an active organization has it."""
        release = self._held.get(self._keys.get(fingerprint, UUID(int=0)))
        if release is None:
            return None
        found = next((k for k in release.snapshot.get("api_keys", []) if k["fingerprint"] == fingerprint), None)
        return (release, found) if found is not None else None

    def workload(self, issuer: str, subject: str, audience: str) -> tuple[Release, dict[str, Any]] | None:
        release = self._held.get(self._workloads.get((issuer, subject, audience), UUID(int=0)))
        if release is None:
            return None
        found = next(
            (
                w
                for w in release.snapshot.get("workloads", [])
                if (w["issuer"], w["subject"], w["audience"]) == (issuer, subject, audience)
            ),
            None,
        )
        return (release, found) if found is not None else None

    def _hold(self, release: Release) -> None:
        """Switches one organization to this version, and its keys and workloads with it. Only that organization's
        entries change, so taking a version costs the same however many organizations there are. Nothing here
        waits, so a call never sees a half-made switch."""
        org, snapshot = release.organization_id, release.snapshot
        for fp in self._keys_by_org.pop(org, ()):
            self._keys.pop(fp, None)
        for w in self._workloads_by_org.pop(org, ()):
            self._workloads.pop(w, None)
        keys = [k["fingerprint"] for k in snapshot.get("api_keys", [])]
        workloads = [(w["issuer"], w["subject"], w["audience"]) for w in snapshot.get("workloads", [])]
        self._keys.update(dict.fromkeys(keys, org))
        self._workloads.update(dict.fromkeys(workloads, org))
        self._keys_by_org[org], self._workloads_by_org[org] = keys, workloads
        self._held[org] = release

    def versions(self) -> dict[UUID, int]:
        return {org: r.version for org, r in self._held.items()}

    def _file(self, organization_id: UUID) -> Path:
        return self._folder / f"{organization_id}.json"

    def _refuse(self, organization_id: UUID, version: int | None, reason: str) -> None:
        self.refused[organization_id] = Refusal(version, reason, time.time())
        log.error(
            "Refused a settings version; the old one stays in use",
            extra={"organization_id": str(organization_id), "version": version, "reason": reason},
        )

    def load_from_disk(self) -> int:
        """At start: the copies saved on this disk. A damaged copy is left out and reported."""
        loaded = 0
        for file in sorted(self._folder.glob("*.json")):
            try:
                organization_id = UUID(file.stem)
            except ValueError:
                continue
            try:
                self._hold(self._verifier.verify(file.read_bytes(), organization_id))
                loaded += 1
            except (BadRelease, OSError) as e:
                self._refuse(organization_id, None, f"The copy on disk cannot be used: {e}")
        return loaded

    def offer(self, organization_id: UUID, text: str | bytes, version: int | None = None) -> bool:
        """Uses a version if it is well signed and newer than the one held. Returns whether it switched."""
        try:
            release = self._verifier.verify(text, organization_id)
        except BadRelease as e:
            self._refuse(organization_id, version, str(e))
            return False
        held = self._held.get(organization_id)
        if held is not None and release.version <= held.version:
            return False  # an older or the same version, for example from a Valkey restored from a backup
        self._save(release)
        self._hold(release)
        self.refused.pop(organization_id, None)
        return True

    def _save(self, release: Release) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        file = self._file(release.organization_id)
        part = file.with_suffix(".part")
        part.write_text(to_text(release), encoding="utf-8")
        os.replace(part, file)  # never half a file, even if the copy stops while writing

    async def look(self, store: Redis) -> None:
        """Takes every version newer than the one held, then reports what this copy uses."""
        index = await store.hgetall(INDEX)
        for raw_org, raw_version in index.items():
            try:
                organization_id, version = UUID(_text(raw_org)), int(raw_version)
            except ValueError:
                continue
            held = self._held.get(organization_id)
            if held is not None and version <= held.version:
                continue
            refused = self.refused.get(organization_id)
            if refused is not None and refused.version == version:
                continue  # already refused: reported once, not every 5 seconds
            text = await store.get(release_key(organization_id))
            if text is None:
                self._refuse(organization_id, version, "The version is listed but missing.")
                continue
            self.offer(organization_id, text, version)
        await self.report(store)

    async def report(self, store: Redis) -> None:
        report = {
            "versions": {str(org): v for org, v in self.versions().items()},
            "refused": {str(org): {"version": r.version, "reason": r.reason} for org, r in self.refused.items()},
        }
        await store.set(instance_key(self.name), json.dumps(report), ex=REPORT_KEEPS)

    async def follow(self, store: Redis, every: float = LOOK_EVERY) -> None:
        """Runs while the copy runs: looks when told, and at least every few seconds. Valkey may be away for a
        while: the copy then keeps what it has and tries again."""
        while True:
            try:
                async with store.pubsub() as channel:
                    await channel.subscribe(CHANNEL)
                    while True:
                        await self.look(store)
                        await _told_or_time_passed(channel, every)
            except RedisError, OSError:
                log.warning("Valkey cannot be reached; the settings in use stay the same")
                await asyncio.sleep(every)


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value


async def _told_or_time_passed(channel: object, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while (left := deadline - time.monotonic()) > 0:
        with contextlib.suppress(TimeoutError):
            message = await asyncio.wait_for(
                channel.get_message(ignore_subscribe_messages=True, timeout=left),  # type: ignore[attr-defined]
                timeout=left + 1,
            )
            if message is not None:
                return
