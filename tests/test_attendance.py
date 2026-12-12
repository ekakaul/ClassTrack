from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.database import Base, get_db
from app.main import API_KEY, app, hash_password

SQLALCHEMY_TEST_URL = "sqlite://"
engine = create_engine(
    SQLALCHEMY_TEST_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def setup_database():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    db.add(
        models.User(
            name="Prof. Sharma",
            email="sharma@uni.edu",
            password_hash=hash_password("teachpass"),
            role="teacher",
        )
    )
    db.commit()
    db.close()
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_teacher_login_and_student_verification(client):
    today_str = datetime.now(timezone.utc).date().isoformat()

    # 1. Verify no public teacher setup endpoint exists
    setup_res = client.post("/teacher/setup", data={"name": "Hacker", "email": "h@uni.edu", "password": "123"})
    assert setup_res.status_code == 404

    # 2. Pre-provisioned teacher signs in
    login_teacher = client.post(
        "/login",
        data={"email": "sharma@uni.edu", "password": "teachpass"},
        follow_redirects=False,
    )
    assert login_teacher.status_code == 303

    # 3. Teacher creates a class and registers a student
    client.post(
        "/web/sessions",
        data={"course_code": "CS101", "title": "Algorithms", "date": today_str, "cutoff_time": "23:59"},
    )
    client.post(
        "/web/users",
        data={"name": "Alice", "email": "alice@uni.edu", "password": "secret"},
    )
    client.get("/logout")

    # 4. Student logs in & marks class attendance
    client.post("/student/login", data={"email": "alice@uni.edu", "password": "secret"})
    mark_res = client.post("/student/mark", data={"session_id": "1"}, follow_redirects=False)
    assert "Pending%20teacher%20review" in mark_res.headers["location"]
    client.get("/logout")

    # 5. Teacher logs back in & verifies attendance
    client.post("/login", data={"email": "sharma@uni.edu", "password": "teachpass"})
    client.post("/web/sessions/1/verify-all", data={"target_date": today_str})
    dash_after = client.get(f"/dashboard?target_date={today_str}&session_id=1")
    assert "Verified" in dash_after.text


def test_api_requires_key(client):
    res = client.get("/users/")
    assert res.status_code == 401
    ok = client.get("/users/", headers={"X-API-Key": API_KEY})
    assert ok.status_code == 200