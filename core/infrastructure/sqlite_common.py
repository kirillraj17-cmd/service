from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any


def project_root() -> Path:
    """
    Корень проекта.

    Файл лежит здесь:
    core/infrastructure/sqlite_common.py

    parents:
    [0] = core/infrastructure
    [1] = core
    [2] = project root
    """
    return Path(__file__).resolve().parents[2]


def resolve_db_path(cli_db: str | None = None) -> str:
    """
    Определяет путь к SQLite-базе.

    Приоритет:
    1. Явный параметр cli_db.
    2. Переменная окружения CORE_DB_PATH — используется в тестах ядра.
    3. config.DB_PATH.
    4. Переменная окружения DB_PATH.
    5. servicebot.sqlite3 в корне проекта.
    """
    if cli_db:
        p = Path(cli_db)
    else:
        env = os.getenv("CORE_DB_PATH")
        if env:
            p = Path(env)
        else:
            cfg_db = None
            try:
                import config  # type: ignore
                cfg_db = getattr(config, "DB_PATH", None)
            except Exception:
                cfg_db = None

            if cfg_db:
                p = Path(str(cfg_db))
            else:
                p = Path(os.getenv("DB_PATH", str(project_root() / "servicebot.sqlite3")))

    if not p.is_absolute():
        p = project_root() / p

    return str(p)


def connect_readonly(db_path: str) -> sqlite3.Connection:
    """
    Создаёт подключение к SQLite для чтения.

    Используется read-only Repositories / Queries.
    """
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")

    try:
        conn.execute("PRAGMA query_only=ON")
    except Exception:
        pass

    return conn