"""Password rules and storage: NIST SP 800-63B-4 lengths, a leaked list inside the product, and Argon2id."""

from pathlib import Path

import pytest

from llm_control.passwords import (
    hash_password,
    leaked,
    needs_new_hash,
    password_problem,
    personal_words,
    verify_password,
)

GOOD = "correct-horse-battery-staple"  # long and made of words, not in the leaked list


def problem(password: str, second: bool = False, personal: tuple[str, ...] = ()) -> str | None:
    return password_problem(password, has_second_step=second, personal=personal)


def test_a_long_password_of_words_is_accepted() -> None:
    assert problem(GOOD) is None


@pytest.mark.parametrize(
    ("length", "second", "accepted"), [(14, False, False), (15, False, True), (7, True, False), (8, True, True)]
)
def test_the_shortest_length_depends_on_the_second_step(length: int, second: bool, accepted: bool) -> None:
    password = "qwmz-vbnr-tyui-plko"[:length]
    assert (problem(password, second) is None) is accepted


def test_no_symbols_are_forced() -> None:
    assert problem("only lower case words here") is None


def test_a_very_long_password_is_refused_politely() -> None:
    assert "at most 256" in (problem("w" * 100 + GOOD * 10) or "")


def test_the_leaked_list_is_inside_the_product() -> None:
    words = leaked()
    assert len(words) > 40_000
    assert all(len(w) >= 8 for w in list(words)[:1000])
    assert "password" in words and "iloveyou" in words


@pytest.mark.parametrize("password", ["password1234567", "PASSWORD1234567", "1234567890123456"])
def test_a_leaked_password_is_refused_in_any_case(password: str) -> None:
    assert problem(password, second=True) == "This password has appeared in a data leak. Choose another one."


def test_a_bigger_list_of_one_s_own_can_be_added(tmp_path: Path) -> None:
    extra = tmp_path / "more.txt"
    extra.write_text("made-up-leaked-passphrase\n", encoding="utf-8")
    assert password_problem("Made-Up-Leaked-Passphrase", has_second_step=False, extra_list=extra) is not None
    assert password_problem("made-up-leaked-passphrase", has_second_step=False) is None


def test_a_password_made_of_one_s_own_details_is_refused() -> None:
    personal = personal_words("sara.ahmed@northwind.example", "Sara Ahmed")
    assert "too close" in (problem("sara.ahmed@northwind.example", personal=personal) or "")
    assert "too close" in (problem("SaraAhmedSaraAhmed1", personal=personal) or "")
    assert "too close" in (problem("llm gateway 2026!!", personal=personal) or "")
    assert problem("sara-likes-quiet-mountain-lakes", personal=personal) is None


def test_a_password_with_almost_no_variety_is_refused() -> None:
    assert "too few characters" in (problem("abababababababab") or "")


def test_the_same_password_typed_differently_matches() -> None:
    full_width = "".join(chr(ord(c) + 0xFEE0) for c in "correct")  # letters from another keyboard
    stored = hash_password(full_width + "-horse-battery-staple")
    assert verify_password(GOOD, stored)


def test_passwords_are_stored_with_argon2id_and_a_salt() -> None:
    first, second = hash_password(GOOD), hash_password(GOOD)
    assert first.startswith("$argon2id$v=19$m=47104,t=1,p=1$")
    assert first != second, "each one has its own salt"
    assert GOOD not in first
    assert verify_password(GOOD, first) and not verify_password(GOOD + "x", first)
    assert not needs_new_hash(first)
    assert needs_new_hash("$argon2id$v=19$m=19456,t=2,p=1$c2FsdHNhbHQ$aGFzaA")
