"""Password rules and storage, following NIST SP 800-63B-4 and OWASP.

- At least 15 characters when the password is the only step, or 8 with a second step. At most 256.
- No forced symbols and no expiry. Refused: leaked passwords, passwords made of the person's own email or name,
  and passwords with almost no variety, such as "aaaaaaaaaaaaaaaa".
- Stored with Argon2id. A fingerprint made with older settings is made again at the next sign-in.
"""

import gzip
import os
import unicodedata
from functools import cache
from pathlib import Path

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

MIN_LENGTH = 15
MIN_LENGTH_WITH_SECOND_STEP = 8
MAX_LENGTH = 256
# OWASP's first choice: 46 MiB of memory, one pass, one thread.
MEMORY_KIB, PASSES, THREADS = 47104, 1, 1
SETTINGS = f"$argon2id$v=19$m={MEMORY_KIB},t={PASSES},p={THREADS}$"
LEAKED_FILE = Path(__file__).parent / "data" / "leaked_passwords.txt.gz"
PRODUCT_WORDS = ("llm gateway", "llmgateway", "llm-gateway", "gateway")


def normalized(password: str) -> str:
    """The same password typed on another keyboard or system gives the same text."""
    return unicodedata.normalize("NFKC", password)


@cache
def leaked(extra: Path | None = None) -> frozenset[str]:
    """The leaked passwords kept inside the product, in lower case, plus an optional bigger file of one's own."""
    words = gzip.decompress(LEAKED_FILE.read_bytes()).decode().split("\n")
    if extra is not None:
        words += extra.read_text(encoding="utf-8", errors="replace").split("\n")
    return frozenset(w.strip().lower() for w in words if w.strip())


def password_problem(
    password: str, *, has_second_step: bool, personal: tuple[str, ...] = (), extra_list: Path | None = None
) -> str | None:
    """Returns why the password is refused, in plain words, or None when it is good."""
    text = normalized(password)
    shortest = MIN_LENGTH_WITH_SECOND_STEP if has_second_step else MIN_LENGTH
    if len(text) < shortest:
        return f"Use at least {shortest} characters. A few unusual words in a row are easy to remember."
    if len(text) > MAX_LENGTH:
        return f"Use at most {MAX_LENGTH} characters."
    lower = text.lower()
    if lower in leaked(extra_list):
        return "This password has appeared in a data leak. Choose another one."
    if len(set(lower)) < 5:
        return "This password repeats too few characters. Choose another one."
    rest = lower
    for word in sorted({*PRODUCT_WORDS, *(p.lower() for p in personal if len(p) >= 4)}, key=len, reverse=True):
        rest = rest.replace(word, "")
    if len(rest) < MIN_LENGTH_WITH_SECOND_STEP:
        return "This password is too close to your email, your name or the product's name. Choose another one."
    return None


def personal_words(email: str, display_name: str) -> tuple[str, ...]:
    local = email.partition("@")[0]
    return (email, local, display_name, *display_name.split())


def hash_password(password: str) -> str:
    kdf = Argon2id(salt=os.urandom(16), length=32, iterations=PASSES, lanes=THREADS, memory_cost=MEMORY_KIB)
    return kdf.derive_phc_encoded(normalized(password).encode())


def verify_password(password: str, stored: str) -> bool:
    try:
        Argon2id.verify_phc_encoded(normalized(password).encode(), stored)
    except InvalidKey:
        return False
    return True


def needs_new_hash(stored: str) -> bool:
    return not stored.startswith(SETTINGS)


@cache
def stand_in_hash() -> str:
    """Checked against when an address has no account, so both take the same time."""
    return hash_password(os.urandom(24).hex())
