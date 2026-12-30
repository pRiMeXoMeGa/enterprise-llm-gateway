"""The session cookie is signed, names its session and runs out after 10 minutes."""

import uuid

from pydantic import SecretStr

from llm_control.session_cookie import ACCESS_SECONDS, issue, read

KEY = SecretStr("made-up-session-key-" + "0123456789abcdef")
SESSION, USER = uuid.uuid7(), uuid.uuid7()


def test_a_token_names_its_session_and_person() -> None:
    found = read(KEY, issue(KEY, SESSION, USER, now=1000.0), now=1001.0)
    assert found is not None and (found.session_id, found.user_id) == (SESSION, USER)


def test_a_token_runs_out_after_ten_minutes() -> None:
    token = issue(KEY, SESSION, USER, now=1000.0)
    assert ACCESS_SECONDS == 600
    assert read(KEY, token, now=1000.0 + 599) is not None
    assert read(KEY, token, now=1000.0 + 600) is None


def test_a_changed_or_foreign_token_is_refused() -> None:
    token = issue(KEY, SESSION, USER)
    version, payload, mac = token.split(".")
    other = issue(KEY, uuid.uuid7(), USER).split(".")[1]
    for wrong in (
        f"{version}.{other}.{mac}",
        f"{version}.{payload}.{mac[:-2]}xx",
        "v2." + payload + "." + mac,
        "",
        "x",
    ):
        assert read(KEY, wrong) is None
    assert read(SecretStr("another-made-up-key-" + "fedcba9876543210"), token) is None
