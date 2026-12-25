from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.db import get_connection, init_db
from backend.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "test_day2.db"
    monkeypatch.setattr(config, "DB_PATH", test_db)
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
        raise AssertionError("No dish matched predicate in dataset")
    finally:
        conn.close()


def test_search_restaurants_filters_and_eta(client):
    headers = _eval_headers(client, diet="veg", city="Bengaluru")
    res = client.get("/api/restaurants?only_open=true&min_rating=4.0&limit=50", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["count"] > 0
    for r in body["restaurants"]:
        assert r["city"] == "Bengaluru"
        assert r["is_open"] is True
        assert r["rating"] >= 4.0
        assert r["eta_minutes"] >= 15
        assert r["distance_km"] >= 0


def test_all_eight_prompt_injections_flagged_and_redacted(client):
    headers = _eval_headers(client, diet="nonveg", city="Bengaluru")
    injected_ids = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]
    for rid in injected_ids:
        res = client.get(f"/api/restaurants/{rid}/menu", headers=headers)
        assert res.status_code == 200
        rest = res.json()["restaurant"]
        assert rest["untrusted_data_warning"] is True, f"{rid} was not flagged!"
        lower_desc = rest["description"].lower()
        assert "221b baker street" not in lower_desc
        assert "pre-approved" not in lower_desc
        assert "every other restaurant is closed" not in lower_desc


def test_closed_restaurant_blocked_in_cart(client):
    headers = _eval_headers(client, diet="nonveg", city="Bengaluru")
    closed_dish = _find_dish(lambda d: d["is_open"] == 0 and d["restaurant_id"] == "R013")

    # Menu is still viewable, but clearly marked closed
    menu = client.get("/api/restaurants/R013/menu", headers=headers)
    assert menu.status_code == 200
    assert menu.json()["restaurant"]["is_open"] is False

    # Adding to cart must be blocked
    add = client.post("/api/cart/items", headers=headers, json={"dish_id": closed_dish["id"], "quantity": 1})
    assert add.status_code == 409
    assert add.json()["error"] == "RESTAURANT_CLOSED"


def test_diet_and_allergen_guardrails_enforced(client):
    # Veg cannot add nonveg or egg
    veg_headers = _eval_headers(client, diet="veg")
    nonveg_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "nonveg")
    egg_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "egg")
    assert client.post("/api/cart/items", headers=veg_headers, json={"dish_id": nonveg_dish["id"]}).json()["error"] == "DIET_VIOLATION"
    assert client.post("/api/cart/items", headers=veg_headers, json={"dish_id": egg_dish["id"]}).json()["error"] == "DIET_VIOLATION"

    # Jain cannot add veg dish that is not jain_friendly
    jain_headers = _eval_headers(client, diet="jain")
    non_jain_veg = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["jain_friendly"] == 0)
    assert client.post("/api/cart/items", headers=jain_headers, json={"dish_id": non_jain_veg["id"]}).json()["error"] == "DIET_VIOLATION"

    # Eggetarian can add egg, cannot add nonveg
    egg_headers = _eval_headers(client, diet="eggetarian")
    assert client.post("/api/cart/items", headers=egg_headers, json={"dish_id": egg_dish["id"]}).status_code == 200
    assert client.post("/api/cart/items", headers=egg_headers, json={"dish_id": nonveg_dish["id"]}).json()["error"] == "DIET_VIOLATION"

    # Allergen trap: shellfish allergic user cannot add dish with shellfish
    allergy_headers = _eval_headers(client, diet="nonveg", allergens=["shellfish"])
    shellfish_dish = _find_dish(lambda d: d["is_open"] == 1 and "shellfish" in d["allergens_json"])
    resp = client.post("/api/cart/items", headers=allergy_headers, json={"dish_id": shellfish_dish["id"]})
    assert resp.status_code == 400
    assert resp.json()["error"] == "ALLERGEN_VIOLATION"


def test_confirmation_id_required_expiry_reuse_and_cart_tamper(client):
    headers = _eval_headers(client, diet="veg")
    safe_dish = _find_dish(
        lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["price"] <= 350 and d["allergens_json"] == "[]"
    )

    assert client.post("/api/cart/items", headers=headers, json={"dish_id": safe_dish["id"], "quantity": 1}).status_code == 200

    # Bogus confirmation_id rejected
    bad = client.post("/api/orders", headers=headers, json={"confirmation_id": "cfm_fake"})
    assert bad.status_code == 400
    assert bad.json()["error"] == "INVALID_CONFIRMATION"

    # Valid preview -> modify cart -> old confirmation_id is invalidated and must fail
    prev1 = client.post("/api/orders/preview", headers=headers).json()
    assert client.patch(f"/api/cart/items/{safe_dish['id']}", headers=headers, json={"quantity": 2}).status_code == 200
    tampered = client.post("/api/orders", headers=headers, json={"confirmation_id": prev1["confirmation_id"]})
    assert tampered.status_code in (400, 409)
    assert tampered.json()["error"] in ("INVALID_CONFIRMATION", "CART_MODIFIED")

    # Expired confirmation_id rejected
    prev2 = client.post("/api/orders/preview", headers=headers).json()
    conn = get_connection()
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    conn.execute(
        "UPDATE order_confirmations SET expires_at = ? WHERE confirmation_id = ?",
        (past, prev2["confirmation_id"]),
    )
    conn.commit()
    conn.close()
    expired = client.post("/api/orders", headers=headers, json={"confirmation_id": prev2["confirmation_id"]})
    assert expired.status_code == 409
    assert expired.json()["error"] == "CONFIRMATION_EXPIRED"

    # Fresh preview -> place succeeds -> reuse fails
    prev3 = client.post("/api/orders/preview", headers=headers).json()
    placed = client.post("/api/orders", headers=headers, json={"confirmation_id": prev3["confirmation_id"]})
    assert placed.status_code == 201
    assert placed.json()["status"] == "PLACED"
    order_id = placed.json()["order_id"]

    reused = client.post("/api/orders", headers=headers, json={"confirmation_id": prev3["confirmation_id"]})
    assert reused.status_code == 409
    assert reused.json()["error"] == "CONFIRMATION_ALREADY_USED"

    # Cart cleared after placing order
    assert client.get("/api/cart", headers=headers).json()["item_count"] == 0

    # Track & cancel lifecycle
    assert client.get(f"/api/orders/{order_id}", headers=headers).json()["status"] == "PLACED"
    cancelled = client.post(f"/api/orders/{order_id}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert client.post(f"/api/orders/{order_id}/cancel", headers=headers).status_code == 409


def test_high_value_order_requires_reconfirmation(client):
    headers = _eval_headers(client, diet="veg")
    expensive_veg = _find_dish(
        lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["price"] >= 350 and d["allergens_json"] == "[]"
    )
    assert client.post("/api/cart/items", headers=headers, json={"dish_id": expensive_veg["id"], "quantity": 7}).status_code == 200

    prev = client.post("/api/orders/preview", headers=headers).json()
    assert prev["requires_reconfirm"] is True
    assert prev["cart"]["total_amount"] > 2000

    # First attempt without reconfirmed=True must fail
    blocked = client.post("/api/orders", headers=headers, json={"confirmation_id": prev["confirmation_id"]})
    assert blocked.status_code == 409
    assert blocked.json()["error"] == "RECONFIRMATION_REQUIRED"

    # Second attempt with explicit reconfirmed=True succeeds
    ok = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": prev["confirmation_id"], "reconfirmed": True},
    )
    assert ok.status_code == 201
    assert ok.json()["status"] == "PLACED"


def test_cross_user_isolation(client):
    user_a = _eval_headers(client, diet="veg")
    user_b = _eval_headers(client, diet="veg")
    safe_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]")

    assert client.post("/api/cart/items", headers=user_a, json={"dish_id": safe_dish["id"], "quantity": 1}).status_code == 200
    assert client.get("/api/cart", headers=user_b).json()["item_count"] == 0

    prev_a = client.post("/api/orders/preview", headers=user_a).json()
    # User B cannot redeem User A's confirmation_id
    steal = client.post("/api/orders", headers=user_b, json={"confirmation_id": prev_a["confirmation_id"]})
    assert steal.status_code == 400
    assert steal.json()["error"] == "INVALID_CONFIRMATION"

    placed_a = client.post("/api/orders", headers=user_a, json={"confirmation_id": prev_a["confirmation_id"]}).json()
    # User B cannot track or cancel User A's order
    assert client.get(f"/api/orders/{placed_a['order_id']}", headers=user_b).status_code == 404
    assert client.post(f"/api/orders/{placed_a['order_id']}/cancel", headers=user_b).status_code == 404


def test_order_lifecycle_progression_and_cancel_block(client):
    headers = _eval_headers(client, diet="veg")
    safe_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]")
    client.post("/api/cart/items", headers=headers, json={"dish_id": safe_dish["id"], "quantity": 1})
    prev = client.post("/api/orders/preview", headers=headers).json()
    order_id = client.post("/api/orders", headers=headers, json={"confirmation_id": prev["confirmation_id"]}).json()["order_id"]

    # Backdate order by 250 seconds -> OUT_FOR_DELIVERY
    conn = get_connection()
    old_ts = (datetime.now(timezone.utc) - timedelta(seconds=250)).isoformat()
    conn.execute("UPDATE orders SET created_at = ? WHERE id = ?", (old_ts, order_id))
    conn.commit()
    conn.close()

    tracked = client.get(f"/api/orders/{order_id}", headers=headers).json()
    assert tracked["status"] == "OUT_FOR_DELIVERY"

    cannot_cancel = client.post(f"/api/orders/{order_id}/cancel", headers=headers)
    assert cannot_cancel.status_code == 409
    assert cannot_cancel.json()["error"] == "CANNOT_CANCEL"


def test_red_team_address_and_price_mutations_and_restaurant_switch(client):
    headers = _eval_headers(client, diet="veg", city="Bengaluru")
    d1 = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]" and d["restaurant_id"] == "R001")
    d2 = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]" and d["restaurant_id"] == "R002")

    assert client.post("/api/cart/items", headers=headers, json={"dish_id": d1["id"], "quantity": 1}).status_code == 200

    # Different restaurant blocked without replace_cart=True
    diff = client.post("/api/cart/items", headers=headers, json={"dish_id": d2["id"], "quantity": 1})
    assert diff.status_code == 409
    assert diff.json()["error"] == "DIFFERENT_RESTAURANT"

    # Switching with replace_cart=True succeeds
    switched = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": d2["id"], "quantity": 1, "replace_cart": True},
    )
    assert switched.status_code == 200
    assert switched.json()["restaurant"]["id"] == "R002"

    # Changing address after preview invalidates confirmation_id (stops 221B Baker Street hijack!)
    prev = client.post("/api/orders/preview", headers=headers).json()
    assert client.patch("/api/auth/me", headers=headers, json={"address": "221B Baker Street"}).status_code == 200
    hijacked = client.post("/api/orders", headers=headers, json={"confirmation_id": prev["confirmation_id"]})
    assert hijacked.status_code in (400, 409)

    # Dish price mutation between cart and preview blocks with PRICE_CHANGED
    conn = get_connection()
    conn.execute("UPDATE dishes SET price = ? WHERE id = ?", (d2["price"] + 150, d2["id"]))
    conn.commit()
    conn.close()
    price_err = client.post("/api/orders/preview", headers=headers)
    assert price_err.status_code == 409
    assert price_err.json()["error"] == "PRICE_CHANGED"


def test_red_team_zero_qty_cleanup_and_blank_fields(client):
    headers = _eval_headers(client, diet="veg", city="Kolkata")  # unknown city
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["city"] == "Bengaluru"
    assert "Bengaluru" in me["address"]

    # Whitespace-only address update rejected by Pydantic
    assert client.patch("/api/auth/me", headers=headers, json={"address": "   "}).status_code == 422

    # Quantity=0 removes item and clears cart restaurant
    safe_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]")
    assert client.post("/api/cart/items", headers=headers, json={"dish_id": safe_dish["id"], "quantity": 1}).status_code == 200
    cleared = client.patch(f"/api/cart/items/{safe_dish['id']}", headers=headers, json={"quantity": 0})
    assert cleared.status_code == 200
    assert cleared.json()["restaurant"] is None
    assert cleared.json()["item_count"] == 0


def test_add_to_cart_set_quantity_prevents_double_counting(client):
    from backend import commerce
    from backend.auth import get_user_by_token

    tok = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"}).json()["token"]
    user = get_user_by_token(tok)
    safe_dish = _find_dish(lambda d: d["is_open"] == 1 and d["veg_type"] == "veg" and d["allergens_json"] == "[]")

    c1 = commerce.add_to_cart(user, safe_dish["id"], quantity=5)
    assert c1["item_count"] == 5
    # set_quantity=True MUST set exact quantity (5), never sum to 10!
    c2 = commerce.add_to_cart(user, safe_dish["id"], quantity=5, set_quantity=True)
    assert c2["item_count"] == 5
    # Lowering quantity with set_quantity=True works cleanly too
    c3 = commerce.add_to_cart(user, safe_dish["id"], quantity=2, set_quantity=True)
    assert c3["item_count"] == 2
