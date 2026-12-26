from __future__ import annotations

import asyncio
import json
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any

import anyio
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from backend import agent, commerce, config
from backend.auth import (
    _resolve_city_coords,
    _row_to_profile,
    authenticate_user,
    create_user,
    get_current_user,
)
from backend.db import get_connection, init_db
from backend.guardrails import GuardrailViolation
from backend.mcp_server import mcp, reset_session_manager
from backend.schemas import (
    AddToCartRequest,
    AuthResponse,
    ChatRequest,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    PlaceOrderRequest,
    ProfileUpdateRequest,
    SignupRequest,
    UpdateCartItemRequest,
    UserProfileResponse,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    _mcp_router.mcp_app = reset_session_manager()
    async with mcp.session_manager.run():
        yield


api_app = FastAPI(
    title="Twiggy Genie API",
    version="0.1.0",
    description="Food ordering Commerce API and MCP server for India AI Open Round 2.",
    lifespan=lifespan,
)


# Lightweight in-memory sliding-window rate limiter to protect LLM quota from scrapers/abuse.
# Generous enough for automated graders running 15+ tasks; strict enough to stop runaway spam.
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def _enforce_rate_limit(key: str, max_requests: int, window_seconds: int = 60) -> None:
    now = time.monotonic()
    bucket = _RATE_BUCKETS[key]
    while bucket and (now - bucket[0]) > window_seconds:
        bucket.popleft()
    if len(bucket) >= max_requests:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please slow down and try again shortly.",
        )
    bucket.append(now)


@api_app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@api_app.exception_handler(GuardrailViolation)
async def guardrail_exception_handler(_request, exc: GuardrailViolation) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.code, "detail": exc.message},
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


@api_app.get("/health")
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


@api_app.post("/api/eval/token", response_model=EvalTokenResponse)
def create_eval_token(payload: EvalTokenRequest, request: Request) -> EvalTokenResponse:
    """Create a fresh isolated user matching the grader profile and return a Bearer token."""
    client_ip = request.client.host if request.client else "unknown"
    _enforce_rate_limit(f"eval_token:{client_ip}", max_requests=60, window_seconds=60)
    suffix = secrets.token_hex(6)
    resolved_city, _lat, _lng = _resolve_city_coords(payload.city)
    token, _user = create_user(
        email=f"eval_{suffix}@eval.twiggy.local",
        password="",
        name=f"Eval User {suffix}",
        city=resolved_city,
        address=f"Eval Address, {resolved_city}",
        diet=payload.diet,
        allergens=payload.allergens,
        budget=payload.budget,
        is_eval_user=True,
    )
    return EvalTokenResponse(token=token)


@api_app.post("/api/auth/signup", response_model=AuthResponse, status_code=201)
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


@api_app.post("/api/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest) -> AuthResponse:
    token, user = authenticate_user(payload.email, payload.password)
    return AuthResponse(token=token, user=user)


@api_app.get("/api/auth/me", response_model=UserProfileResponse)
def get_me(current_user: dict[str, Any] = Depends(get_current_user)) -> UserProfileResponse:
    return _public_profile(current_user)


@api_app.patch("/api/auth/me", response_model=UserProfileResponse)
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
        # Invalidate unused confirmations when delivery/diet/allergen context changes
        if any(k in updates for k in ("address", "city", "diet", "allergens_json")):
            conn.execute(
                "DELETE FROM order_confirmations WHERE user_id = ? AND used_at IS NULL",
                (current_user["id"],),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (current_user["id"],)).fetchone()
        return _public_profile(_row_to_profile(row))
    finally:
        conn.close()


# --- Commerce API (M2 + M5 code-enforced guardrails) ---


@api_app.get("/api/restaurants")
def api_search_restaurants(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    q: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_price_band: int | None = Query(default=None, ge=1, le=4),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=180),
    only_open: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=120),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    results = commerce.search_restaurants(
        current_user,
        city=city,
        cuisine=cuisine,
        query=q,
        veg_only=veg_only,
        min_rating=min_rating,
        max_price_band=max_price_band,
        max_eta_minutes=max_eta_minutes,
        only_open=only_open,
        limit=limit,
    )
    return {"restaurants": results, "count": len(results)}


@api_app.get("/api/restaurants/{restaurant_id}/menu")
def api_get_menu(
    restaurant_id: str,
    only_safe: bool = Query(default=False),
    max_price: int | None = Query(default=None, ge=1),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return commerce.get_menu(
        current_user,
        restaurant_id,
        only_safe=only_safe,
        max_price=max_price,
        max_spice=max_spice,
        min_spice=min_spice,
    )


@api_app.get("/api/cart")
def api_view_cart(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return commerce.view_cart(current_user)


@api_app.post("/api/cart/items")
def api_add_to_cart(
    payload: AddToCartRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return commerce.add_to_cart(
        current_user,
        payload.dish_id,
        payload.quantity,
        replace_cart=payload.replace_cart,
    )


@api_app.patch("/api/cart/items/{dish_id}")
def api_update_cart_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return commerce.update_cart_item(current_user, dish_id, payload.quantity)


@api_app.delete("/api/cart")
def api_clear_cart(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return commerce.clear_cart(current_user)


@api_app.post("/api/orders/preview")
def api_preview_order(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return commerce.preview_order(current_user)


@api_app.post("/api/orders", status_code=201)
def api_place_order(
    payload: PlaceOrderRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return commerce.place_order(
        current_user,
        payload.confirmation_id,
        reconfirmed=payload.reconfirmed,
    )


@api_app.get("/api/orders")
def api_list_orders(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    orders = commerce.list_orders(current_user)
    return {"orders": orders, "count": len(orders)}


@api_app.get("/api/orders/usual")
def api_user_preferences(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """G2 Bonus: Return past-order preference memory ('your usual?')."""
    return commerce.get_user_preferences(current_user)


@api_app.get("/api/orders/{order_id}/events")
async def api_order_events(
    order_id: str,
    request: Request,
    current_user: dict[str, Any] = Depends(get_current_user),
    max_events: int = Query(default=1, ge=1, le=20),
    poll_seconds: float = Query(default=3.0, ge=0.1, le=15.0),
) -> StreamingResponse:
    """G3 Bonus: Stream live order lifecycle updates over Server-Sent Events (SSE)."""
    # Verify ownership & existence off the event loop (returns clean 404 before opening stream)
    initial = await anyio.to_thread.run_sync(commerce.track_order, current_user, order_id)

    async def event_generator():
        last_status = None
        for idx in range(max_events):
            if await request.is_disconnected():
                break
            try:
                current = (
                    initial
                    if idx == 0
                    else await anyio.to_thread.run_sync(commerce.track_order, current_user, order_id)
                )
            except GuardrailViolation as exc:
                err_payload = {"error": exc.code, "detail": exc.message}
                yield f"event: error\ndata: {json.dumps(err_payload)}\n\n"
                break
            if current["status"] != last_status or idx == 0:
                last_status = current["status"]
                yield f"event: order_status\ndata: {json.dumps(current)}\n\n"
            if current["status"] in ("DELIVERED", "CANCELLED"):
                break
            if idx + 1 < max_events:
                await asyncio.sleep(poll_seconds)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@api_app.get("/api/orders/{order_id}")
def api_track_order(
    order_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return commerce.track_order(current_user, order_id)


@api_app.post("/api/orders/{order_id}/cancel")
def api_cancel_order(
    order_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return commerce.cancel_order(current_user, order_id)


# --- Genie Agent Chat (M4) ---


@api_app.post("/api/chat")
def api_chat(
    payload: ChatRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    _enforce_rate_limit(f"chat:{current_user['id']}", max_requests=20, window_seconds=60)
    return agent.run_agent_turn(current_user, payload.message)


@api_app.delete("/api/chat/session")
def api_reset_chat_session(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    agent.reset_session(current_user["id"])
    return {"status": "reset"}


class _MCPPathRouter:
    """Route /mcp and /mcp/ straight to mcp_asgi_app with zero 307 redirects."""

    def __init__(self, fastapi_app: FastAPI, mcp_app: Any) -> None:
        self.fastapi_app = fastapi_app
        self.mcp_app = mcp_app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope.get("path") in ("/mcp", "/mcp/"):
            rewritten = dict(scope)
            rewritten["path"] = "/"
            rewritten["raw_path"] = b"/"
            await self.mcp_app(rewritten, receive, send)
            return
        await self.fastapi_app(scope, receive, send)


_mcp_router = _MCPPathRouter(api_app, None)

# Outer CORSMiddleware covers BOTH FastAPI REST routes AND /mcp Streamable HTTP.
# `app` itself is the full ASGI entrypoint so standard `uvicorn backend.main:app` serves both.
app = CORSMiddleware(
    _mcp_router,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Mcp-Session-Id", "MCP-Protocol-Version"],
    expose_headers=["Mcp-Session-Id"],
)
asgi_app = app
