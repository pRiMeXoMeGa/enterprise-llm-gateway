"""Codes from an authenticator app, checked against the examples published with the standard (RFC 6238)."""

import base64
import urllib.parse

import pytest

from llm_control.app_codes import code, matching_step, new_recovery_codes, normal_recovery_code, setup_address, step_at

RFC_SECRET = b"12345678901234567890"  # the standard's own example secret for SHA-1


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
        (20000000000, "65353130"),
    ],
)
def test_codes_match_the_examples_of_the_standard(seconds: int, expected: str) -> None:
    assert code(RFC_SECRET, step_at(seconds), digits=8) == expected


def test_apps_show_six_digits() -> None:
    assert code(RFC_SECRET, step_at(59)) == "287082"


def test_a_code_works_for_its_own_step_and_one_step_either_side() -> None:
    now = 1_700_000_000.0
    step = step_at(now)
    for off in (-1, 0, 1):
        assert matching_step(RFC_SECRET, code(RFC_SECRET, step + off), None, now) == step + off
    assert matching_step(RFC_SECRET, code(RFC_SECRET, step + 2), None, now) is None
    assert matching_step(RFC_SECRET, code(RFC_SECRET, step - 2), None, now) is None


def test_a_code_never_works_for_a_step_already_used() -> None:
    now = 1_700_000_000.0
    step = step_at(now)
    given = code(RFC_SECRET, step)
    assert matching_step(RFC_SECRET, given, step, now) is None
    assert matching_step(RFC_SECRET, given, step - 1, now) == step
    assert matching_step(RFC_SECRET, code(RFC_SECRET, step - 1), step - 1, now) is None


FULL_WIDTH = "\uff11\uff12\uff13\uff14\uff15\uff16"  # six digits from another script


@pytest.mark.parametrize("given", ["", "12345", "1234567", "12a456", FULL_WIDTH, "123 456 7"])
def test_anything_but_six_plain_digits_is_refused(given: str) -> None:
    now = 1_700_000_000.0
    real = code(RFC_SECRET, step_at(now))
    if given.replace(" ", "") == real:  # pragma: no cover  (one chance in a million)
        return
    assert matching_step(RFC_SECRET, given, None, now) is None


def test_spaces_inside_a_code_are_allowed() -> None:
    now = 1_700_000_000.0
    real = code(RFC_SECRET, step_at(now))
    assert matching_step(RFC_SECRET, f"{real[:3]} {real[3:]}", None, now) == step_at(now)


def test_the_setup_address_names_the_product_and_the_person() -> None:
    address = setup_address(RFC_SECRET, "sara@northwind.example", "LLM Gateway (uae)")
    parsed = urllib.parse.urlparse(address)
    assert parsed.scheme == "otpauth" and parsed.netloc == "totp"
    assert urllib.parse.unquote(parsed.path) == "/LLM Gateway (uae):sara@northwind.example"
    query = dict(urllib.parse.parse_qsl(parsed.query))
    assert base64.b32decode(query["secret"] + "=" * (-len(query["secret"]) % 8)) == RFC_SECRET
    assert query == {**query, "issuer": "LLM Gateway (uae)", "algorithm": "SHA1", "digits": "6", "period": "30"}


def test_ten_recovery_codes_that_are_easy_to_type() -> None:
    codes = new_recovery_codes()
    assert len(codes) == len(set(codes)) == 10
    for c in codes:
        assert len(c) == 11 and c[5] == "-"
        assert not set(c) & set("01ilo")  # no characters that look alike
    assert normal_recovery_code(f"  {codes[0].upper().replace('-', ' ')} ") == codes[0].replace("-", "")
