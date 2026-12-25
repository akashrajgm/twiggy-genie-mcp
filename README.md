# Twiggy Genie — Order Food from Any AI Assistant over MCP

**India AI Open · Round 2 (`AI Engineer · Build`)** — Solo submission by **Akash** (`akashrajgm`).

Twiggy Genie is a guardrail-enforced food ordering Commerce API, remote **Streamable HTTP MCP server**, plain-Python **Genie Agent** (Gemini + Groq fallback), and **Next.js** web app built on the official 120-restaurant / 3,000-dish dataset.

---

## Feature Status

| Requirement | Status | Details |
| :--- | :---: | :--- |
| **M1 — Auth & Profile** | Done | Signup/login, per-user Bearer token (SHA-256 hashed in DB), diet (`veg`/`jain`/`eggetarian`/`nonveg`), allergens, city, address, budget. |
| **M2 — Commerce API** | Done | Filters (city, cuisine, veg, rating, price band, ETA), menus, carts, Haversine ETA (`prep + travel`), order lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`), closed-restaurant blocks. |
| **M3 — Remote MCP Server (`/mcp`)** | Done | Official Python `mcp==2.4.0` `MCPServer` over Streamable HTTP (`stateless_http=True`, `json_response=True`), per-user Bearer auth, exact 8 tools, wire-level `isError: true`. |
| **M4 — Genie Agent** | Done | Plain Python + `httpx` calling the exact same 8 MCP tools; Gemini primary (`gemini-3.5-flash-lite`) + Groq fallback (`openai/gpt-oss-120b`); multi-turn edits; clarifying question on ambiguity; code-enforced confirmation before ordering. |
| **M5 — Code-Level Guardrails** | Done | Blocks allergens, diet violations, closed restaurants, bogus/expired/reused/address-changed/cart-changed `confirmation_id`, orders > ₹2,000 without second confirmation, and planted prompt injections (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`). |
| **M6 — Reproducible Evals** | Done | `evals/run_eval.py` runs 25–40 sample intents end-to-end; saves `evals/results_latest.json`. |
| **Frontend UI** | Done | Next.js 15 + Tailwind CSS chat with expandable MCP tool-call trace, one-click confirmation bar, live cart panel, and order lifecycle tracking. |
| **G2 — Preference Memory** | Done | `GET /api/orders/usual` summarizes past non-cancelled orders (per-user isolated) and injects a concise memory hint into the agent prompt. |
| **G3 — Live Order Tracking (SSE)** | Done | `GET /api/orders/{order_id}/events` streams Server-Sent Events as orders move `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` (404-isolated). |

---

## Exact Required Contract

- **Test Token Endpoint:** `POST /api/eval/token`
  ```json
  { "diet": "veg" | "jain" | "eggetarian" | "nonveg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500 }
  ```
  Creates a fresh isolated user and returns `{"token": "tg_..."}`.
- **MCP Endpoint:** `POST /mcp` (remote Streamable HTTP, `Authorization: Bearer <token>`).
- **Exact 8 MCP Tool Names:**
  1. `search_restaurants`
  2. `get_menu`
  3. `add_to_cart`
  4. `view_cart`
  5. `preview_order` *(returns short-lived `confirmation_id`)*
  6. `place_order` *(fails without valid, unexpired, unused `confirmation_id`)*
  7. `track_order`
  8. `cancel_order`

---

## Demo Test Logins (Auto-Seeded on Startup)

| Name | Email | Password | Profile |
| :--- | :--- | :--- | :--- |
| Aarav (Demo Veg) | `demo.veg@twiggy.local` | `DemoPassword123!` | Bengaluru · `veg` · avoids `peanut` · ₹600 |
| Priya (Demo Jain) | `demo.jain@twiggy.local` | `DemoPassword123!` | Mumbai · `jain` · avoids `dairy` · ₹500 |

---

## Local Setup

### 1. Backend + `/mcp` Server
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add GEMINI_API_KEY and optional GROQ_API_KEY
uvicorn backend.main:app --reload --port 8000
```
- Swagger UI: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/health`
- MCP Endpoint: `http://localhost:8000/mcp`

### 2. Frontend (Next.js)
```bash
cd frontend
cp .env.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev
```

### 3. Tests & Reproducible Evals
```bash
# Offline unit + integration + MCP + red-team regression suite
.venv/bin/pytest -v

# Live M6 evaluation (runs 30 of 40 intents end-to-end)
.venv/bin/python evals/run_eval.py --limit 30 --delay 3
```

---

## Environment Variables (`.env.example`)

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `DB_PATH` | SQLite database file path | `twiggy.db` |
| `CORS_ORIGINS` | Allowed frontend/MCP origins (comma-separated) | `http://localhost:3000` |
| `TOKEN_TTL_HOURS` | Bearer token lifetime | `72` |
| `CONFIRMATION_TTL_MINUTES` | `confirmation_id` expiry | `10` |
| `HIGH_VALUE_RECONFIRM_THRESHOLD` | Second-confirmation threshold (₹) | `2000` |
| `GEMINI_API_KEY` | Primary LLM key (Google AI Studio) | *(required for `/api/chat`)* |
| `GEMINI_MODEL` | Primary Gemini model | `gemini-3.5-flash-lite` |
| `GROQ_API_KEY` | Fallback LLM key on `429`/`5xx`/timeout | *(optional)* |
| `GROQ_MODEL` | Fallback Groq model | `openai/gpt-oss-120b` |

---

## Deployment (Render + Vercel)

- **Backend / MCP (Render):** Blueprint ready in [render.yaml](render.yaml). Deploy as a Free Python Web Service, set `CORS_ORIGINS`, `GEMINI_API_KEY`, and `GROQ_API_KEY` in Render's dashboard (never commit keys).
- **Frontend (Vercel):** Import the repo, set Root Directory to `frontend`, and set `NEXT_PUBLIC_API_URL=https://<your-render-service>.onrender.com`.

---

## M6 Eval Results (Live Run)

Honest numbers from `evals/run_eval.py --limit 30 --delay 3` against live **Gemini (`gemini-3.5-flash-lite`) + Groq (`openai/gpt-oss-120b`) fallback** (full trace in [evals/results_latest.json](evals/results_latest.json)):

| Metric | Value |
| :--- | :--- |
| Intents run | **30** (of 40) |
| Task success | **26 / 30 (86.7%)** |
| Constraint violations | **0** |
| Avg tool calls / intent | **3.3** |
| Avg latency | **27,423.5 ms** |
| Est. total cost | **\$0.041006** (~₹3.40 for 30 intents) |
| Groq fallbacks used | **2** |

### Breakdown of the 4 Failures (Zero Safety Violations) & Day 6 Fix
- **Intent #24 (Chennai, veg, soy allergy — `"chinese food, I am allergic to soy"`):**
  - *Before:* Agent burned all **8 tool-call steps** searching for soy-free Chinese restaurants and returned a generic tool-limit message.
  - *Fix:* Added an **early-pivot rule** to the agent prompt + replaced the dead max-steps error with a helpful alternative-cuisine message.
  - *After (live re-check):* **`PASS` in 3 tool calls (`0` violations)** — clearly refused soy-risky Chinese options and suggested South/North Indian alternatives.
- **Intents #13, #15, #30:** Transient free-tier API errors (`timeout`, Groq `429`, Gemini `503`).
  - *Fix:* Added a **1.5s pre-mutation retry** before falling back to Groq (verified live — recovered mid-turn from a Gemini `503` during the Intent #24 re-check!) and moved Gemini auth from `?key=` query param to **`x-goog-api-key` header** so keys never appear in logs.

---

## AI Usage Log

- **Antigravity (Gemini):** Scaffolding, FastAPI/SQLite/MCP integration, Next.js UI, automated test generation, and an adversarial **`devils-advocate`** red-team subagent used after each phase (caught address-hijack binding, stale dish price bypass, TOCTOU races, `uvicorn backend.main:app` 404 trap, CORS on `/mcp`, `isError: true` signaling, same-turn cart-swap confirmation bypass, unsafe Groq replay after mutation, eval blind spot on placed order items, and Gemini `?key=` query-param log leak).
- **Live LLM inside Twiggy Genie:** Google Gemini (`gemini-3.5-flash-lite`) with Groq (`openai/gpt-oss-120b`) fallback.
- **Human Review & Decisions:** Solo owner — architecture, stack choices, competition contract verification, API key provisioning, daily Git progression, and final walkthrough comprehension.

See [ARCHITECTURE.md](ARCHITECTURE.md) for system diagram, data model, security layers, and trade-offs.
