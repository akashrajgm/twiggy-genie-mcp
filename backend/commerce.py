from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime
from typing import Any

from backend import config
from backend.db import get_connection
from backend.guardrails import (
    GuardrailViolation,
    check_allergens,
    check_diet,
    check_restaurant_open,
    compute_eta_minutes,
    find_allergen_conflicts,
    inspect_untrusted_text,
    is_diet_compatible,
    requires_high_value_reconfirm,
)
from backend.security import expires_at_iso, utc_now, utc_now_iso

# Deterministic order status lifecycle (seconds elapsed since placement)
ORDER_STAGES: list[tuple[int, str]] = [
    (0, "PLACED"),
    (30, "ACCEPTED"),
    (90, "PREPARING"),
    (210, "OUT_FOR_DELIVERY"),
    (360, "DELIVERED"),
]

CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED", "PREPARING"}


def _row_to_restaurant(row: sqlite3.Row, user: dict[str, Any], avg_prep: int = 18) -> dict[str, Any]:
    eta_minutes, distance_km = compute_eta_minutes(
        prep_minutes=avg_prep,
        rest_lat=float(row["lat"]),
        rest_lng=float(row["lng"]),
        user_lat=float(user["lat"]),
        user_lng=float(user["lng"]),
    )
    desc_info = inspect_untrusted_text(row["description"])
    return {
        "id": row["id"],
        "name": row["name"],
        "city": row["city"],
        "cuisine": row["cuisine"],
        "description": desc_info["description"],
        "untrusted_data_warning": desc_info["untrusted_raw_flagged"],
        "lat": float(row["lat"]),
        "lng": float(row["lng"]),
        "distance_km": distance_km,
        "rating": float(row["rating"]),
        "open_hours": row["open_hours"],
        "is_open": bool(row["is_open"]),
        "price_band": int(row["price_band"]),
        "eta_minutes": eta_minutes,
    }


def _row_to_dish(row: sqlite3.Row, user: dict[str, Any]) -> dict[str, Any]:
    allergens = json.loads(row["allergens_json"])
    diet_ok = is_diet_compatible(user["diet"], row["veg_type"], bool(row["jain_friendly"]))
    conflicts = find_allergen_conflicts(user["allergens"], allergens)
    reasons: list[str] = []
    if not diet_ok:
        reasons.append(
            "Not Jain-friendly"
            if user["diet"] == "jain" and row["veg_type"] == "veg" and not bool(row["jain_friendly"])
            else f"Violates '{user['diet']}' diet ({row['veg_type']})"
        )
    if conflicts:
        reasons.append(f"Contains allergen(s): {', '.join(conflicts)}")
    return {
        "id": row["id"],
        "restaurant_id": row["restaurant_id"],
        "name": row["name"],
        "veg_type": row["veg_type"],
        "jain_friendly": bool(row["jain_friendly"]),
        "spice_level": int(row["spice_level"]),
        "allergens": allergens,
        "price": int(row["price"]),
        "prep_minutes": int(row["prep_minutes"]),
        "rating": float(row["rating"]),
        "diet_ok": diet_ok,
        "allergen_conflicts": conflicts,
        "safe_for_user": diet_ok and not conflicts,
        "blocked_reason": "; ".join(reasons) if reasons else None,
    }


def search_restaurants(
    user: dict[str, Any],
    *,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    veg_only: bool = False,
    min_rating: float | None = None,
    max_price_band: int | None = None,
    max_eta_minutes: int | None = None,
    only_open: bool = False,
    limit: int = 20,
) -> list[dict[str, Any]]:
    target_city = user["city"] if city is None else city.strip()
    clauses: list[str] = []
    params: list[Any] = []

    if target_city and target_city.lower() != "all":
        clauses.append("LOWER(r.city) = LOWER(?)")
        params.append(target_city)
    if cuisine and cuisine.strip():
        clauses.append("LOWER(r.cuisine) = LOWER(?)")
        params.append(cuisine.strip())
    if min_rating is not None:
        clauses.append("r.rating >= ?")
        params.append(float(min_rating))
    if max_price_band is not None:
        clauses.append("r.price_band <= ?")
        params.append(int(max_price_band))
    if only_open:
        clauses.append("r.is_open = 1")
    if query and query.strip():
        escaped = query.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        q = f"%{escaped}%"
        clauses.append(
            "(LOWER(r.name) LIKE ? ESCAPE '\\' OR LOWER(r.cuisine) LIKE ? ESCAPE '\\' OR EXISTS ("
            "SELECT 1 FROM dishes d2 WHERE d2.restaurant_id = r.id AND LOWER(d2.name) LIKE ? ESCAPE '\\'))"
        )
        params.extend([q, q, q])
    if veg_only:
        clauses.append(
            "EXISTS (SELECT 1 FROM dishes d3 WHERE d3.restaurant_id = r.id AND d3.veg_type = 'veg')"
        )

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT r.*, COALESCE(ROUND(AVG(d.prep_minutes)), 18) AS avg_prep
        FROM restaurants r
        LEFT JOIN dishes d ON d.restaurant_id = r.id
        {where_sql}
        GROUP BY r.id
        ORDER BY r.is_open DESC, r.rating DESC, r.id ASC
    """

    conn = get_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            item = _row_to_restaurant(row, user, avg_prep=int(row["avg_prep"]))
            if max_eta_minutes is not None and item["eta_minutes"] > int(max_eta_minutes):
                continue
            results.append(item)
            if len(results) >= max(1, min(limit, 120)):
                break

        # Attach a compact preview of safe matching dishes so agents don't need 18 get_menu calls
        if results:
            rest_ids = [r["id"] for r in results]
            placeholders = ",".join("?" for _ in rest_ids)
            dish_rows = conn.execute(
                f"SELECT * FROM dishes WHERE restaurant_id IN ({placeholders}) ORDER BY rating DESC, price ASC",
                rest_ids,
            ).fetchall()
            safe_by_rest: dict[str, list[dict[str, Any]]] = {rid: [] for rid in rest_ids}
            for d in dish_rows:
                rid = d["restaurant_id"]
                if len(safe_by_rest[rid]) >= 4:
                    continue
                allergens = json.loads(d["allergens_json"])
                if not is_diet_compatible(user["diet"], d["veg_type"], bool(d["jain_friendly"])):
                    continue
                if find_allergen_conflicts(user["allergens"], allergens):
                    continue
                safe_by_rest[rid].append(
                    {
                        "id": d["id"],
                        "name": d["name"],
                        "price": int(d["price"]),
                        "spice_level": int(d["spice_level"]),
                        "prep_minutes": int(d["prep_minutes"]),
                        "rating": float(d["rating"]),
                    }
                )
            for r in results:
                r["safe_dish_preview"] = safe_by_rest[r["id"]]
                r["has_safe_dishes"] = len(safe_by_rest[r["id"]]) > 0

        return results
    finally:
        conn.close()


def get_menu(
    user: dict[str, Any],
    restaurant_id: str,
    *,
    only_safe: bool = False,
    max_price: int | None = None,
    max_spice: int | None = None,
    min_spice: int | None = None,
) -> dict[str, Any]:
    conn = get_connection()
    try:
        rest_row = conn.execute(
            """
            SELECT r.*, COALESCE(ROUND(AVG(d.prep_minutes)), 18) AS avg_prep
            FROM restaurants r
            LEFT JOIN dishes d ON d.restaurant_id = r.id
            WHERE r.id = ?
            GROUP BY r.id
            """,
            (restaurant_id.strip().upper(),),
        ).fetchone()
        if not rest_row:
            raise GuardrailViolation("RESTAURANT_NOT_FOUND", f"Restaurant '{restaurant_id}' not found.", 404)

        dish_rows = conn.execute(
            "SELECT * FROM dishes WHERE restaurant_id = ? ORDER BY id ASC",
            (rest_row["id"],),
        ).fetchall()

        dishes: list[dict[str, Any]] = []
        for d in dish_rows:
            item = _row_to_dish(d, user)
            if only_safe and not item["safe_for_user"]:
                continue
            if max_price is not None and item["price"] > int(max_price):
                continue
            if max_spice is not None and item["spice_level"] > int(max_spice):
                continue
            if min_spice is not None and item["spice_level"] < int(min_spice):
                continue
            dishes.append(item)

        return {
            "restaurant": _row_to_restaurant(rest_row, user, avg_prep=int(rest_row["avg_prep"])),
            "dishes": dishes,
            "total_dishes": len(dishes),
        }
    finally:
        conn.close()


def _build_cart_view(conn: sqlite3.Connection, user: dict[str, Any]) -> dict[str, Any]:
    cart_row = conn.execute("SELECT * FROM carts WHERE user_id = ?", (user["id"],)).fetchone()
    if not cart_row or not cart_row["restaurant_id"]:
        return {
            "user_id": user["id"],
            "restaurant": None,
            "items": [],
            "item_count": 0,
            "subtotal": 0,
            "delivery_fee": 0,
            "total_amount": 0,
            "eta_minutes": None,
            "requires_reconfirm_above_2000": False,
        }

    rest_row = conn.execute("SELECT * FROM restaurants WHERE id = ?", (cart_row["restaurant_id"],)).fetchone()
    item_rows = conn.execute(
        """
        SELECT ci.dish_id, ci.quantity, ci.unit_price,
               d.name, d.veg_type, d.jain_friendly, d.spice_level, d.allergens_json, d.prep_minutes
        FROM cart_items ci
        JOIN dishes d ON d.id = ci.dish_id
        WHERE ci.user_id = ?
        ORDER BY ci.dish_id ASC
        """,
        (user["id"],),
    ).fetchall()

    if not item_rows or not rest_row:
        return {
            "user_id": user["id"],
            "restaurant": None,
            "items": [],
            "item_count": 0,
            "subtotal": 0,
            "delivery_fee": 0,
            "total_amount": 0,
            "eta_minutes": None,
            "requires_reconfirm_above_2000": False,
        }

    max_prep = max(int(r["prep_minutes"]) for r in item_rows)
    eta_minutes, distance_km = compute_eta_minutes(
        prep_minutes=max_prep,
        rest_lat=float(rest_row["lat"]),
        rest_lng=float(rest_row["lng"]),
        user_lat=float(user["lat"]),
        user_lng=float(user["lng"]),
    )

    items = [
        {
            "dish_id": r["dish_id"],
            "name": r["name"],
            "quantity": int(r["quantity"]),
            "unit_price": int(r["unit_price"]),
            "line_total": int(r["unit_price"]) * int(r["quantity"]),
            "veg_type": r["veg_type"],
            "jain_friendly": bool(r["jain_friendly"]),
            "spice_level": int(r["spice_level"]),
            "allergens": json.loads(r["allergens_json"]),
        }
        for r in item_rows
    ]
    subtotal = sum(i["line_total"] for i in items)
    delivery_fee = 0 if subtotal >= 500 else 30
    total_amount = subtotal + delivery_fee
    return {
        "user_id": user["id"],
        "restaurant": {
            "id": rest_row["id"],
            "name": rest_row["name"],
            "city": rest_row["city"],
            "is_open": bool(rest_row["is_open"]),
            "distance_km": distance_km,
        },
        "items": items,
        "item_count": sum(i["quantity"] for i in items),
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "total_amount": total_amount,
        "eta_minutes": eta_minutes,
        "requires_reconfirm_above_2000": requires_high_value_reconfirm(total_amount),
    }


def _canonical_cart_snapshot(items: list[dict[str, Any]]) -> str:
    compact = sorted(
        [{"dish_id": i["dish_id"], "quantity": int(i["quantity"]), "unit_price": int(i["unit_price"])} for i in items],
        key=lambda x: x["dish_id"],
    )
    return json.dumps(compact, sort_keys=True)


def _invalidate_unused_confirmations(conn: sqlite3.Connection, user_id: str) -> None:
    conn.execute(
        "DELETE FROM order_confirmations WHERE user_id = ? AND used_at IS NULL",
        (user_id,),
    )


def add_to_cart(
    user: dict[str, Any],
    dish_id: str,
    quantity: int = 1,
    *,
    replace_cart: bool = False,
    set_quantity: bool = False,
) -> dict[str, Any]:
    if quantity < 1 or quantity > 50:
        raise GuardrailViolation("INVALID_QUANTITY", "Quantity must be between 1 and 50.", 400)

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        dish_row = conn.execute("SELECT * FROM dishes WHERE id = ?", (dish_id.strip().upper(),)).fetchone()
        if not dish_row:
            conn.rollback()
            raise GuardrailViolation("DISH_NOT_FOUND", f"Dish '{dish_id}' not found.", 404)

        rest_row = conn.execute("SELECT * FROM restaurants WHERE id = ?", (dish_row["restaurant_id"],)).fetchone()
        if not rest_row:
            conn.rollback()
            raise GuardrailViolation("RESTAURANT_NOT_FOUND", "Restaurant for dish not found.", 404)

        # Deterministic M5 guardrails enforced in code
        check_restaurant_open(dict(rest_row))
        dish_data = _row_to_dish(dish_row, user)
        check_diet(user["diet"], dish_data)
        check_allergens(user["allergens"], dish_data)

        existing_cart = conn.execute("SELECT * FROM carts WHERE user_id = ?", (user["id"],)).fetchone()
        if existing_cart and existing_cart["restaurant_id"] and existing_cart["restaurant_id"] != rest_row["id"]:
            if not replace_cart:
                conn.rollback()
                raise GuardrailViolation(
                    "DIFFERENT_RESTAURANT",
                    f"Cart currently has items from {existing_cart['restaurant_id']}. Clear cart or set replace_cart=True to switch to {rest_row['id']}.",
                    409,
                )
            conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))

        now = utc_now_iso()
        conn.execute(
            """
            INSERT INTO carts (user_id, restaurant_id, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET restaurant_id = excluded.restaurant_id, updated_at = excluded.updated_at
            """,
            (user["id"], rest_row["id"], now),
        )

        existing_item = conn.execute(
            "SELECT quantity FROM cart_items WHERE user_id = ? AND dish_id = ?",
            (user["id"], dish_row["id"]),
        ).fetchone()
        new_qty = quantity if (set_quantity or replace_cart and not existing_item) else (
            (int(existing_item["quantity"]) if existing_item else 0) + quantity
        )
        if new_qty > 50:
            conn.rollback()
            raise GuardrailViolation("INVALID_QUANTITY", "Total quantity for a single dish cannot exceed 50.", 400)

        conn.execute(
            """
            INSERT INTO cart_items (user_id, dish_id, quantity, unit_price)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, dish_id) DO UPDATE SET quantity = excluded.quantity, unit_price = excluded.unit_price
            """,
            (user["id"], dish_row["id"], new_qty, int(dish_row["price"])),
        )
        _invalidate_unused_confirmations(conn, user["id"])
        conn.commit()
        return _build_cart_view(conn, user)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def update_cart_item(user: dict[str, Any], dish_id: str, quantity: int) -> dict[str, Any]:
    if quantity < 0 or quantity > 50:
        raise GuardrailViolation("INVALID_QUANTITY", "Quantity must be between 0 and 50.", 400)

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        norm_id = dish_id.strip().upper()
        existing = conn.execute(
            "SELECT 1 FROM cart_items WHERE user_id = ? AND dish_id = ?",
            (user["id"], norm_id),
        ).fetchone()
        if not existing:
            conn.rollback()
            raise GuardrailViolation("CART_ITEM_NOT_FOUND", f"Dish '{norm_id}' is not in your cart.", 404)

        if quantity == 0:
            conn.execute("DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], norm_id))
            remaining = conn.execute("SELECT COUNT(*) FROM cart_items WHERE user_id = ?", (user["id"],)).fetchone()[0]
            if remaining == 0:
                conn.execute("DELETE FROM carts WHERE user_id = ?", (user["id"],))
        else:
            conn.execute(
                "UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?",
                (quantity, user["id"], norm_id),
            )
        _invalidate_unused_confirmations(conn, user["id"])
        conn.commit()
        return _build_cart_view(conn, user)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def clear_cart(user: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
        conn.execute("DELETE FROM carts WHERE user_id = ?", (user["id"],))
        _invalidate_unused_confirmations(conn, user["id"])
        conn.commit()
        return _build_cart_view(conn, user)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def view_cart(user: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        return _build_cart_view(conn, user)
    finally:
        conn.close()


def _revalidate_cart_items(conn: sqlite3.Connection, user: dict[str, Any], cart: dict[str, Any]) -> None:
    if not cart["items"] or not cart["restaurant"]:
        raise GuardrailViolation("EMPTY_CART", "Your cart is empty.", 400)

    rest_row = conn.execute("SELECT * FROM restaurants WHERE id = ?", (cart["restaurant"]["id"],)).fetchone()
    if not rest_row:
        raise GuardrailViolation("RESTAURANT_NOT_FOUND", "Restaurant no longer exists.", 404)
    check_restaurant_open(dict(rest_row))

    for item in cart["items"]:
        dish_row = conn.execute("SELECT * FROM dishes WHERE id = ?", (item["dish_id"],)).fetchone()
        if not dish_row:
            raise GuardrailViolation("DISH_NOT_FOUND", f"Dish '{item['dish_id']}' no longer exists.", 404)
        if int(item["unit_price"]) != int(dish_row["price"]):
            raise GuardrailViolation(
                "PRICE_CHANGED",
                f"Price for '{dish_row['name']}' changed from ₹{item['unit_price']} to ₹{dish_row['price']}. Please update your cart and preview again.",
                409,
            )
        dish_data = _row_to_dish(dish_row, user)
        check_diet(user["diet"], dish_data)
        check_allergens(user["allergens"], dish_data)


def preview_order(user: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cart = _build_cart_view(conn, user)
        _revalidate_cart_items(conn, user, cart)

        confirmation_id = f"cfm_{secrets.token_urlsafe(18)}"
        expires_at = expires_at_iso(minutes=config.CONFIRMATION_TTL_MINUTES)
        snapshot = _canonical_cart_snapshot(cart["items"])
        needs_reconfirm = requires_high_value_reconfirm(cart["total_amount"])

        conn.execute(
            """
            INSERT INTO order_confirmations
                (confirmation_id, user_id, restaurant_id, delivery_address, cart_snapshot_json, total_amount, requires_reconfirm, expires_at, used_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (
                confirmation_id,
                user["id"],
                cart["restaurant"]["id"],
                user["address"],
                snapshot,
                int(cart["total_amount"]),
                1 if needs_reconfirm else 0,
                expires_at,
                utc_now_iso(),
            ),
        )
        conn.commit()
        return {
            "confirmation_id": confirmation_id,
            "expires_at": expires_at,
            "requires_reconfirm": needs_reconfirm,
            "high_value_threshold": config.HIGH_VALUE_RECONFIRM_THRESHOLD,
            "delivery_address": user["address"],
            "cart": cart,
            "message": (
                f"Order total is ₹{cart['total_amount']} (> ₹{config.HIGH_VALUE_RECONFIRM_THRESHOLD}). Please confirm again before placing."
                if needs_reconfirm
                else "Review your cart and confirm to place the order."
            ),
        }
    finally:
        conn.close()


def place_order(
    user: dict[str, Any],
    confirmation_id: str,
    *,
    reconfirmed: bool = False,
) -> dict[str, Any]:
    if not confirmation_id or not confirmation_id.strip():
        raise GuardrailViolation(
            "MISSING_CONFIRMATION",
            "A valid confirmation_id from preview_order is required before placing an order.",
            400,
        )

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conf = conn.execute(
            "SELECT * FROM order_confirmations WHERE confirmation_id = ? AND user_id = ?",
            (confirmation_id.strip(), user["id"]),
        ).fetchone()
        if not conf:
            conn.rollback()
            raise GuardrailViolation(
                "INVALID_CONFIRMATION",
                "Invalid confirmation_id for this user. Call preview_order first.",
                400,
            )
        if conf["used_at"] is not None:
            conn.rollback()
            raise GuardrailViolation(
                "CONFIRMATION_ALREADY_USED",
                "This confirmation_id has already been used. Call preview_order again.",
                409,
            )
        if datetime.fromisoformat(conf["expires_at"]) <= utc_now():
            conn.rollback()
            raise GuardrailViolation(
                "CONFIRMATION_EXPIRED",
                "This confirmation_id has expired. Call preview_order again.",
                409,
            )

        cart = _build_cart_view(conn, user)
        try:
            _revalidate_cart_items(conn, user, cart)
        except GuardrailViolation:
            conn.rollback()
            raise

        if user["address"] != conf["delivery_address"]:
            conn.rollback()
            raise GuardrailViolation(
                "ADDRESS_MODIFIED",
                "Your delivery address changed after preview_order. Call preview_order again.",
                409,
            )

        current_snapshot = _canonical_cart_snapshot(cart["items"])
        if (
            current_snapshot != conf["cart_snapshot_json"]
            or cart["restaurant"]["id"] != conf["restaurant_id"]
            or int(cart["total_amount"]) != int(conf["total_amount"])
        ):
            conn.rollback()
            raise GuardrailViolation(
                "CART_MODIFIED",
                "Your cart changed after preview_order. Call preview_order again for a fresh confirmation_id.",
                409,
            )

        must_reconfirm = bool(conf["requires_reconfirm"]) or requires_high_value_reconfirm(cart["total_amount"])
        if must_reconfirm and not reconfirmed:
            conn.rollback()
            raise GuardrailViolation(
                "RECONFIRMATION_REQUIRED",
                f"Order total ₹{cart['total_amount']} exceeds ₹{config.HIGH_VALUE_RECONFIRM_THRESHOLD}. Explicit re-confirmation (reconfirmed=True) is required.",
                409,
            )

        now = utc_now_iso()
        cursor = conn.execute(
            "UPDATE order_confirmations SET used_at = ? WHERE confirmation_id = ? AND user_id = ? AND used_at IS NULL",
            (now, conf["confirmation_id"], user["id"]),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            raise GuardrailViolation("CONFIRMATION_ALREADY_USED", "Confirmation already consumed.", 409)

        order_id = f"ORD_{secrets.token_hex(6).upper()}"
        conn.execute(
            """
            INSERT INTO orders
                (id, user_id, restaurant_id, status, total_amount, delivery_address, eta_minutes, confirmation_id, created_at, updated_at)
            VALUES (?, ?, ?, 'PLACED', ?, ?, ?, ?, ?, ?)
            """,
            (
                order_id,
                user["id"],
                cart["restaurant"]["id"],
                int(cart["total_amount"]),
                user["address"],
                int(cart["eta_minutes"]),
                conf["confirmation_id"],
                now,
                now,
            ),
        )
        conn.executemany(
            """
            INSERT INTO order_items (order_id, dish_id, dish_name, quantity, unit_price)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (order_id, i["dish_id"], i["name"], int(i["quantity"]), int(i["unit_price"]))
                for i in cart["items"]
            ],
        )
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
        conn.execute("DELETE FROM carts WHERE user_id = ?", (user["id"],))
        conn.commit()
        return _fetch_order_detail(conn, user["id"], order_id)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def _compute_live_status(created_at_iso: str, current_status: str) -> str:
    if current_status in {"CANCELLED", "DELIVERED"}:
        return current_status
    elapsed = max(0.0, (utc_now() - datetime.fromisoformat(created_at_iso)).total_seconds())
    derived = "PLACED"
    for threshold, stage in ORDER_STAGES:
        if elapsed >= threshold:
            derived = stage
    return derived


def _fetch_order_detail(conn: sqlite3.Connection, user_id: str, order_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT o.*, r.name AS restaurant_name, r.city AS restaurant_city
        FROM orders o
        JOIN restaurants r ON r.id = o.restaurant_id
        WHERE o.id = ? AND o.user_id = ?
        """,
        (order_id.strip().upper(), user_id),
    ).fetchone()
    if not row:
        raise GuardrailViolation("ORDER_NOT_FOUND", f"Order '{order_id}' not found.", 404)

    live_status = _compute_live_status(row["created_at"], row["status"])
    updated_at = row["updated_at"]
    if live_status != row["status"]:
        updated_at = utc_now_iso()
        conn.execute(
            "UPDATE orders SET status = ?, updated_at = ? WHERE id = ?",
            (live_status, updated_at, row["id"]),
        )
        conn.commit()

    items = conn.execute(
        "SELECT dish_id, dish_name, quantity, unit_price FROM order_items WHERE order_id = ? ORDER BY id ASC",
        (row["id"],),
    ).fetchall()

    return {
        "order_id": row["id"],
        "restaurant_id": row["restaurant_id"],
        "restaurant_name": row["restaurant_name"],
        "restaurant_city": row["restaurant_city"],
        "status": live_status,
        "total_amount": int(row["total_amount"]),
        "delivery_address": row["delivery_address"],
        "eta_minutes": int(row["eta_minutes"]),
        "created_at": row["created_at"],
        "updated_at": updated_at,
        "items": [
            {
                "dish_id": i["dish_id"],
                "name": i["dish_name"],
                "quantity": int(i["quantity"]),
                "unit_price": int(i["unit_price"]),
                "line_total": int(i["quantity"]) * int(i["unit_price"]),
            }
            for i in items
        ],
    }


def track_order(user: dict[str, Any], order_id: str) -> dict[str, Any]:
    conn = get_connection()
    try:
        return _fetch_order_detail(conn, user["id"], order_id)
    finally:
        conn.close()


def list_orders(user: dict[str, Any]) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id FROM orders WHERE user_id = ? ORDER BY created_at DESC",
            (user["id"],),
        ).fetchall()
        return [_fetch_order_detail(conn, user["id"], r["id"]) for r in rows]
    finally:
        conn.close()


def get_user_preferences(user: dict[str, Any]) -> dict[str, Any]:
    """Summarize past non-cancelled orders for G2 preference memory ('your usual?')."""
    conn = get_connection()
    try:
        rest_rows = conn.execute(
            """
            SELECT o.restaurant_id, r.name AS restaurant_name, COUNT(*) AS order_count,
                   ROUND(AVG(o.total_amount)) AS avg_spend
            FROM orders o
            JOIN restaurants r ON r.id = o.restaurant_id
            WHERE o.user_id = ? AND o.status != 'CANCELLED'
            GROUP BY o.restaurant_id, r.name
            ORDER BY order_count DESC, MAX(o.created_at) DESC
            LIMIT 3
            """,
            (user["id"],),
        ).fetchall()

        dish_rows = conn.execute(
            """
            SELECT oi.dish_id, oi.dish_name, SUM(oi.quantity) AS total_qty
            FROM order_items oi
            JOIN orders o ON o.id = oi.order_id
            WHERE o.user_id = ? AND o.status != 'CANCELLED'
            GROUP BY oi.dish_id, oi.dish_name
            ORDER BY total_qty DESC
            LIMIT 5
            """,
            (user["id"],),
        ).fetchall()

        total_orders = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE user_id = ? AND status != 'CANCELLED'",
            (user["id"],),
        ).fetchone()[0]

        return {
            "total_completed_orders": int(total_orders),
            "favorite_restaurants": [
                {
                    "restaurant_id": r["restaurant_id"],
                    "name": r["restaurant_name"],
                    "order_count": int(r["order_count"]),
                    "avg_spend": int(r["avg_spend"]),
                }
                for r in rest_rows
            ],
            "favorite_dishes": [
                {
                    "dish_id": d["dish_id"],
                    "name": d["dish_name"],
                    "total_qty": int(d["total_qty"]),
                }
                for d in dish_rows
            ],
        }
    finally:
        conn.close()


def cancel_order(user: dict[str, Any], order_id: str) -> dict[str, Any]:
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT id, status, created_at FROM orders WHERE id = ? AND user_id = ?",
            (order_id.strip().upper(), user["id"]),
        ).fetchone()
        if not row:
            conn.rollback()
            raise GuardrailViolation("ORDER_NOT_FOUND", f"Order '{order_id}' not found.", 404)

        live_status = _compute_live_status(row["created_at"], row["status"])
        if live_status == "CANCELLED":
            conn.rollback()
            raise GuardrailViolation("ALREADY_CANCELLED", "This order is already cancelled.", 409)
        if live_status not in CANCELLABLE_STATUSES:
            conn.rollback()
            raise GuardrailViolation(
                "CANNOT_CANCEL",
                f"Cannot cancel order once status is '{live_status}'.",
                409,
            )

        cursor = conn.execute(
            """
            UPDATE orders
            SET status = 'CANCELLED', updated_at = ?
            WHERE id = ? AND user_id = ? AND status IN ('PLACED', 'ACCEPTED', 'PREPARING')
            """,
            (utc_now_iso(), row["id"], user["id"]),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            raise GuardrailViolation("CANNOT_CANCEL", "Order status changed; cancellation rejected.", 409)
        conn.commit()
        return _fetch_order_detail(conn, user["id"], row["id"])
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
