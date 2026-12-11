import pytest
from fastapi.testclient import TestClient

from raven.api.main import app
from raven.db import get_session

pytestmark = pytest.mark.integration


def test_health_reports_db_reachable(db_session):
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        response = TestClient(app).get("/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["db"] is True
