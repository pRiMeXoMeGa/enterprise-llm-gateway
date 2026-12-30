"""The words of every mail, one file per language. A missing language falls back to English."""

import tomllib
from functools import cache
from pathlib import Path

from llm_control.mail import Mail

HERE = Path(__file__).parent
KINDS = ("verify_email", "already_registered", "reset_password", "choose_password", "emergency_sign_in")


@cache
def texts(language: str) -> dict[str, dict[str, str]]:
    file = HERE / f"{language.split('-')[0]}.toml"
    return tomllib.loads((file if file.is_file() else HERE / "en.toml").read_text(encoding="utf-8"))


def mail(kind: str, language: str, to: str, **values: str) -> Mail:
    words = texts(language)[kind]
    return Mail(to=to, subject=words["subject"].format(**values), text=words["text"].strip().format(**values) + "\n")


def languages() -> frozenset[str]:
    """The languages Control has words for, such as en. A person may choose one of them, or a regional form: en-GB."""
    return frozenset(f.stem for f in HERE.glob("*.toml"))
