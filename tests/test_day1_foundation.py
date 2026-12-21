from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.db import init_db
from backend.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "test_twiggy.db"
    monkeypatch.setattr(config, "DB_PATH", test_db)
    init_db(test_db)
    with TestClient(app) as c:
        yield c


def test_health_and_idempotent_seed(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["restaurants"] == 120
    assert body["dishes"] == 3000

    # Re-running init_db must not duplicate records
    counts = init_db(config.DB_PATH)
    assert counts["restaurants"] == 120
    assert counts["dishes"] == 3000


def test_eval_token_creates_fresh_isolated_users(client):
    r1 = client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": ["Peanut", "dairy"], "city": "Mumbai", "budget": 450},
    )
    assert r1.status_code == 200
    tok1 = r1.json()["token"]
    assert tok1.startswith("tg_")

    r2 = client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": ["shellfish"], "city": "Chennai", "budget": 900},
    )
    assert r2.status_code == 200
    tok2 = r2.json()["token"]
    assert tok1 != tok2

    me1 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"})
    me2 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok2}"})
    assert me1.status_code == 200
    assert me2.status_code == 200

    p1, p2 = me1.json(), me2.json()
    assert p1["id"] != p2["id"]
    assert p1["diet"] == "jain"
    assert p1["allergens"] == ["peanut", "dairy"]
    assert p1["city"] == "Mumbai"
    assert p1["budget"] == 450
    assert p2["diet"] == "nonveg"
    assert p2["allergens"] == ["shellfish"]
    assert p2["city"] == "Chennai"


def test_auth_requires_valid_bearer_token(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer invalid"}).status_code == 401


def test_signup_login_and_profile_update(client):
    s = client.post(
        "/api/auth/signup",
        json={
            "email": "Test@Example.com",
            "password": "StrongPassword99!",
            "name": "Test User",
            "city": "Pune",
            "diet": "eggetarian",
            "allergens": ["soy"],
            "budget": 700,
        },
    )
    assert s.status_code == 201
    assert s.json()["user"]["email"] == "test@example.com"

    # Duplicate signup rejected
    dup = client.post(
        "/api/auth/signup",
        json={
            "email": "test@example.com",
            "password": "StrongPassword99!",
            "name": "Dup User",
        },
    )
    assert dup.status_code == 409

    # Login with wrong password rejected
    bad = client.post("/api/auth/login", json={"email": "test@example.com", "password": "wrong"})
    assert bad.status_code == 401

    # Login succeeds
    ok = client.post("/api/auth/login", json={"email": "test@example.com", "password": "StrongPassword99!"})
    assert ok.status_code == 200
    tok = ok.json()["token"]

    # Profile update persists
    upd = client.patch(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {tok}"},
        json={"budget": 850, "allergens": ["soy", "gluten"]},
    )
    assert upd.status_code == 200
    assert upd.json()["budget"] == 850
    assert upd.json()["allergens"] == ["soy", "gluten"]


def test_demo_users_seeded_and_can_login(client):
    res = client.post(
        "/api/auth/login",
        json={"email": "demo.veg@twiggy.local", "password": "DemoPassword123!"},
    )
    assert res.status_code == 200
    assert res.json()["user"]["diet"] == "veg"
    assert res.json()["user"]["allergens"] == ["peanut"]
