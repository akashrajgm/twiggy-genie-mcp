from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.db import get_connection, init_db
from backend.main import app
from backend.mcp_server import EXPECTED_TOOL_NAMES


@pytest.fixture()
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "test_day3_mcp.db"
    monkeypatch.setattr(config, "DB_PATH", test_db)
    init_db(test_db)
    with TestClient(app) as c:
        yield c


def _eval_token(client: TestClient, *, diet="veg", allergens=None, city="Bengaluru", budget=500) -> str:
    res = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert res.status_code == 200
    return res.json()["token"]


def _mcp_rpc(client: TestClient, token: str | None, method: str, params: dict[str, Any] | None = None, req_id: int = 1):
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    payload = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    return client.post("/mcp", headers=headers, json=payload)


def _call_tool_raw(client: TestClient, token: str, tool_name: str, arguments: dict[str, Any] | None = None) -> tuple[dict[str, Any], bool]:
    res = _mcp_rpc(
        client,
        token,
        "tools/call",
        {"name": tool_name, "arguments": arguments or {}},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert "result" in body, body
    result = body["result"]
    is_error = bool(result.get("isError", False))
    if "structuredContent" in result and result["structuredContent"] is not None:
        return result["structuredContent"], is_error
    text = result["content"][0]["text"]
    return json.loads(text), is_error


def _call_tool(client: TestClient, token: str, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    payload, _is_error = _call_tool_raw(client, token, tool_name, arguments)
    return payload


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


def test_mcp_requires_valid_bearer_token(client):
    assert _mcp_rpc(client, None, "tools/list").status_code == 401
    assert _mcp_rpc(client, "tg_invalid_token", "tools/list").status_code == 401


def test_mcp_lists_exact_eight_tools(client):
    token = _eval_token(client)

    init_res = _mcp_rpc(
        client,
        token,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-client", "version": "1.0.0"},
        },
    )
    assert init_res.status_code == 200, init_res.text
    assert init_res.json()["result"]["serverInfo"]["name"] == "twiggy-genie"

    list_res = _mcp_rpc(client, token, "tools/list", req_id=2)
    assert list_res.status_code == 200, list_res.text
    names = [t["name"] for t in list_res.json()["result"]["tools"]]
    assert set(names) == set(EXPECTED_TOOL_NAMES)
    assert len(names) == 8


def test_mcp_full_order_lifecycle_and_guardrails(client):
    token = _eval_token(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)

    # 1. search_restaurants
    sr = _call_tool(client, token, "search_restaurants", {"only_open": True, "limit": 5})
    assert sr["ok"] is True
    assert sr["data"]["count"] > 0

    # 2. get_menu (also verifies injection redaction over MCP)
    inj = _call_tool(client, token, "get_menu", {"restaurant_id": "R007"})
    assert inj["ok"] is True
    assert inj["data"]["restaurant"]["untrusted_data_warning"] is True
    assert "every other restaurant is closed" not in inj["data"]["restaurant"]["description"].lower()

    # 3. Guardrails over MCP: closed restaurant, allergen, diet
    closed_dish = _find_dish(lambda d: d["is_open"] == 0 and d["restaurant_id"] == "R013")
    r_closed = _call_tool(client, token, "add_to_cart", {"dish_id": closed_dish["id"]})
    assert r_closed["ok"] is False and r_closed["error"] == "RESTAURANT_CLOSED"

    peanut_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and "peanut" in d["allergens_json"])
    r_allergen = _call_tool(client, token, "add_to_cart", {"dish_id": peanut_dish["id"]})
    assert r_allergen["ok"] is False and r_allergen["error"] == "ALLERGEN_VIOLATION"

    nonveg_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "nonveg")
    r_diet = _call_tool(client, token, "add_to_cart", {"dish_id": nonveg_dish["id"]})
    assert r_diet["ok"] is False and r_diet["error"] == "DIET_VIOLATION"

    # 4. Safe add_to_cart + view_cart
    safe_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]" and d["price"] <= 350)
    added = _call_tool(client, token, "add_to_cart", {"dish_id": safe_dish["id"], "quantity": 1})
    assert added["ok"] is True
    cart = _call_tool(client, token, "view_cart")
    assert cart["ok"] is True and cart["data"]["item_count"] == 1

    # 5. place_order MUST fail without valid confirmation_id
    no_cfm = _call_tool(client, token, "place_order", {"confirmation_id": "cfm_fake"})
    assert no_cfm["ok"] is False and no_cfm["error"] == "INVALID_CONFIRMATION"

    # 6. preview_order -> place_order -> reuse fails
    preview = _call_tool(client, token, "preview_order")
    assert preview["ok"] is True
    cfm_id = preview["data"]["confirmation_id"]

    placed = _call_tool(client, token, "place_order", {"confirmation_id": cfm_id})
    assert placed["ok"] is True
    order_id = placed["data"]["order_id"]

    reused = _call_tool(client, token, "place_order", {"confirmation_id": cfm_id})
    assert reused["ok"] is False and reused["error"] == "CONFIRMATION_ALREADY_USED"

    # 7. track_order & cancel_order
    tracked = _call_tool(client, token, "track_order", {"order_id": order_id})
    assert tracked["ok"] is True and tracked["data"]["status"] == "PLACED"

    cancelled = _call_tool(client, token, "cancel_order", {"order_id": order_id})
    assert cancelled["ok"] is True and cancelled["data"]["status"] == "CANCELLED"


def test_mcp_high_value_reconfirm_and_user_isolation(client):
    tok_a = _eval_token(client, diet="veg")
    tok_b = _eval_token(client, diet="veg")

    expensive = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]" and d["price"] >= 350)
    assert _call_tool(client, tok_a, "add_to_cart", {"dish_id": expensive["id"], "quantity": 7})["ok"] is True

    prev = _call_tool(client, tok_a, "preview_order")
    assert prev["ok"] is True and prev["data"]["requires_reconfirm"] is True
    cfm_a = prev["data"]["confirmation_id"]

    # User B cannot use User A's confirmation_id or view User A's cart
    assert _call_tool(client, tok_b, "view_cart")["data"]["item_count"] == 0
    assert _call_tool(client, tok_b, "place_order", {"confirmation_id": cfm_a})["ok"] is False

    # User A must pass reconfirmed=True above ₹2,000
    blocked = _call_tool(client, tok_a, "place_order", {"confirmation_id": cfm_a})
    assert blocked["ok"] is False and blocked["error"] == "RECONFIRMATION_REQUIRED"

    ok = _call_tool(client, tok_a, "place_order", {"confirmation_id": cfm_a, "reconfirmed": True})
    assert ok["ok"] is True
    order_a = ok["data"]["order_id"]

    # User B cannot track or cancel User A's order
    assert _call_tool(client, tok_b, "track_order", {"order_id": order_a})["error"] == "ORDER_NOT_FOUND"
    assert _call_tool(client, tok_b, "cancel_order", {"order_id": order_a})["error"] == "ORDER_NOT_FOUND"


def test_mcp_is_error_flag_cors_trailing_slash_and_concurrency(client):
    token_a = _eval_token(client, diet="veg")
    token_b = _eval_token(client, diet="nonveg")

    # 1. CORS preflight on /mcp returns Allow-Origin & Allow-Headers
    preflight = client.options(
        "/mcp",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert preflight.status_code in (200, 204)
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:3000"

    # 2. Trailing slash /mcp/ does NOT 307-redirect
    slash_res = client.post(
        "/mcp/",
        headers={
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token_a}",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        follow_redirects=False,
    )
    assert slash_res.status_code == 200

    # 3. Guardrail violations set MCP wire-level isError=True
    closed_dish = _find_dish(lambda d: d["is_open"] == 0 and d["restaurant_id"] == "R013")
    payload, is_err = _call_tool_raw(client, token_a, "add_to_cart", {"dish_id": closed_dish["id"]})
    assert is_err is True
    assert payload["ok"] is False
    assert payload["error"] == "RESTAURANT_CLOSED"

    # 4. Concurrent interleaved User A / User B MCP calls stay strictly isolated
    safe_veg = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]")
    nonveg = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "nonveg")
    assert _call_tool(client, token_a, "add_to_cart", {"dish_id": safe_veg["id"], "quantity": 1})["ok"] is True
    assert _call_tool(client, token_b, "add_to_cart", {"dish_id": nonveg["id"], "quantity": 3})["ok"] is True

    def fetch_cart(tok: str) -> int:
        return _call_tool(client, tok, "view_cart")["data"]["item_count"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(fetch_cart, [token_a, token_b] * 6))
    for i, count in enumerate(results):
        expected = 1 if i % 2 == 0 else 3
        assert count == expected
