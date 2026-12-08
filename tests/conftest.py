"""Общие фикстуры pytest с изолированной временной SQLite БД."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import create_app


@pytest.fixture()
def tmp_db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_app.db"


@pytest.fixture()
def db(tmp_db_path: Path) -> Database:
    database = Database(tmp_db_path)
    database.init_db()
    return database


@pytest.fixture()
def client(tmp_db_path: Path):
    app = create_app(db_path=tmp_db_path, auto_fetch_rss=False)
    with TestClient(app) as test_client:
        yield test_client

