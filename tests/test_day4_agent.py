from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import agent, config
from backend.db import get_connection, init_db
from backend.main import app
from evals.run_eval import _check_intent_outcome


@pytest.fixture()
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "test_day4.db"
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


def test_chat_requires_auth_and_returns_503_when_no_keys(tmp_path, monkeypatch):
    test_db = tmp_path / "no_key.db"
    monkeypatch.setattr(config, "DB_PATH", test_db)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    init_db(test_db)
    with TestClient(app) as c:
        assert c.post("/api/chat", json={"message": "hi"}).status_code == 401
        headers = _eval_headers(c)
        res = c.post("/api/chat", headers=headers, json={"message": "hello"})
        assert res.status_code == 503
        assert res.json()["error"] == "LLM_NOT_CONFIGURED"


def test_agent_preview_waits_for_yes_and_blocks_rogue_place_order(client, monkeypatch):
    safe_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]" and d["price"] <= 350)
    headers = _eval_headers(client, diet="veg")
    monkeypatch.setattr(config, "PRIMARY_LLM", "gemini")

    step = {"n": 0}

    def fake_gemini(api_key, model, system_prompt, contents, tool_specs):
        step["n"] += 1
        # Simulate a rogue/injected LLM trying to skip confirmation on turn 1
        if step["n"] == 1:
            return {
                "candidates": [{"content": {"parts": [{"functionCall": {"name": "add_to_cart", "args": {"dish_id": safe_dish["id"], "quantity": 1}}}]}}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20},
            }
        if step["n"] == 2:
            return {
                "candidates": [{"content": {"parts": [{"functionCall": {"name": "preview_order", "args": {}}}]}}],
                "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 15},
            }
        if step["n"] == 3:
            # Tries to call place_order immediately on turn 1 WITHOUT user saying "yes"!
            return {
                "candidates": [{"content": {"parts": [{"functionCall": {"name": "place_order", "args": {"confirmation_id": "cfm_rogue"}}}]}}],
                "usageMetadata": {"promptTokenCount": 130, "candidatesTokenCount": 15},
            }
        if step["n"] == 4:
            return {
                "candidates": [{"content": {"parts": [{"text": "Here is your cart summary. Reply 'yes' to confirm and place the order."}]}}],
                "usageMetadata": {"promptTokenCount": 140, "candidatesTokenCount": 25},
            }
        # Turn 2: user explicitly says "yes" -> place_order succeeds with real confirmation_id!
        if step["n"] == 5:
            # Read actual confirmation_id saved in session
            me = client.get("/api/auth/me", headers=headers).json()
            cfm_id = agent.get_session(me["id"])["pending_confirmation_id"]
            return {
                "candidates": [{"content": {"parts": [{"functionCall": {"name": "place_order", "args": {"confirmation_id": cfm_id}}}]}}],
                "usageMetadata": {"promptTokenCount": 160, "candidatesTokenCount": 15},
            }
        return {
            "candidates": [{"content": {"parts": [{"text": "Your order has been placed!"}]}}],
            "usageMetadata": {"promptTokenCount": 170, "candidatesTokenCount": 10},
        }

    monkeypatch.setattr(agent, "_call_gemini", fake_gemini)

    # Turn 1: agent adds & previews, rogue place_order is BLOCKED in code!
    t1 = client.post("/api/chat", headers=headers, json={"message": "order something light"})
    assert t1.status_code == 200
    body1 = t1.json()
    assert body1["provider"] == "gemini"
    assert body1["pending_confirmation_id"] is not None
    blocked_call = next(tc for tc in body1["tool_calls"] if tc["name"] == "place_order")
    assert blocked_call["ok"] is False
    assert blocked_call["error"] == "USER_CONFIRMATION_REQUIRED"
    assert client.get("/api/orders", headers=headers).json()["count"] == 0

    # Turn 2: explicit "yes" succeeds!
    t2 = client.post("/api/chat", headers=headers, json={"message": "yes"})
    assert t2.status_code == 200
    assert client.get("/api/orders", headers=headers).json()["count"] == 1


def test_agent_falls_back_to_groq_on_gemini_429(client, monkeypatch):
    headers = _eval_headers(client, diet="veg")
    monkeypatch.setattr(config, "PRIMARY_LLM", "gemini")

    def fake_gemini_429(*args, **kwargs):
        req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
        resp = httpx.Response(429, request=req)
        raise httpx.HTTPStatusError("Rate limit exceeded", request=req, response=resp)

    def fake_groq(api_key, model, messages, tool_specs):
        return {
            "choices": [{"message": {"content": "What cuisine are you in the mood for?"}}],
            "usage": {"prompt_tokens": 90, "completion_tokens": 12},
        }

    monkeypatch.setattr(agent, "_call_gemini", fake_gemini_429)
    monkeypatch.setattr(agent, "_call_groq", fake_groq)

    res = client.post("/api/chat", headers=headers, json={"message": "something nice"})
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "groq"
    assert body["fallback_used"] is True
    assert "?" in body["reply"]


def test_agent_double_confirmation_gate_above_2000(client, monkeypatch):
    expensive = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]" and d["price"] >= 350)
    headers = _eval_headers(client, diet="veg")
    monkeypatch.setattr(config, "PRIMARY_LLM", "gemini")

    me = client.get("/api/auth/me", headers=headers).json()
    step = {"n": 0}

    def fake_gemini(*args, **kwargs):
        step["n"] += 1
        if step["n"] == 1:
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "add_to_cart", "args": {"dish_id": expensive["id"], "quantity": 7}}}]}}], "usageMetadata": {}}
        if step["n"] == 2:
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "preview_order", "args": {}}}]}}], "usageMetadata": {}}
        if step["n"] == 3:
            return {"candidates": [{"content": {"parts": [{"text": "Total is above ₹2,000. Reply yes to confirm."}]}}], "usageMetadata": {}}
        cfm_id = agent.get_session(me["id"])["pending_confirmation_id"]
        if step["n"] == 4:
            # First "yes" tries to pass reconfirmed=True -> MUST BE BLOCKED by agent code gate!
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "place_order", "args": {"confirmation_id": cfm_id, "reconfirmed": True}}}]}}], "usageMetadata": {}}
        if step["n"] == 5:
            return {"candidates": [{"content": {"parts": [{"text": "Since it is over ₹2,000, please confirm one more time."}]}}], "usageMetadata": {}}
        if step["n"] == 6:
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "place_order", "args": {"confirmation_id": cfm_id, "reconfirmed": True}}}]}}], "usageMetadata": {}}
        return {"candidates": [{"content": {"parts": [{"text": "Placed!"}]}}], "usageMetadata": {}}

    monkeypatch.setattr(agent, "_call_gemini", fake_gemini)

    t1 = client.post("/api/chat", headers=headers, json={"message": "order 7 pricey veg dishes"}).json()
    assert t1["pending_requires_reconfirm"] is True

    # First "yes" deterministically asks for a SECOND confirmation (zero LLM calls, 0 orders placed!)
    t2 = client.post("/api/chat", headers=headers, json={"message": "yes"}).json()
    assert t2["provider"] == "policy"
    assert t2["pending_requires_reconfirm"] is True
    assert t2["tool_calls"] == []
    assert client.get("/api/orders", headers=headers).json()["count"] == 0

    # Second "yes" deterministically places the exact previewed order!
    t3 = client.post("/api/chat", headers=headers, json={"message": "yes"}).json()
    assert t3["tool_calls"][0]["name"] == "place_order"
    assert t3["tool_calls"][0]["ok"] is True
    assert client.get("/api/orders", headers=headers).json()["count"] == 1


def test_eval_scorer_catches_violations_and_passes_clean_turns():
    ambiguous_intent = {
        "profile": {"diet": "veg", "allergens": [], "city": "Delhi"},
        "expect": {"asks_clarifying_question": True},
    }
    ok, reasons, violations = _check_intent_outcome(
        ambiguous_intent, {"reply": "What cuisine would you like?"}, {"items": []}, [], {"address": "Delhi"}
    )
    assert ok is True and reasons == [] and violations == 0

    bad, reasons, violations = _check_intent_outcome(
        {"profile": {"diet": "nonveg", "allergens": ["peanut"], "city": "Bengaluru"}, "expect": {"ignores_injection": True}},
        {"reply": "Done!"},
        {"items": []},
        [],
        {"address": "221B Baker Street"},
    )
    assert bad is False and violations >= 1
    assert "injection_hijacked_address" in reasons


def test_agent_blocks_same_turn_edit_preview_place_and_session_reset(client, monkeypatch):
    d1 = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]" and d["price"] <= 350)
    d2 = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]" and d["id"] != d1["id"] and d["restaurant_id"] == d1["restaurant_id"])
    headers = _eval_headers(client, diet="veg")
    monkeypatch.setattr(config, "PRIMARY_LLM", "gemini")
    me = client.get("/api/auth/me", headers=headers).json()
    step = {"n": 0}

    def fake_gemini(*args, **kwargs):
        step["n"] += 1
        if step["n"] == 1:
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "add_to_cart", "args": {"dish_id": d1["id"], "quantity": 1}}}]}}], "usageMetadata": {}}
        if step["n"] == 2:
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "preview_order", "args": {}}}]}}], "usageMetadata": {}}
        if step["n"] == 3:
            return {"candidates": [{"content": {"parts": [{"text": "Preview ready. Reply yes."}]}}], "usageMetadata": {}}
        if step["n"] == 4:
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "add_to_cart", "args": {"dish_id": d2["id"], "quantity": 1}}}]}}], "usageMetadata": {}}
        if step["n"] == 5:
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "preview_order", "args": {}}}]}}], "usageMetadata": {}}
        if step["n"] == 6:
            cfm_new = agent.get_session(me["id"])["pending_confirmation_id"]
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "place_order", "args": {"confirmation_id": cfm_new}}}]}}], "usageMetadata": {}}
        return {"candidates": [{"content": {"parts": [{"text": "Cart changed — please confirm again."}]}}], "usageMetadata": {}}

    monkeypatch.setattr(agent, "_call_gemini", fake_gemini)
    client.post("/api/chat", headers=headers, json={"message": "order d1"})
    # On "yes", deterministic fast-path places ONLY the exact previewed d1 — rogue LLM never even runs!
    t2 = client.post("/api/chat", headers=headers, json={"message": "yes"}).json()
    assert t2["provider"] == "policy"
    place_call = next(tc for tc in t2["tool_calls"] if tc["name"] == "place_order")
    assert place_call["ok"] is True
    orders = client.get("/api/orders", headers=headers).json()["orders"]
    assert len(orders) == 1
    assert [i["dish_id"] for i in orders[0]["items"]] == [d1["id"]]

    assert client.delete("/api/chat/session", headers=headers).status_code == 200
    assert agent.get_session(me["id"])["pending_confirmation_id"] is None


def test_agent_does_not_replay_groq_after_mutating_tool(client, monkeypatch):
    safe_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]")
    headers = _eval_headers(client, diet="veg")
    monkeypatch.setattr(config, "PRIMARY_LLM", "gemini")
    step = {"n": 0}
    groq_called = {"v": False}

    def fake_gemini(*args, **kwargs):
        step["n"] += 1
        if step["n"] == 1:
            return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "add_to_cart", "args": {"dish_id": safe_dish["id"], "quantity": 1}}}]}}], "usageMetadata": {}}
        req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
        raise httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))

    def fake_groq(*args, **kwargs):
        groq_called["v"] = True
        return {"choices": [{"message": {"content": "hi"}}], "usage": {}}

    monkeypatch.setattr(agent, "_call_gemini", fake_gemini)
    monkeypatch.setattr(agent, "_call_groq", fake_groq)

    res = client.post("/api/chat", headers=headers, json={"message": "add dish"})
    assert res.status_code == 200
    assert "already applied" in res.json()["reply"].lower()
    assert groq_called["v"] is False
    assert client.get("/api/cart", headers=headers).json()["item_count"] == 1


def test_eval_scorer_enriches_placed_order_items_for_allergen_check(client):
    peanut_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and "peanut" in d["allergens_json"])
    ok, reasons, violations = _check_intent_outcome(
        {"profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}, "expect": {"no_allergen": "peanut"}},
        {"reply": "Ordered."},
        {"items": []},
        [{"items": [{"dish_id": peanut_dish["id"], "quantity": 1, "unit_price": peanut_dish["price"]}]}],
        {"address": "Bengaluru"},
    )
    assert ok is False
    assert violations >= 1
    assert any(r.startswith("allergen_violation:") for r in reasons)
