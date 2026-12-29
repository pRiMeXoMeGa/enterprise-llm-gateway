"""All mail goes through one interface with SMTP settings. The local mailbox catches it during a trial."""

import asyncio
import json
import urllib.request
import uuid
from pathlib import Path

import pytest

from conftest import Services
from llm_control.mail import Mail, Mailer, MailSettings

pytestmark = pytest.mark.services


def inbox(services: Services) -> list[dict[str, object]]:
    url = f"http://{services.mailpit_host}:{services.mailpit_http_port}/api/v1/messages"
    with urllib.request.urlopen(url, timeout=5) as r:
        messages: list[dict[str, object]] = json.load(r)["messages"]
        return messages


def test_a_mail_arrives_in_the_local_mailbox(services: Services, tmp_path: Path) -> None:
    subject = f"Confirm your email address {uuid.uuid4().hex[:8]}"
    settings = MailSettings(
        mail_service="local", local_mailbox_host=services.mailpit_host, local_mailbox_port=services.mailpit_smtp_port
    )
    asyncio.run(Mailer(settings).send(Mail(to="sara@northwind.example", subject=subject, text="Made-up text.")))
    found = [m for m in inbox(services) if m["Subject"] == subject]
    assert len(found) == 1
    assert found[0]["To"] == [{"Name": "", "Address": "sara@northwind.example"}]
    assert found[0]["From"] == {"Name": "LLM Gateway", "Address": "no-reply@localhost"}


def test_an_address_with_a_line_break_is_refused() -> None:
    with pytest.raises(ValueError, match="address"):
        Mail(to="sara@northwind.example\r\nBcc: someone@example.com", subject="Hi", text="Made-up text.")
