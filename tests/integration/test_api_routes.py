from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app.main import app
from app.models.user import User
from app.models.calculation import Calculation

client = TestClient(app)

PASSWORD = "SecurePass123!"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_user_payload(**overrides):
    suffix = uuid4().hex[:8]
    payload = {
        "first_name": "Test",
        "last_name": "User",
        "email": f"user_{suffix}@example.com",
        "username": f"user_{suffix}",
        "password": PASSWORD,
        "confirm_password": PASSWORD,
    }
    payload.update(overrides)
    return payload


def register_and_login():
    payload = make_user_payload()
    r = client.post("/users/register", json=payload)
    assert r.status_code == 201, r.text
    r = client.post("/users/login", json={"username": payload["username"], "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def auth_headers():
    return register_and_login()


# ---------------------------------------------------------------------------
# User routes
# ---------------------------------------------------------------------------

def test_register_creates_user_with_hashed_password(db_session):
    payload = make_user_payload()
    r = client.post("/users/register", json=payload)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["username"] == payload["username"]
    assert "password" not in body  # the response schema must never leak it

    # Verify in the database (what you would check in pgAdmin)
    user = db_session.query(User).filter_by(username=payload["username"]).first()
    assert user is not None
    assert user.password != PASSWORD          # not stored in plain text
    assert user.password.startswith("$2")     # bcrypt hash prefix
    assert user.verify_password(PASSWORD)


def test_register_duplicate_username_returns_400():
    payload = make_user_payload()
    assert client.post("/users/register", json=payload).status_code == 201
    again = make_user_payload(username=payload["username"])
    r = client.post("/users/register", json=again)
    assert r.status_code == 400
    assert "already exists" in r.json()["detail"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"confirm_password": "Different123!"},   # passwords do not match
        {"password": "weak", "confirm_password": "weak"},  # too short
        {"email": "not-an-email"},
        {"username": "ab"},                       # too short
    ],
)
def test_register_invalid_data_returns_422(overrides):
    r = client.post("/users/register", json=make_user_payload(**overrides))
    assert r.status_code == 422, r.text


def test_login_success_returns_token_and_updates_last_login(db_session):
    payload = make_user_payload()
    client.post("/users/register", json=payload)
    r = client.post("/users/login", json={"username": payload["username"], "password": PASSWORD})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]

    user = db_session.query(User).filter_by(username=payload["username"]).first()
    assert user.last_login is not None


def test_login_with_email_works():
    payload = make_user_payload()
    client.post("/users/register", json=payload)
    r = client.post("/users/login", json={"username": payload["email"], "password": PASSWORD})
    assert r.status_code == 200, r.text


def test_login_wrong_password_returns_401():
    payload = make_user_payload()
    client.post("/users/register", json=payload)
    r = client.post("/users/login", json={"username": payload["username"], "password": "WrongPass123!"})
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# Calculation routes (BREAD)
# ---------------------------------------------------------------------------

def test_result_is_not_a_database_column(db_session):
    """Professor's requirement: the result must not be stored."""
    columns = {c["name"] for c in inspect(db_session.bind).get_columns("calculations")}
    assert "result" not in columns
    assert {"type", "inputs"} <= columns


@pytest.mark.parametrize(
    "calc_type, inputs, expected",
    [
        ("addition", [10.5, 3, 2], 15.5),
        ("subtraction", [10, 3, 2], 5),
        ("multiplication", [2, 3, 4], 24),
        ("division", [100, 2, 5], 10),
    ],
)
def test_add_calculation(auth_headers, db_session, calc_type, inputs, expected):
    r = client.post("/calculations", json={"type": calc_type, "inputs": inputs}, headers=auth_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["type"] == calc_type
    assert body["result"] == expected

    row = db_session.execute(
        text("SELECT type, inputs FROM calculations WHERE id = :id"), {"id": body["id"]}
    ).one()
    assert row.type == calc_type
    assert row.inputs == inputs


def test_browse_read_edit_delete_flow(auth_headers, db_session):
    # Add
    r = client.post("/calculations", json={"type": "addition", "inputs": [5, 6]}, headers=auth_headers)
    calc_id = r.json()["id"]

    # Browse
    r = client.get("/calculations", headers=auth_headers)
    assert r.status_code == 200
    assert any(c["id"] == calc_id for c in r.json())

    # Read
    r = client.get(f"/calculations/{calc_id}", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["result"] == 11

    # Edit inputs only
    r = client.put(f"/calculations/{calc_id}", json={"inputs": [7, 8]}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["result"] == 15

    # Delete
    r = client.delete(f"/calculations/{calc_id}", headers=auth_headers)
    assert r.status_code == 204
    assert client.get(f"/calculations/{calc_id}", headers=auth_headers).status_code == 404
    assert db_session.query(Calculation).filter(Calculation.id == calc_id).first() is None


def test_edit_type_changes_type_and_result(auth_headers, db_session):
    """Professor's question: does the type update with the input?"""
    r = client.post("/calculations", json={"type": "addition", "inputs": [5, 6]}, headers=auth_headers)
    calc_id = r.json()["id"]

    r = client.put(
        f"/calculations/{calc_id}",
        json={"type": "multiplication", "inputs": [5, 6]},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["type"] == "multiplication"
    assert r.json()["result"] == 30   # not 11

    # A fresh read (new request, new DB session) agrees
    r = client.get(f"/calculations/{calc_id}", headers=auth_headers)
    assert r.json()["type"] == "multiplication"
    assert r.json()["result"] == 30

    stored_type = db_session.execute(
        text("SELECT type FROM calculations WHERE id = :id"), {"id": calc_id}
    ).scalar()
    assert stored_type == "multiplication"


def test_edit_type_only_to_division_with_zero_returns_400(auth_headers):
    r = client.post("/calculations", json={"type": "addition", "inputs": [5, 0]}, headers=auth_headers)
    calc_id = r.json()["id"]
    r = client.put(f"/calculations/{calc_id}", json={"type": "division"}, headers=auth_headers)
    assert r.status_code == 400
    assert "divide by zero" in r.json()["detail"].lower()
    # unchanged after the failed edit
    assert client.get(f"/calculations/{calc_id}", headers=auth_headers).json()["type"] == "addition"


# ---------------------------------------------------------------------------
# Invalid data -> correct error codes
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "payload",
    [
        {"type": "modulus", "inputs": [1, 2]},      # unknown type
        {"type": "addition", "inputs": [1]},        # too few inputs
        {"type": "addition", "inputs": "1,2"},      # not a list
        {"type": "division", "inputs": [1, 0]},     # divide by zero
        {"inputs": [1, 2]},                         # missing type
    ],
)
def test_add_invalid_calculation_returns_422(auth_headers, payload):
    r = client.post("/calculations", json=payload, headers=auth_headers)
    assert r.status_code == 422, r.text


def test_calculations_require_auth():
    assert client.get("/calculations").status_code == 401
    assert client.post("/calculations", json={"type": "addition", "inputs": [1, 2]}).status_code == 401


def test_invalid_id_format_returns_400(auth_headers):
    assert client.get("/calculations/not-a-uuid", headers=auth_headers).status_code == 400


def test_missing_calculation_returns_404(auth_headers):
    assert client.get(f"/calculations/{uuid4()}", headers=auth_headers).status_code == 404


def test_users_cannot_see_each_others_calculations(auth_headers):
    r = client.post("/calculations", json={"type": "addition", "inputs": [1, 2]}, headers=auth_headers)
    calc_id = r.json()["id"]
    other_user = register_and_login()
    assert client.get(f"/calculations/{calc_id}", headers=other_user).status_code == 404
    assert client.delete(f"/calculations/{calc_id}", headers=other_user).status_code == 404