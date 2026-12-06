import os
import sys
import tempfile

# Settings must be in place before the app is imported.
_DB = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_DB}"
os.environ["EVERA_NOW"] = "2026-12-06T10:30:00"
os.environ["EVERA_LOG_FILE"] = os.path.join(tempfile.mkdtemp(), "evera.log")
os.environ["GROQ_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from evera.app import app  # noqa: E402


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture()
def user(client):
    """A fresh guest user + helper to chat."""
    token = client.post("/api/auth/guest").json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    class U:
        h = headers
        sid = None

        def say(self, message="", **kw):
            r = client.post("/api/chat", json={"message": message, "session_id": self.sid, **kw},
                            headers=headers)
            assert r.status_code == 200, r.text
            data = r.json()
            self.sid = data["session_id"]
            return data

        def card(self, data, kind):
            return next((c for c in data["cards"] if c["type"] == kind), None)

    return U()


@pytest.fixture(autouse=True)
def clean_db():
    """Every test starts with empty tables."""
    from evera.core import db
    engine = db.get_engine()
    with engine.begin() as conn:
        for table in reversed(db.metadata.sorted_tables):
            conn.execute(table.delete())
    yield
