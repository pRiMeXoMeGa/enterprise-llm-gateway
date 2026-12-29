"""Made-up answers, token counts and embeddings. The same input always gives the same output."""

import base64
import hashlib
import math
import re
import struct
from typing import Any

ANSWERS = (
    "This is a made-up answer from the test model. No real model was asked.",
    "Hello! I am the built-in test model. My made-up answers let you try the product without any account.",
    "The test model received your message. This made-up answer shows that the whole path works.",
    "A made-up answer: connect a real provider to get real answers.",
)
_TOKEN = re.compile(r"\w+|[^\w\s]")


def tokens(text: str) -> int:
    """A simple, repeatable count: each word and each sign is one token."""
    return len(_TOKEN.findall(text))


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def answer_for(text: str) -> str:
    return ANSWERS[int(fingerprint(text), 16) % len(ANSWERS)]


def parts(answer: str, limit: int | None) -> tuple[list[str], bool]:
    """The answer in parts of one word each, cut at the token limit. True means the limit cut it."""
    words = re.findall(r"\S+\s*", answer)
    if limit is None:
        return words, False
    kept: list[str] = []
    for word in words:
        if tokens("".join([*kept, word])) > limit:
            return kept, True
        kept.append(word)
    return kept, False


def text_of(content: Any) -> str:
    """The text in a message, whether it is plain text or a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(text_of(p.get("text") or p.get("content") or "") for p in content if isinstance(p, dict))
    return ""


def embedding(text: str, size: int) -> list[float]:
    """A repeatable vector of length 1, made from the text's fingerprint."""
    values: list[float] = []
    counter = 0
    while len(values) < size:
        block = hashlib.sha256(f"{counter}:{text}".encode()).digest()
        values += [b / 127.5 - 1 for b in block]
        counter += 1
    vector = values[:size]
    length = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / length for v in vector]


def as_base64(vector: list[float]) -> str:
    return base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode()
