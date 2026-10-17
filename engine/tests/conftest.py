from __future__ import annotations

import pytest

from engine import db


@pytest.fixture
def con(tmp_path):
    connection = db.connect(tmp_path / "test.duckdb", read_only=False)
    yield connection
    connection.close()
