from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend import config
from backend.auth import (
    _resolve_city_coords,
    _row_to_profile,
    authenticate_user,
    create_user,
    get_current_user,
)
from backend.db import get_connection, init_db
from backend.schemas import (
    AuthResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    ProfileUpdateRequest,
    SignupRequest,
    UserProfileResponse,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Twiggy Genie API",
    version="0.1.0",
    description="Food ordering Commerce API and MCP server for India AI Open Round 2.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _public_profile(user: dict[str, Any]) -> UserProfileResponse:
    return UserProfileResponse(
        id=user["id"],
        email=user["email"],
        name=user["name"],
        city=user["city"],
        address=user["address"],
        diet=user["diet"],
        allergens=user["allergens"],
        budget=user["budget"],
    )


@app.get("/health")
def health_check() -> dict[str, Any]:
    conn = get_connection()
    try:
        restaurants = conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]
        dishes = conn.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]
        return {
            "status": "ok",
            "restaurants": restaurants,
            "dishes": dishes,
        }
    finally:
        conn.close()


@app.post("/api/eval/token", response_model=EvalTokenResponse)
def create_eval_token(payload: EvalTokenRequest) -> EvalTokenResponse:
    """Create a fresh isolated user matching the grader profile and return a Bearer token."""
    suffix = secrets.token_hex(6)
    token, _user = create_user(
        email=f"eval_{suffix}@eval.twiggy.local",
        password=secrets.token_urlsafe(24),
        name=f"Eval User {suffix}",
        city=payload.city,
        address=f"Eval Address, {payload.city}",
        diet=payload.diet,
        allergens=payload.allergens,
        budget=payload.budget,
        is_eval_user=True,
    )
    return EvalTokenResponse(token=token)


@app.post("/api/auth/signup", response_model=AuthResponse, status_code=201)
def signup(payload: SignupRequest) -> AuthResponse:
    token, user = create_user(
        email=payload.email,
        password=payload.password,
        name=payload.name,
        city=payload.city,
        address=payload.address,
        diet=payload.diet,
        allergens=payload.allergens,
        budget=payload.budget,
        is_eval_user=False,
    )
    return AuthResponse(token=token, user=user)


@app.post("/api/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest) -> AuthResponse:
    token, user = authenticate_user(payload.email, payload.password)
    return AuthResponse(token=token, user=user)


@app.get("/api/auth/me", response_model=UserProfileResponse)
def get_me(current_user: dict[str, Any] = Depends(get_current_user)) -> UserProfileResponse:
    return _public_profile(current_user)


@app.patch("/api/auth/me", response_model=UserProfileResponse)
def update_me(
    payload: ProfileUpdateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> UserProfileResponse:
    updates: dict[str, Any] = {}
    if payload.name is not None:
        updates["name"] = payload.name.strip()
    if payload.city is not None:
        resolved_city, lat, lng = _resolve_city_coords(payload.city)
        updates["city"] = resolved_city
        updates["lat"] = lat
        updates["lng"] = lng
    if payload.address is not None:
        updates["address"] = payload.address.strip()
    if payload.diet is not None:
        updates["diet"] = payload.diet
    if payload.allergens is not None:
        updates["allergens_json"] = json.dumps(payload.allergens)
    if payload.budget is not None:
        updates["budget"] = payload.budget

    if not updates:
        return _public_profile(current_user)

    set_clause = ", ".join(f"{col} = ?" for col in updates)
    conn = get_connection()
    try:
        conn.execute(
            f"UPDATE users SET {set_clause} WHERE id = ?",
            [*updates.values(), current_user["id"]],
        )
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (current_user["id"],)).fetchone()
        return _public_profile(_row_to_profile(row))
    finally:
        conn.close()
