"""A missing or wrong setting stops the start with a plain message that names it."""

from pathlib import Path
from typing import Annotated

import pytest
from pydantic import BaseModel, Field

from llm_shared.settings import Environment, Port, SecretFile, SettingsError, load


class Example(BaseModel, frozen=True):
    environment: Environment = Environment.DEVELOPMENT
    port: Port = 8000
    database_password: SecretFile


def secret(tmp_path: Path, value: str = "made-up-password") -> str:
    path = tmp_path / "password"
    path.write_text(value + "\n", encoding="utf-8")
    return str(path)


def problems(env: dict[str, str]) -> list[str]:
    with pytest.raises(SettingsError) as caught:
        load(Example, env)
    return caught.value.problems


def test_start_values_work_and_a_secret_comes_from_its_file(tmp_path: Path) -> None:
    settings = load(Example, {"DATABASE_PASSWORD_FILE": secret(tmp_path)})
    assert settings.environment is Environment.DEVELOPMENT
    assert settings.port == 8000
    assert settings.database_password.get_secret_value() == "made-up-password"


def test_a_secret_never_shows_in_text(tmp_path: Path) -> None:
    settings = load(Example, {"DATABASE_PASSWORD_FILE": secret(tmp_path)})
    assert "made-up-password" not in repr(settings)
    assert "made-up-password" not in str(settings)


def test_a_missing_secret_names_its_setting() -> None:
    assert problems({}) == ["DATABASE_PASSWORD_FILE is not set. It must name a file that holds the secret."]


def test_a_secret_file_that_does_not_exist_is_named(tmp_path: Path) -> None:
    missing = str(tmp_path / "nothing-here")
    assert problems({"DATABASE_PASSWORD_FILE": missing}) == [
        f"DATABASE_PASSWORD_FILE names a file that does not exist: {missing}"
    ]


def test_an_empty_secret_file_is_refused(tmp_path: Path) -> None:
    assert problems({"DATABASE_PASSWORD_FILE": secret(tmp_path, "")}) == ["DATABASE_PASSWORD_FILE names an empty file."]


def test_a_wrong_number_is_named_with_what_was_given(tmp_path: Path) -> None:
    found = problems({"DATABASE_PASSWORD_FILE": secret(tmp_path), "PORT": "abc"})
    assert found == ["PORT must be a whole number (got 'abc')."]


def test_a_number_out_of_range_is_named(tmp_path: Path) -> None:
    found = problems({"DATABASE_PASSWORD_FILE": secret(tmp_path), "PORT": "70000"})
    assert found == ["PORT must be at most 65535 (got '70000')."]


def test_a_wrong_choice_lists_the_allowed_ones(tmp_path: Path) -> None:
    found = problems({"DATABASE_PASSWORD_FILE": secret(tmp_path), "ENVIRONMENT": "prod"})
    assert found == ["ENVIRONMENT must be one of: development, test, production (got 'prod')."]


def test_every_problem_is_reported_at_once() -> None:
    found = problems({"PORT": "abc", "ENVIRONMENT": "prod"})
    assert [p.split(" ")[0] for p in found] == ["ENVIRONMENT", "PORT", "DATABASE_PASSWORD_FILE"]


def test_the_message_lists_each_problem_on_its_own_line() -> None:
    with pytest.raises(SettingsError) as caught:
        load(Example, {"PORT": "abc"})
    assert str(caught.value).splitlines() == [
        "The service cannot start, because 2 settings need fixing:",
        "- PORT must be a whole number (got 'abc').",
        "- DATABASE_PASSWORD_FILE is not set. It must name a file that holds the secret.",
    ]


def test_a_wrong_secret_value_is_never_repeated_in_the_message(tmp_path: Path) -> None:
    class Strict(BaseModel, frozen=True):
        token: Annotated[SecretFile, Field(max_length=10)]

    with pytest.raises(SettingsError) as caught:
        load(Strict, {"TOKEN_FILE": secret(tmp_path, "x" * 5000)})
    assert caught.value.problems[0].startswith("TOKEN_FILE ")
    assert "xxxx" not in str(caught.value)
