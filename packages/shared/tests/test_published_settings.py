"""A published settings version is signed by Control and checked by every Gateway copy before it is used."""

import base64
import json
import uuid
from decimal import Decimal

import pytest

from llm_shared.published_settings import (
    BadRelease,
    Signer,
    Verifier,
    canonical,
    from_text,
    new_key_pair,
    to_text,
)

ORG = uuid.UUID("01a2cc39-0000-7000-8000-000000000001")
OTHER = uuid.UUID("01a2cc39-0000-7000-8000-000000000002")
SNAPSHOT = {"status": "active", "models": [{"name": "test-chat", "usd_per_million": "2.50"}]}


@pytest.fixture
def keys() -> tuple[Signer, Verifier]:
    private, public = new_key_pair()
    return Signer(private), Verifier([public])


def test_a_signed_version_is_accepted_as_it_was_signed(keys: tuple[Signer, Verifier]) -> None:
    signer, verifier = keys
    release = signer.sign(ORG, 3, SNAPSHOT)
    got = verifier.verify(to_text(release), ORG)
    assert (got.organization_id, got.version, got.snapshot, got.key_name) == (ORG, 3, SNAPSHOT, signer.key_name)


def test_the_key_name_comes_from_the_public_key_so_the_gateway_knows_which_key_signed() -> None:
    private, public = new_key_pair()
    assert Signer(private).key_name == Verifier([public]).key_names[0]
    assert Signer(private).key_name.startswith("ed25519-")
    assert Signer(new_key_pair()[0]).key_name != Signer(private).key_name
    assert Signer(private).public_key == public


def _tampered(text: str, change: dict[str, object]) -> str:
    sent = json.loads(text)
    sent.update(change)
    return json.dumps(sent)


@pytest.mark.parametrize(
    "change",
    [
        {"snapshot": {"status": "active", "models": []}},  # a setting changed after signing
        {"version": 4},  # an old version sent again under a new number
        {"organization_id": str(OTHER)},  # one company's settings sent to another
        {"signature": base64.b64encode(b"x" * 64).decode()},
        {"checksum": base64.b64encode(b"y" * 32).decode()},
    ],
)
def test_a_changed_version_is_refused(keys: tuple[Signer, Verifier], change: dict[str, object]) -> None:
    signer, verifier = keys
    text = _tampered(to_text(signer.sign(ORG, 3, SNAPSHOT)), change)
    with pytest.raises(BadRelease):
        verifier.verify(text, uuid.UUID(str(change.get("organization_id", ORG))))


def test_a_version_for_another_company_is_refused_even_when_well_signed(keys: tuple[Signer, Verifier]) -> None:
    signer, verifier = keys
    with pytest.raises(BadRelease, match="another organization"):
        verifier.verify(to_text(signer.sign(ORG, 3, SNAPSHOT)), OTHER)


def test_a_version_signed_with_an_unknown_key_is_refused(keys: tuple[Signer, Verifier]) -> None:
    _, verifier = keys
    stranger = Signer(new_key_pair()[0])
    with pytest.raises(BadRelease, match="key"):
        verifier.verify(to_text(stranger.sign(ORG, 3, SNAPSHOT)), ORG)


def test_a_stranger_cannot_sign_in_the_name_of_a_known_key(keys: tuple[Signer, Verifier]) -> None:
    signer, verifier = keys
    forged = json.loads(to_text(Signer(new_key_pair()[0]).sign(ORG, 3, SNAPSHOT)))
    forged["key_name"] = signer.key_name
    with pytest.raises(BadRelease):
        verifier.verify(json.dumps(forged), ORG)


@pytest.mark.parametrize("text", ["", "not json", "[]", '{"version": 1}', "\x00"])
def test_a_broken_version_is_refused_with_a_plain_reason(keys: tuple[Signer, Verifier], text: str) -> None:
    _, verifier = keys
    with pytest.raises(BadRelease):
        verifier.verify(text, ORG)


def test_a_key_can_be_changed_while_the_gateway_still_accepts_the_old_one() -> None:
    old_private, old_public = new_key_pair()
    new_private, new_public = new_key_pair()
    verifier = Verifier([new_public, old_public])
    for private in (old_private, new_private):
        assert verifier.verify(to_text(Signer(private).sign(ORG, 1, SNAPSHOT)), ORG).version == 1


def test_the_signed_text_is_the_same_whatever_the_order_of_the_settings() -> None:
    assert canonical(ORG, 1, {"a": 1, "b": [1, 2]}) == canonical(ORG, 1, {"b": [1, 2], "a": 1})


def test_money_is_never_signed_as_a_floating_point_number(keys: tuple[Signer, Verifier]) -> None:
    signer, _ = keys
    with pytest.raises(TypeError):
        signer.sign(ORG, 1, {"usd_per_million": 2.5})
    with pytest.raises(TypeError):
        signer.sign(ORG, 1, {"usd_per_million": Decimal("2.5")})  # amounts travel as text


@pytest.mark.parametrize("version", [0, -1])
def test_a_version_number_starts_at_one(keys: tuple[Signer, Verifier], version: int) -> None:
    signer, _ = keys
    with pytest.raises(ValueError):
        signer.sign(ORG, version, SNAPSHOT)


def test_a_version_sent_and_read_back_is_the_same(keys: tuple[Signer, Verifier]) -> None:
    signer, _ = keys
    release = signer.sign(ORG, 7, SNAPSHOT)
    assert from_text(to_text(release)) == release


def test_the_private_key_never_shows_in_a_printed_signer(keys: tuple[Signer, Verifier]) -> None:
    private, _ = new_key_pair()
    assert private.get_secret_value() not in repr(Signer(private))
    assert private.get_secret_value() not in str(Signer(private))
