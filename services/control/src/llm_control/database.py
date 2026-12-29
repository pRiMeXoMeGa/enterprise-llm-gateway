"""Readiness of a part of Control: its own database login and Valkey both answer."""

import asyncio

import psycopg
from redis.asyncio import Redis

from llm_control.settings import LoginSettings
from llm_shared import valkey
from llm_shared.health import Check


def login_check(s: LoginSettings) -> Check:
    def connect() -> None:
        with psycopg.connect(
            host=s.database_host,
            port=s.database_port,
            dbname=s.database_name,
            user=s.database_user,
            password=s.database_password.get_secret_value(),
            connect_timeout=2,
        ) as connection:
            connection.execute("select 1")

    async def run() -> None:
        # In a thread, because psycopg's async mode does not work with the Windows event loop.
        await asyncio.to_thread(connect)

    return run


def readiness(settings: LoginSettings, store: Redis) -> dict[str, Check]:
    return {"database": login_check(settings), "valkey": valkey.ping_check(store)}
