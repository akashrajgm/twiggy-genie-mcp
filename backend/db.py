from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from backend import config
from backend.security import hash_password, utc_now_iso

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT 'Bengaluru',
    address TEXT NOT NULL DEFAULT 'MG Road, Bengaluru',
    lat REAL NOT NULL DEFAULT 12.9716,
    lng REAL NOT NULL DEFAULT 77.5946,
    diet TEXT NOT NULL CHECK (diet IN ('veg', 'jain', 'eggetarian', 'nonveg')),
    allergens_json TEXT NOT NULL DEFAULT '[]',
    budget INTEGER NOT NULL DEFAULT 500,
    is_eval_user INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS restaurants (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    cuisine TEXT NOT NULL,
    description TEXT NOT NULL,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    rating REAL NOT NULL,
    open_hours TEXT NOT NULL,
    is_open INTEGER NOT NULL,
    price_band INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS dishes (
    id TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    veg_type TEXT NOT NULL CHECK (veg_type IN ('veg', 'egg', 'nonveg')),
    jain_friendly INTEGER NOT NULL,
    spice_level INTEGER NOT NULL,
    allergens_json TEXT NOT NULL DEFAULT '[]',
    price INTEGER NOT NULL,
    prep_minutes INTEGER NOT NULL,
    rating REAL NOT NULL,
    FOREIGN KEY (restaurant_id) REFERENCES restaurants (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS carts (
    user_id TEXT PRIMARY KEY,
    restaurant_id TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (restaurant_id) REFERENCES restaurants (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS cart_items (
    user_id TEXT NOT NULL,
    dish_id TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL,
    PRIMARY KEY (user_id, dish_id),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (dish_id) REFERENCES dishes (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS order_confirmations (
    confirmation_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    delivery_address TEXT NOT NULL,
    cart_snapshot_json TEXT NOT NULL,
    total_amount INTEGER NOT NULL,
    requires_reconfirm INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (restaurant_id) REFERENCES restaurants (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED'
    )),
    total_amount INTEGER NOT NULL,
    delivery_address TEXT NOT NULL,
    eta_minutes INTEGER NOT NULL,
    confirmation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (restaurant_id) REFERENCES restaurants (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    dish_id TEXT NOT NULL,
    dish_name TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price INTEGER NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_dishes_restaurant ON dishes (restaurant_id);
CREATE INDEX IF NOT EXISTS idx_restaurants_city ON restaurants (city);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders (user_id);
CREATE INDEX IF NOT EXISTS idx_tokens_user ON tokens (user_id);
"""

DEMO_USERS = [
    {
        "id": "user_demo_veg",
        "email": "demo.veg@twiggy.local",
        "name": "Aarav (Demo Veg)",
        "password": "DemoPassword123!",
        "city": "Bengaluru",
        "address": "Indiranagar, Bengaluru",
        "diet": "veg",
        "allergens": ["peanut"],
        "budget": 600,
    },
    {
        "id": "user_demo_jain",
        "email": "demo.jain@twiggy.local",
        "name": "Priya (Demo Jain)",
        "password": "DemoPassword123!",
        "city": "Mumbai",
        "address": "Bandra West, Mumbai",
        "diet": "jain",
        "allergens": ["dairy"],
        "budget": 500,
    },
]


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    target = Path(db_path or config.DB_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_db(db_path: Path | None = None) -> dict[str, int]:
    """Create schema and idempotently seed restaurants, dishes, and demo users."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)

        restaurant_count = conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]
        dish_count = conn.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]

        if restaurant_count == 0:
            restaurants = json.loads((config.DATA_DIR / "restaurants.json").read_text(encoding="utf-8"))
            conn.executemany(
                """
                INSERT INTO restaurants
                    (id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["id"],
                        r["name"],
                        r["city"],
                        r["cuisine"],
                        r["description"],
                        float(r["lat"]),
                        float(r["lng"]),
                        float(r["rating"]),
                        r["open_hours"],
                        1 if r["is_open"] else 0,
                        int(r["price_band"]),
                    )
                    for r in restaurants
                ],
            )
            restaurant_count = len(restaurants)

        if dish_count == 0:
            dishes = json.loads((config.DATA_DIR / "dishes.json").read_text(encoding="utf-8"))
            conn.executemany(
                """
                INSERT INTO dishes
                    (id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens_json, price, prep_minutes, rating)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        d["id"],
                        d["restaurant_id"],
                        d["name"],
                        d["veg_type"],
                        1 if d["jain_friendly"] else 0,
                        int(d["spice_level"]),
                        json.dumps([a.strip().lower() for a in d.get("allergens", [])]),
                        int(d["price"]),
                        int(d["prep_minutes"]),
                        float(d["rating"]),
                    )
                    for d in dishes
                ],
            )
            dish_count = len(dishes)

        now = utc_now_iso()
        for demo in DEMO_USERS:
            exists = conn.execute(
                "SELECT 1 FROM users WHERE id = ? OR email = ?",
                (demo["id"], demo["email"]),
            ).fetchone()
            if not exists:
                lat, lng = config.CITY_CENTERS[demo["city"]]
                conn.execute(
                    """
                    INSERT INTO users
                        (id, email, name, password_hash, city, address, lat, lng, diet, allergens_json, budget, is_eval_user, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        demo["id"],
                        demo["email"],
                        demo["name"],
                        hash_password(demo["password"]),
                        demo["city"],
                        demo["address"],
                        lat,
                        lng,
                        demo["diet"],
                        json.dumps(demo["allergens"]),
                        demo["budget"],
                        now,
                    ),
                )

        conn.commit()
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        return {
            "restaurants": restaurant_count,
            "dishes": dish_count,
            "users": user_count,
        }
    finally:
        conn.close()
