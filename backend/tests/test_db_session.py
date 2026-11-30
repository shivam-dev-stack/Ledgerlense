import pytest

from app.db import session as database_session


def test_get_db_closes_session_when_dependency_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class TrackingSession:
        closed = False

        def close(self) -> None:
            self.closed = True

    db = TrackingSession()
    monkeypatch.setattr(database_session, "SessionLocal", lambda: db)

    dependency = database_session.get_db()
    assert next(dependency) is db

    dependency.close()

    assert db.closed is True
