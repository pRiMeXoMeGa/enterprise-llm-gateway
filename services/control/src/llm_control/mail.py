"""All mail goes through this one interface, over SMTP, so any mail service can replace the local mailbox.

MAIL_SERVICE=local sends to the built-in mailbox, which keeps every message for reading at
http://localhost:8025 and sends nothing out. MAIL_SERVICE=smtp sends through a real mail service.
"""

import asyncio
import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Literal

from pydantic import BaseModel

from llm_shared.settings import OptionalSecretFile, Port

_ADDRESS = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$|^[^@\s<>]+@localhost$")


class MailSettings(BaseModel, frozen=True):
    mail_service: Literal["local", "smtp"] = "local"
    mail_from_name: str = "LLM Gateway"
    mail_from_address: str = "no-reply@localhost"
    local_mailbox_host: str = "mailbox"
    local_mailbox_port: Port = 1025
    smtp_host: str = ""
    smtp_port: Port = 587
    # starttls: encrypt after connecting (port 587). tls: encrypted from the start (port 465).
    smtp_security: Literal["starttls", "tls"] = "starttls"
    smtp_user: str = ""
    smtp_password: OptionalSecretFile = None

    def mail_problems(self) -> list[str]:
        if self.mail_service == "smtp" and not self.smtp_host:
            return ["SMTP_HOST is not set. With MAIL_SERVICE=smtp it must name the mail server."]
        return []


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    text: str

    def __post_init__(self) -> None:
        if not _ADDRESS.match(self.to):
            raise ValueError("The mail address is not valid.")
        if "\n" in self.subject or "\r" in self.subject:
            raise ValueError("A subject is one line.")


class Mailer:
    def __init__(self, settings: MailSettings) -> None:
        self._s = settings

    def _message(self, mail: Mail) -> EmailMessage:
        m = EmailMessage()
        m["From"] = f"{self._s.mail_from_name} <{self._s.mail_from_address}>"
        m["To"] = mail.to
        m["Subject"] = mail.subject
        m["Date"] = formatdate(usegmt=True)
        m["Message-ID"] = make_msgid(domain=self._s.mail_from_address.rpartition("@")[2])
        m.set_content(mail.text)
        return m

    def _send(self, mail: Mail) -> None:
        s, message = self._s, self._message(mail)
        if s.mail_service == "local":
            with smtplib.SMTP(s.local_mailbox_host, s.local_mailbox_port, timeout=10) as smtp:
                smtp.send_message(message)
            return
        context = ssl.create_default_context()
        connection = (
            smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=10, context=context)
            if s.smtp_security == "tls"
            else smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10)
        )
        with connection as smtp:
            if s.smtp_security == "starttls":
                smtp.starttls(context=context)
            if s.smtp_user and s.smtp_password:
                smtp.login(s.smtp_user, s.smtp_password.get_secret_value())
            smtp.send_message(message)

    async def send(self, mail: Mail) -> None:
        await asyncio.to_thread(self._send, mail)
