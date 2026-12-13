import os
import re
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
import pytest
from app.main import app

API_KEY = os.getenv("API_KEY", "dev-api-key-12345")


@pytest.fixture(scope="module", autouse=True)
def reseed_before_and_after():
    app.dependency_overrides.clear()
    from seed_demo import reset_and_seed
    reset_and_seed()
    yield
    app.dependency_overrides.clear()
    reset_and_seed()


def get_student_client():
    c = TestClient(app)
    r = c.post(
        "/student/login",
        data={"email": "student@university.edu", "password": "student123"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    return c


def get_teacher_client():
    c = TestClient(app)
    r = c.post(
        "/login",
        data={"email": "teacher@university.edu", "password": "teacher123"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    return c


# ==========================================
# 1. AUTHENTICATION, ROLE ISOLATION & API KEYS
# ==========================================
def test_unauthenticated_and_cross_role_access():
    anon = TestClient(app)
    for path in ["/dashboard", "/reports", "/reports/export.csv"]:
        r = anon.get(path, follow_redirects=False)
        assert r.status_code == 303 and "/login" in r.headers.get("location", "")
    assert anon.get("/student", follow_redirects=False).status_code == 303

    student = get_student_client()
    for path in ["/dashboard", "/reports", "/reports/export.csv"]:
        r = student.get(path, follow_redirects=False)
        assert r.status_code == 303 and "/login" in r.headers.get("location", "")

    protected_posts = [
        ("/web/sessions", {"course_code": "HACK1", "title": "Hack", "date": "2026-12-13", "cutoff_time": "10:00"}),
        ("/web/users", {"name": "Rogue", "email": "rogue@university.edu", "password": "123"}),
        ("/web/override", {"user_id": 1, "session_id": 1, "target_date": "2026-12-13", "status": "present"}),
        ("/web/sessions/1/verify-all", {"target_date": "2026-12-13"}),
    ]
    for path, payload in protected_posts:
        r = student.post(path, data=payload, follow_redirects=False)
        assert r.status_code == 303


def test_api_key_enforcement_all_endpoints():
    c = TestClient(app)
    assert c.get("/users/").status_code == 401
    assert c.get("/users/", headers={"X-API-Key": ""}).status_code == 401
    assert c.get("/users/", headers={"X-API-Key": "wrong-key"}).status_code == 401
    assert c.get("/users/", headers={"X-API-Key": API_KEY}).status_code == 200
    assert c.post("/sessions/", json={}).status_code == 401
    assert c.post("/sessions/", json={}, headers={"X-API-Key": API_KEY}).status_code == 422


def test_session_rotation_and_logout_invalidation():
    c = TestClient(app)
    c.get("/login")
    old_cookie = c.cookies.get("session")
    c.post("/login", data={"email": "teacher@university.edu", "password": "teacher123"}, follow_redirects=False)
    new_cookie = c.cookies.get("session")
    assert new_cookie and new_cookie != old_cookie

    c.get("/logout", follow_redirects=False)
    assert c.get("/dashboard", follow_redirects=False).status_code == 303


# ==========================================
# 2. CONCURRENCY, CLOSED SESSIONS & INPUT BOUNDARIES
# ==========================================
def test_concurrent_duplicate_checkin():
    student = get_student_client()
    portal = student.get("/student").text
    match = re.search(r'name="session_id" value="(\d+)"', portal)
    assert match, "No open session found for today"
    sid = match.group(1)

    def submit_mark():
        return student.post("/student/mark", data={"session_id": sid}, follow_redirects=False)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: submit_mark(), range(2)))

    statuses = [r.status_code for r in results]
    assert 500 not in statuses
    assert all(s == 303 for s in statuses)


def test_closed_session_and_invalid_ids():
    teacher = get_teacher_client()
    student = get_student_client()

    r = teacher.post(
        "/web/sessions",
        data={"course_code": "CLS99", "title": "Closed Class", "date": "2026-12-13", "cutoff_time": "23:59"},
        follow_redirects=False,
    )
    sid = re.search(r"session_id=(\d+)", r.headers["location"]).group(1)
    teacher.post(f"/web/sessions/{sid}/toggle", data={"target_date": "2026-12-13"}, follow_redirects=False)

    mark = student.post("/student/mark", data={"session_id": sid}, follow_redirects=False)
    assert "closed" in mark.headers.get("location", "").lower()

    assert student.post("/student/mark", data={"session_id": -999}, follow_redirects=False).status_code == 303
    assert teacher.get("/dashboard?session_id=999999").status_code == 200


def test_override_status_allowlist_and_duplicate_email():
    teacher = get_teacher_client()

    r = teacher.post(
        "/web/override",
        data={"user_id": 2, "session_id": 1, "target_date": "2026-12-13", "status": "hacked_status"},
        follow_redirects=False,
    )
    assert "invalid" in r.headers.get("location", "").lower()

    dup = teacher.post(
        "/web/users",
        data={"name": "Duplicate Alice", "email": "student@university.edu", "password": "password123"},
        follow_redirects=False,
    )
    assert dup.status_code == 303
    assert "exists" in dup.headers.get("location", "").lower() or "error" in dup.headers.get("location", "").lower()


def test_malformed_cutoff_and_date_ranges():
    teacher = get_teacher_client()

    bad_time = teacher.post(
        "/web/sessions",
        data={"course_code": "BAD101", "title": "Bad Time", "date": "2026-12-13", "cutoff_time": "not-a-time"},
        follow_redirects=False,
    )
    assert bad_time.status_code != 500

    for query in ["start_date=2099-01-01&end_date=2099-01-02", "start_date=2026-12-31&end_date=2026-01-01"]:
        assert teacher.get(f"/reports?{query}").status_code == 200
        assert teacher.get(f"/reports/export.csv?{query}").status_code == 200


# ==========================================
# 3. XSS, CSV SANITIZATION, ANALYTICS & RESPONSIVE MARKUP
# ==========================================
def test_xss_csv_sanitization_and_defaulter_filtering():
    teacher = get_teacher_client()
    xss_payload = "</script><script>window.__xss=1</script>"
    formula_payload = "=1+1"

    teacher.post(
        "/web/users",
        data={"name": formula_payload, "email": "csvinj@university.edu", "password": "123"},
        follow_redirects=False,
    )
    teacher.post(
        "/web/sessions",
        data={"course_code": xss_payload, "title": xss_payload, "date": "2026-12-13", "cutoff_time": "23:59"},
        follow_redirects=False,
    )

    reports_html = teacher.get("/reports").text
    assert "<script>window.__xss=1</script>" not in reports_html
    assert "overflow-x-auto" in reports_html and "min-w-[640px]" in reports_html

    csv_all = teacher.get("/reports/export.csv").text
    assert "\n'=1+1," in csv_all

    csv_defaulters = teacher.get("/reports/export.csv?defaulters_only=true").text
    assert "Priya Sen" in csv_defaulters
    assert "Alice Student" not in csv_defaulters
