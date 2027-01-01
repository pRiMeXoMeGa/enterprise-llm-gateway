"""Step 1.17: the Gateway has no database login. The build stops if its code imports a database library."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
# Database libraries for Python, by the name they are imported with.
DATABASE_LIBRARIES = {
    "psycopg",
    "psycopg2",
    "psycopg_pool",
    "asyncpg",
    "pg8000",
    "sqlalchemy",
    "sqlmodel",
    "databases",
    "aiopg",
    "peewee",
    "pony",
    "tortoise",
    "sqlite3",
    "aiosqlite",
    "pymysql",
    "mysql",
    "aiomysql",
    "pymongo",
    "motor",
    "pyodbc",
    "oracledb",
    "cx_Oracle",
    "duckdb",
    "llm_control",  # Control holds the database code
}
# The Gateway's own code, and the shared code it uses.
CODE = [ROOT / "services" / "gateway" / "src", ROOT / "packages" / "shared" / "src"]


def imported(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in {
            "import_module",
            "__import__",
        }:
            found |= {
                a.value.split(".")[0] for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)
            }
    return found


def test_the_check_finds_every_way_of_importing() -> None:
    assert imported("import psycopg") == {"psycopg"}
    assert imported("from sqlalchemy.orm import Session") == {"sqlalchemy"}
    assert imported("import importlib\nimportlib.import_module('asyncpg.pool')") == {"importlib", "asyncpg"}
    assert imported("__import__('llm_control.database')") == {"llm_control"}


@pytest.mark.parametrize("folder", CODE, ids=lambda f: f.parent.name)
def test_no_gateway_code_imports_a_database_library(folder: Path) -> None:
    found = {
        str(path.relative_to(ROOT)): sorted(libraries)
        for path in sorted(folder.rglob("*.py"))
        if (libraries := imported(path.read_text(encoding="utf-8")) & DATABASE_LIBRARIES)
    }
    assert found == {}


def test_a_started_gateway_has_loaded_no_database_library() -> None:
    """Every module of the Gateway, and what other libraries bring in. Run apart, so the tests' own imports do
    not count. The start module is left out, as importing it starts the Gateway; it only adds what is loaded here."""
    loaded = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, importlib, pkgutil, uvicorn, llm_gateway, llm_shared.serve\n"
            "for m in pkgutil.walk_packages(llm_gateway.__path__, 'llm_gateway.'):\n"
            "    if m.name != 'llm_gateway.__main__': importlib.import_module(m.name)\n"
            "print('\\n'.join(sys.modules))",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout.split()
    assert sorted({m.split(".")[0] for m in loaded} & DATABASE_LIBRARIES) == []
