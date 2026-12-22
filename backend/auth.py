from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend import config
from backend.db import get_connection
from backend.schemas import UserProfileResponse
from backend.security import (
    expires_at_iso,
    generate_bearer_token,
    hash_password,
    hash_token,
    utc_now,
    utc_now_iso,
    verify_password,
)

bearer_scheme = HTTPBearer(auto_error=False)


def _row_to_profile(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "city": row["city"],
        "address": row["address"],
        "lat": float(row["lat"]),
        "lng": float(row["lng"]),
        "diet": row["diet"],
        "allergens": json.loads(row["allergens_json"]),
        "budget": int(row["budget"]),
    }


def _resolve_city_coords(city: str) -> tuple[str, float, float]:
    for known_city, coords in config.CITY_CENTERS.items():
        if known_city.lower() == city.strip().lower():
            return known_city, coords[0], coords[1]
    return "Bengaluru", config.CITY_CENTERS["Bengaluru"][0], config.CITY_CENTERS["Bengaluru"][1]


def issue_token(conn: sqlite3.Connection, user_id: str) -> str:
    raw_token, token_hash = generate_bearer_token()
    conn.execute(
        """
        INSERT INTO tokens (token_hash, user_id, expires_at, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (token_hash, user_id, expires_at_iso(hours=config.TOKEN_TTL_HOURS), utc_now_iso()),
    )
    return raw_token


def create_user(
    *,
    email: str,
    password: str,
    name: str,
    city: str,
    address: str | None,
    diet: str,
    allergens: list[str],
    budget: int,
    is_eval_user: bool = False,
) -> tuple[str, UserProfileResponse]:
    resolved_city, lat, lng = _resolve_city_coords(city)
    user_id = f"{'eval' if is_eval_user else 'usr'}_{secrets.token_hex(8)}"
    resolved_address = (address or "").strip() or f"City Center, {resolved_city}"
    password_hash = "!eval_disabled" if is_eval_user else hash_password(password)

    conn = get_connection()
    try:
        try:
            conn.execute(
                """
                INSERT INTO users
                    (id, email, name, password_hash, city, address, lat, lng, diet, allergens_json, budget, is_eval_user, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    email.strip().lower(),
                    name.strip(),
                    password_hash,
                    resolved_city,
                    resolved_address,
                    lat,
                    lng,
                    diet,
                    json.dumps(allergens),
                    budget,
                    1 if is_eval_user else 0,
                    utc_now_iso(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            ) from exc

        token = issue_token(conn, user_id)
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return token, UserProfileResponse(**{k: v for k, v in _row_to_profile(row).items() if k not in {"lat", "lng"}})
    finally:
        conn.close()


def authenticate_user(email: str, password: str) -> tuple[str, UserProfileResponse]:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )
        token = issue_token(conn, row["id"])
        conn.commit()
        return token, UserProfileResponse(**{k: v for k, v in _row_to_profile(row).items() if k not in {"lat", "lng"}})
    finally:
        conn.close()


def get_user_by_token(raw_token: str) -> dict[str, Any] | None:
    if not raw_token:
        return None
    token_hash = hash_token(raw_token.strip())
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT u.*, t.expires_at
            FROM tokens t
            JOIN users u ON u.id = t.user_id
            WHERE t.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if not row:
            return None
        expires_at = datetime.fromisoformat(row["expires_at"])
        if expires_at <= utc_now():
            conn.execute("DELETE FROM tokens WHERE token_hash = ?", (token_hash,))
            conn.commit()
            return None
        return _row_to_profile(row)
    finally:
        conn.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = get_user_by_token(credentials.credentials)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
