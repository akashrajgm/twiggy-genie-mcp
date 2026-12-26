from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import agent, config
from backend.db import get_connection, init_db
from backend.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "test_day6.db"
    monkeypatch.setattr(config, "DB_PATH", test_db)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(config, "GROQ_API_KEY", "test-groq-key")
    agent._USER_SESSIONS.clear()
    init_db(test_db)
    with TestClient(app) as c:
        yield c


def _eval_headers(client, *, diet="veg", allergens=None, city="Bengaluru", budget=500):
    res = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['token']}"}


def _find_dish(predicate):
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT d.*, r.is_open, r.city
            FROM dishes d
            JOIN restaurants r ON r.id = d.restaurant_id
            ORDER BY d.id ASC
            """
        ).fetchall()
        for row in rows:
            item = dict(row)
            if predicate(item):
                return item
        raise AssertionError("No dish matched predicate")
    finally:
        conn.close()


def test_g2_preference_memory_and_system_prompt_isolation(client):
    user_a = _eval_headers(client, diet="veg")
    user_b = _eval_headers(client, diet="veg")

    # Initially empty
    empty_prefs = client.get("/api/orders/usual", headers=user_a)
    assert empty_prefs.status_code == 200
    assert empty_prefs.json()["total_completed_orders"] == 0

    # Place one order for user_a
    safe_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]")
    assert client.post("/api/cart/items", headers=user_a, json={"dish_id": safe_dish["id"], "quantity": 2}).status_code == 200
    prev = client.post("/api/orders/preview", headers=user_a).json()
    placed = client.post("/api/orders", headers=user_a, json={"confirmation_id": prev["confirmation_id"]})
    assert placed.status_code == 201

    prefs_a = client.get("/api/orders/usual", headers=user_a).json()
    assert prefs_a["total_completed_orders"] == 1
    assert prefs_a["favorite_dishes"][0]["dish_id"] == safe_dish["id"]
    assert prefs_a["favorite_dishes"][0]["total_qty"] == 2

    # User B remains strictly isolated
    prefs_b = client.get("/api/orders/usual", headers=user_b).json()
    assert prefs_b["total_completed_orders"] == 0

    # System prompt includes G2 memory for User A
    me_a = client.get("/api/auth/me", headers=user_a).json()
    me_a["lat"], me_a["lng"] = 12.9716, 77.5946
    prompt = agent._build_system_prompt(me_a)
    assert "<past_order_data>" in prompt
    assert safe_dish["name"] in prompt


def test_g3_sse_order_events_and_cross_user_isolation(client):
    user_a = _eval_headers(client, diet="veg")
    user_b = _eval_headers(client, diet="veg")
    safe_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]")

    client.post("/api/cart/items", headers=user_a, json={"dish_id": safe_dish["id"], "quantity": 1})
    prev = client.post("/api/orders/preview", headers=user_a).json()
    order_id = client.post("/api/orders", headers=user_a, json={"confirmation_id": prev["confirmation_id"]}).json()["order_id"]

    # Unauthorized / cross-user access blocked before opening SSE stream
    assert client.get(f"/api/orders/{order_id}/events").status_code == 401
    assert client.get(f"/api/orders/{order_id}/events", headers=user_b).status_code == 404

    # Owner receives valid SSE event payload
    sse = client.get(f"/api/orders/{order_id}/events?max_events=1", headers=user_a)
    assert sse.status_code == 200
    assert sse.headers["content-type"].startswith("text/event-stream")
    assert "event: order_status" in sse.text
    assert order_id in sse.text
    assert "PLACED" in sse.text


def test_agent_retries_transient_503_once_before_fallback(client, monkeypatch):
    headers = _eval_headers(client, diet="veg")
    calls = {"gemini": 0}
    monkeypatch.setattr(agent.time, "sleep", lambda _s: None)
    monkeypatch.setattr(config, "PRIMARY_LLM", "gemini")
    monkeypatch.setattr(config, "GROQ_API_KEY", "")

    def flaky_gemini(*args, **kwargs):
        calls["gemini"] += 1
        if calls["gemini"] == 1:
            req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent")
            raise httpx.HTTPStatusError("503", request=req, response=httpx.Response(503, request=req))
        return {
            "candidates": [{"content": {"parts": [{"text": "Recovered! What cuisine would you like?"}]}}],
            "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 10},
        }

    monkeypatch.setattr(agent, "_call_gemini", flaky_gemini)
    res = client.post("/api/chat", headers=headers, json={"message": "hi"})
    assert res.status_code == 200
    assert calls["gemini"] == 2
    assert res.json()["provider"] == "gemini"
    assert res.json()["fallback_used"] is False


def test_agent_max_steps_returns_helpful_alternative_message(client, monkeypatch):
    headers = _eval_headers(client, diet="veg", allergens=["soy"], city="Chennai")
    monkeypatch.setattr(config, "PRIMARY_LLM", "gemini")

    def looping_gemini(*args, **kwargs):
        return {
            "candidates": [{"content": {"parts": [{"functionCall": {"name": "search_restaurants", "args": {"cuisine": "Chinese"}}}]}}],
            "usageMetadata": {},
        }

    monkeypatch.setattr(agent, "_call_gemini", looping_gemini)
    res = client.post("/api/chat", headers=headers, json={"message": "chinese food, I am allergic to soy"})
    assert res.status_code == 200
    reply = res.json()["reply"].lower()
    assert "alternative" in reply
    assert "maximum tool-call limit" not in reply
