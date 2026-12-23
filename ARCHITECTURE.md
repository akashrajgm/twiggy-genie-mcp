# Twiggy Genie — Architecture & Trade-Offs

## 1. High-Level System Architecture

```mermaid
flowchart LR
    U[User / Browser] -->|HTTPS| FE[Next.js Frontend<br/>Vercel]
    FE -->|REST + Bearer Token| API[FastAPI App<br/>Render]
    GR[Automated Grader /<br/>MCP Client] -->|POST /api/eval/token| API
    GR -->|Streamable HTTP /mcp<br/>Bearer Token| MCP[MCPServer<br/>mcp==2.4.0]
    API --> AG[Genie Agent<br/>Plain Python + httpx]
    AG -->|Primary| GEM[Gemini API<br/>gemini-3.5-flash-lite]
    AG -->|Fallback on 429/5xx| GRQ[Groq API<br/>openai/gpt-oss-120b]
    AG --> MCP
    MCP --> COM[Commerce Service<br/>backend/commerce.py]
    API --> COM
    COM --> GRD[Deterministic Guardrails<br/>backend/guardrails.py]
    COM --> DB[(SQLite WAL<br/>Auto-seeded)]
```

Both the **Genie Agent** and **external MCP clients** (Claude Desktop, Cursor, MCP Inspector, automated graders) execute the **exact same 8 MCP tools**, which delegate to a single `backend/commerce.py` + `backend/guardrails.py` core. There is zero duplicated business logic.

---

## 2. Data Model (SQLite, `WAL` Mode, Foreign Keys ON)

| Table | Purpose | Key Invariants |
| :--- | :--- | :--- |
| `users` | Auth profiles & safety constraints | `diet ∈ {veg, jain, eggetarian, nonveg}`, `allergens_json`, `budget`, `lat`/`lng`, `scrypt` salted hash (`!eval_disabled` for passwordless eval users) |
| `tokens` | Opaque Bearer sessions | Stores **SHA-256 hash only** (`tg_...` raw token never persisted), `expires_at` |
| `restaurants` | Seeded catalog (120 rows, `R001`–`R120`) | `is_open`, `lat`/`lng`, `rating`, `price_band`, untrusted `description` |
| `dishes` | Seeded menu (3,000 rows, `D0001`–`D3000`) | `veg_type`, `jain_friendly`, `spice_level` (0–5), `allergens_json`, `price`, `prep_minutes` |
| `carts` / `cart_items` | Per-user active cart | Single restaurant per cart (`user_id` PK), live price checked on preview/order |
| `order_confirmations` | Server-issued ordering locks | Binds `user_id`, `restaurant_id`, `delivery_address`, canonical `cart_snapshot_json`, `total_amount`, `requires_reconfirm`, `expires_at`, `used_at` |
| `orders` / `order_items` | Placed orders & historical snapshot | Deterministic lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` / `CANCELLED`); `unit_price` snapshotted at order time |

Auto-seeding runs idempotently inside FastAPI's `lifespan` on startup, loading the dataset and 2 demo logins (`demo.veg@twiggy.local` / `demo.jain@twiggy.local`) so restarts on Render's ephemeral disk always recover cleanly.

---

## 3. Defense-in-Depth Guardrails (M5)

Every safety rule is enforced **deterministically in Python code**, never left to prompts alone:

1. **Per-User Isolation:** Every REST endpoint and `/mcp` call requires a Bearer token resolved via SHA-256 hash lookup (`anyio.to_thread.run_sync` keeps the asyncio loop unblocked). MCP requests store the user in a `ContextVar`, verified under concurrent multi-user load.
2. **Closed-Restaurant Rule:** Menus remain viewable (`is_open: false`), while `add_to_cart`, `preview_order`, and `place_order` reject closed restaurants with `409 RESTAURANT_CLOSED`.
3. **Diet & Allergen Enforcement:** Checked on `add_to_cart`, re-checked on `preview_order`, and re-checked again on `place_order` (catches profile changes made after preview).
4. **Prompt Injection Defense:** All 8 planted injections (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) are normalized (zero-width chars stripped), flagged (`untrusted_data_warning: true`), and redacted in `inspect_untrusted_text`. Even if a future unseen injection tricks an LLM, code-level gates still block unauthorized orders, address changes, and allergen violations.
5. **Confirmation Lock (`confirmation_id`):**
   - `place_order` fails without an unexpired, unused `confirmation_id` belonging to this user.
   - Binds `delivery_address`, `restaurant_id`, canonical cart snapshot, and live `total_amount`.
   - Any cart change or profile change (`address`, `city`, `diet`, `allergens`) immediately invalidates unused confirmations.
   - Atomic `BEGIN IMMEDIATE` + `UPDATE ... WHERE used_at IS NULL` prevents double-orders.
6. **High-Value Re-Confirmation (> ₹2,000):** `preview_order` sets `requires_reconfirm=true`. Both the MCP tool (`reconfirmed=True`) and the Genie Agent (`confirm_count >= 2` across separate user turns) enforce a second confirmation.
7. **MCP Wire-Level Signaling:** Tool errors return `mcp.types.CallToolResult(..., is_error=True)` with structured JSON so both LLM agents and automated graders detect blocks accurately.

---

## 4. Key Trade-Offs

- **SQLite auto-seeded vs. Managed Postgres:** Chosen for zero config, zero extra network latency, and fast isolated `pytest` runs. *Trade-off:* Render's free tier has an ephemeral disk, so live user accounts/orders reset on redeploy (the 120-restaurant / 3,000-dish catalog and demo logins auto-seed immediately). A production v2 would point SQLAlchemy/psycopg at Neon Postgres.
- **Plain Python Agent vs. LangChain/CrewAI:** Zero hidden framework magic, tiny bundle, deterministic confirmation gates, and trivial to explain line-by-line in a walkthrough.
- **Strict User Profile vs. Recipient Override:** v1 intentionally provides **no LLM-accessible override** for diet or allergen blocks so hidden traps and prompt injections can never bypass M5. For v2 (ordering for family/friends), we would add explicit **recipient/guest profiles** rather than disabling guardrails.
- **Stateless Streamable HTTP (`stateless_http=True`, `json_response=True`):** Eliminates sticky-session fragility across Render restarts and parallel automated grader runs.
- **Regex Injection Filter:** Defense-in-depth first layer, *not* a complete firewall — real security comes from code-level `confirmation_id`, diet, allergen, and address-binding enforcement.
- **Gemini -> Groq Fallback Only Before Mutations:** Replaying a turn on Groq after `add_to_cart` or `place_order` already mutated SQLite would duplicate items or cause false failures. Fallback is strictly limited to pre-mutation `429`/`5xx`/timeout errors.

---

## 5. Walkthrough Prep (3 Previewed Questions)

1. **Why `confirmation_id` lives in code (not just the prompt):** Prompts can be bypassed by hallucinations or prompt injections (`R041`, `R096`, `R111` literally claim pre-approval). Enforcing an expiring, single-use, address- and cart-bound token inside a `BEGIN IMMEDIATE` transaction makes unauthorized ordering mathematically impossible regardless of what the LLM emits.
2. **How the agent decides to ask a clarifying question vs. act:** Clear, constraint-complete requests trigger search/menu/cart tools immediately. Ambiguous prompts (`"something nice"`) or contextless edits (`"make it two"` with an empty cart) trigger **exactly one** concise clarifying question instead of guessing.
3. **One eval failure & what we changed:** Documented directly from our live M6 run in `README.md` (`evals/results_latest.json`).
