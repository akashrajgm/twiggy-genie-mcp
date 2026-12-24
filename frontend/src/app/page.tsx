"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  LogOut,
  Minus,
  Package,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Trash2,
  Wrench,
  XCircle,
} from "lucide-react";
import { LiveDeliveryTracker } from "@/components/LiveDeliveryTracker";
import { OrderSuccessOverlay } from "@/components/OrderSuccessOverlay";
import { TwiggyLogo } from "@/components/TwiggyLogo";
import {
  api,
  API_BASE,
  ApiError,
  type CartState,
  type DietType,
  type OrderRecord,
  type ToolTraceItem,
  type UserProfile,
} from "@/lib/api";

function makeMsgId(prefix: string): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}-${crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function playOrderChime() {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const notes = [523.25, 659.25, 783.99]; // warm C5 -> E5 -> G5 chord arpeggio
    notes.forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      const start = ctx.currentTime + i * 0.09;
      gain.gain.setValueAtTime(0.001, start);
      gain.gain.exponentialRampToValueAtTime(0.09, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, start + 0.35);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(start);
      osc.stop(start + 0.36);
    });
  } catch {
    // Ignore if browser autoplay policy blocks sound
  }
}

/** Safe React JSX renderer for **bold** and `code` tokens (no dangerouslySetInnerHTML). */
function FormattedText({ text }: { text: string }) {
  const segments = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return (
    <>
      {segments.map((seg, i) => {
        if (seg.startsWith("**") && seg.endsWith("**") && seg.length > 4) {
          return (
            <strong key={i} className="font-semibold">
              {seg.slice(2, -2)}
            </strong>
          );
        }
        if (seg.startsWith("`") && seg.endsWith("`") && seg.length > 2) {
          return (
            <code
              key={i}
              className="rounded bg-zinc-100 px-1 py-0.5 font-mono text-[12px] text-zinc-800"
            >
              {seg.slice(1, -1)}
            </code>
          );
        }
        return <React.Fragment key={i}>{seg}</React.Fragment>;
      })}
    </>
  );
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  provider?: string;
  model?: string;
  fallback_used?: boolean;
  latency_ms?: number;
  estimated_cost_usd?: number;
  tool_calls?: ToolTraceItem[];
}

const STARTER_PROMPTS = [
  "Order something spicy under 300 that arrives in 30 minutes",
  "Something nice",
  "Get me a light Jain lunch",
  "I want prawn curry",
  "Order 10 paneer biryanis for the office",
];

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const ALLERGENS = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"];
const ORDER_STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

const DIET_BADGE: Record<string, string> = {
  veg: "bg-emerald-50 text-emerald-700 border-emerald-200",
  jain: "bg-amber-50 text-amber-700 border-amber-200",
  eggetarian: "bg-yellow-50 text-yellow-700 border-yellow-200",
  nonveg: "bg-rose-50 text-rose-700 border-rose-200",
};

function ToolTrace({ calls }: { calls: ToolTraceItem[] }) {
  const [open, setOpen] = useState(false);
  if (!calls || calls.length === 0) return null;

  const blockedCount = calls.filter((c) => !c.ok).length;

  return (
    <div className="mt-2 rounded-lg border border-zinc-200 bg-zinc-50/80 text-xs">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between px-3 py-1.5 font-medium text-zinc-600 hover:text-zinc-900"
      >
        <span className="flex items-center gap-1.5">
          <Wrench className="h-3.5 w-3.5 text-brand-600" />
          {calls.length} MCP tool {calls.length === 1 ? "call" : "calls"}
          {blockedCount > 0 && (
            <span className="rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
              {blockedCount} blocked
            </span>
          )}
        </span>
        {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
      </button>
      {open && (
        <div className="space-y-1.5 border-t border-zinc-200 px-3 py-2">
          {calls.map((c, idx) => (
            <div
              key={`${c.name}-${idx}`}
              className="rounded border border-zinc-200 bg-white px-2.5 py-1.5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono font-semibold text-zinc-800">{c.name}</span>
                <span className="flex items-center gap-1.5">
                  <span className="text-[10px] text-zinc-400">{c.duration_ms}ms</span>
                  {c.ok ? (
                    <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                      OK
                    </span>
                  ) : (
                    <span className="rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                      {c.error || "BLOCKED"}
                    </span>
                  )}
                </span>
              </div>
              {Object.keys(c.arguments || {}).length > 0 && (
                <pre className="mt-1 overflow-x-auto text-[10px] text-zinc-500">
                  {JSON.stringify(c.arguments)}
                </pre>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function HomePage() {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [authMode, setAuthMode] = useState<"login" | "signup">("login");
  const [authError, setAuthError] = useState<string | null>(null);
  const [authLoading, setAuthLoading] = useState(false);

  // Auth form fields
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [address, setAddress] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [selectedAllergens, setSelectedAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState(500);

  // Full-screen Paytm-style celebration modal on order placement
  const [celebratedOrder, setCelebratedOrder] = useState<OrderRecord | null>(null);

  // Workspace state
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [pendingConfirmId, setPendingConfirmId] = useState<string | null>(null);
  const [pendingReconfirm, setPendingReconfirm] = useState(false);
  const [cart, setCart] = useState<CartState | null>(null);
  const [orders, setOrders] = useState<OrderRecord[]>([]);
  const [rightTab, setRightTab] = useState<"cart" | "orders">("cart");
  const endRef = useRef<HTMLDivElement | null>(null);

  const syncSidePanels = useCallback(async (tok: string) => {
    try {
      const [c, o] = await Promise.all([api.cart(tok), api.orders(tok)]);
      setCart(c);
      setOrders(o.orders);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        localStorage.removeItem("tg_token");
        setToken(null);
        setUser(null);
        setMessages([]);
        setCart(null);
        setOrders([]);
        setPendingConfirmId(null);
        setPendingReconfirm(false);
        setAuthError("Your session expired. Please log in again.");
      }
    }
  }, []);

  // Restore token from localStorage on mount
  useEffect(() => {
    const saved = typeof window !== "undefined" ? localStorage.getItem("tg_token") : null;
    if (!saved) return;
    api
      .me(saved)
      .then((profile) => {
        setToken(saved);
        setUser(profile);
        return syncSidePanels(saved);
      })
      .catch(() => {
        localStorage.removeItem("tg_token");
      });
  }, [syncSidePanels]);

  // Poll active orders every 10s so lifecycle status advances visibly
  useEffect(() => {
    if (!token) return;
    const hasActive = orders.some(
      (o) => !["DELIVERED", "CANCELLED"].includes(o.status)
    );
    if (!hasActive) return;
    const timer = setInterval(() => {
      syncSidePanels(token);
    }, 10000);
    return () => clearInterval(timer);
  }, [token, orders, syncSidePanels]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, chatLoading]);

  const finishAuth = async (tok: string, profile: UserProfile) => {
    localStorage.setItem("tg_token", tok);
    setToken(tok);
    setUser(profile);
    setMessages([
      {
        id: "welcome",
        role: "assistant",
        content: `Hi ${profile.name}! I'm Twiggy Genie. I'll respect your **${profile.diet}** diet${
          profile.allergens.length ? ` and avoid **${profile.allergens.join(", ")}**` : ""
        } in **${profile.city}**. What are you craving today?`,
      },
    ]);
    setPendingConfirmId(null);
    setPendingReconfirm(false);
    await syncSidePanels(tok);
  };

  const handleDemoLogin = async (demoEmail: string) => {
    setAuthError(null);
    setAuthLoading(true);
    try {
      const res = await api.login(demoEmail, "DemoPassword123!");
      await finishAuth(res.token, res.user);
    } catch (e) {
      setAuthError(e instanceof Error ? e.message : "Demo login failed");
    } finally {
      setAuthLoading(false);
    }
  };

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    setAuthLoading(true);
    try {
      const res =
        authMode === "login"
          ? await api.login(email, password)
          : await api.signup({
              email,
              password,
              name,
              city,
              address: address.trim() || undefined,
              diet,
              allergens: selectedAllergens,
              budget,
            });
      await finishAuth(res.token, res.user);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setAuthLoading(false);
    }
  };

  const handleLogout = () => {
    localStorage.removeItem("tg_token");
    setToken(null);
    setUser(null);
    setMessages([]);
    setCart(null);
    setOrders([]);
    setPendingConfirmId(null);
    setPendingReconfirm(false);
  };

  const sendMessage = async (text: string) => {
    if (!token || !text.trim() || chatLoading) return;
    const trimmed = text.trim();
    setChatError(null);
    setInput("");
    setMessages((prev) => [
      ...prev,
      { id: makeMsgId("u"), role: "user", content: trimmed },
    ]);
    setChatLoading(true);
    try {
      const res = await api.chat(token, trimmed);
      setMessages((prev) => [
        ...prev,
        {
          id: makeMsgId("a"),
          role: "assistant",
          content: res.reply,
          provider: res.provider,
          model: res.model,
          fallback_used: res.fallback_used,
          latency_ms: res.latency_ms,
          estimated_cost_usd: res.estimated_cost_usd,
          tool_calls: res.tool_calls,
        },
      ]);
      setPendingConfirmId(res.pending_confirmation_id);
      setPendingReconfirm(res.pending_requires_reconfirm);
      await syncSidePanels(token);
      if (res.tool_calls.some((t) => t.name === "place_order" && t.ok)) {
        setRightTab("orders");
        playOrderChime();
        try {
          const fresh = await api.orders(token);
          if (fresh.orders[0]) {
            setOrders(fresh.orders);
            setCelebratedOrder(fresh.orders[0]);
          }
        } catch {
          // ignore celebration fetch failure
        }
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleLogout();
        setAuthError("Your session expired. Please log in again.");
        return;
      }
      setChatError(err instanceof Error ? err.message : "Failed to reach Genie Agent");
    } finally {
      setChatLoading(false);
    }
  };

  const handleResetChat = async () => {
    if (!token) return;
    await api.resetChat(token).catch(() => {});
    setPendingConfirmId(null);
    setPendingReconfirm(false);
    setMessages([
      {
        id: makeMsgId("reset"),
        role: "assistant",
        content: "Fresh conversation started. What would you like to order?",
      },
    ]);
  };

  const handleQtyChange = async (dishId: string, nextQty: number) => {
    if (!token) return;
    if (nextQty > 50) return;
    try {
      const updated = await api.updateCartItem(token, dishId, nextQty);
      setCart(updated);
      setPendingConfirmId(null);
      setPendingReconfirm(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleLogout();
        setAuthError("Your session expired. Please log in again.");
        return;
      }
      setChatError(err instanceof Error ? err.message : "Could not update cart item");
      await syncSidePanels(token);
    }
  };

  const handleClearCart = async () => {
    if (!token) return;
    try {
      const updated = await api.clearCart(token);
      setCart(updated);
      setPendingConfirmId(null);
      setPendingReconfirm(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleLogout();
        setAuthError("Your session expired. Please log in again.");
        return;
      }
      setChatError(err instanceof Error ? err.message : "Could not clear cart");
    }
  };

  const handleCancelOrder = async (orderId: string) => {
    if (!token) return;
    try {
      await api.cancelOrder(token, orderId);
      await syncSidePanels(token);
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Could not cancel order");
    }
  };

  const toggleAllergen = (a: string) => {
    setSelectedAllergens((prev) =>
      prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]
    );
  };

  if (!token || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#f6f7f9] p-4">
        <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 shadow-lg shadow-slate-200/70">
          <div className="mb-6 flex items-center gap-3">
            <TwiggyLogo size={46} />
            <div>
              <h1 className="text-xl font-bold tracking-tight text-[#1E3A5F]">Twiggy Genie</h1>
              <p className="text-xs text-slate-500">Your personal dining assistant</p>
            </div>
          </div>

          <div className="mb-5 space-y-2 rounded-xl border border-[#1E3A5F]/10 bg-[#f0f4f9] p-3">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-[#1E3A5F]">
              Try a demo profile
            </p>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                disabled={authLoading}
                onClick={() => handleDemoLogin("demo.veg@twiggy.local")}
                className="rounded-lg border border-emerald-200 bg-white px-2.5 py-2 text-left text-xs transition hover:border-emerald-400 hover:bg-emerald-50"
              >
                <div className="font-semibold text-zinc-900">Aarav (Veg)</div>
                <div className="text-[10px] text-zinc-500">Bengaluru · No peanut</div>
              </button>
              <button
                type="button"
                disabled={authLoading}
                onClick={() => handleDemoLogin("demo.jain@twiggy.local")}
                className="rounded-lg border border-amber-200 bg-white px-2.5 py-2 text-left text-xs transition hover:border-amber-400 hover:bg-amber-50"
              >
                <div className="font-semibold text-zinc-900">Priya (Jain)</div>
                <div className="text-[10px] text-zinc-500">Mumbai · No dairy</div>
              </button>
            </div>
          </div>

          <div className="mb-4 flex rounded-lg bg-zinc-100 p-1 text-xs font-semibold">
            <button
              type="button"
              onClick={() => {
                setAuthMode("login");
                setAuthError(null);
              }}
              className={`flex-1 rounded-md py-1.5 transition ${
                authMode === "login" ? "bg-white text-zinc-900 shadow-sm" : "text-zinc-500"
              }`}
            >
              Log in
            </button>
            <button
              type="button"
              onClick={() => {
                setAuthMode("signup");
                setAuthError(null);
              }}
              className={`flex-1 rounded-md py-1.5 transition ${
                authMode === "signup" ? "bg-white text-zinc-900 shadow-sm" : "text-zinc-500"
              }`}
            >
              Sign up
            </button>
          </div>

          <form onSubmit={handleAuthSubmit} className="space-y-3">
            {authMode === "signup" && (
              <input
                required
                placeholder="Full name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
              />
            )}
            <input
              required
              type="email"
              placeholder="Email address"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
            />
            <input
              required
              type="password"
              minLength={6}
              placeholder="Password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
            />

            {authMode === "signup" && (
              <>
                <div className="grid grid-cols-2 gap-2">
                  <select
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    className="rounded-lg border border-zinc-300 bg-white px-2.5 py-2 text-sm outline-none focus:border-brand-500"
                  >
                    {CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                  <select
                    value={diet}
                    onChange={(e) => setDiet(e.target.value as DietType)}
                    className="rounded-lg border border-zinc-300 bg-white px-2.5 py-2 text-sm outline-none focus:border-brand-500"
                  >
                    <option value="veg">Veg</option>
                    <option value="jain">Jain</option>
                    <option value="eggetarian">Eggetarian</option>
                    <option value="nonveg">Non-veg</option>
                  </select>
                </div>
                <input
                  placeholder="Delivery address (optional)"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
                />
                <div>
                  <label className="mb-1 block text-xs font-medium text-stone-600">
                    Allergens to avoid
                  </label>
                  <div className="flex flex-wrap gap-1.5">
                    {ALLERGENS.map((a) => {
                      const active = selectedAllergens.includes(a);
                      return (
                        <button
                          key={a}
                          type="button"
                          onClick={() => toggleAllergen(a)}
                          className={`rounded-full border px-2.5 py-0.5 text-xs transition ${
                            active
                              ? "border-rose-400 bg-rose-50 font-semibold text-rose-700"
                              : "border-zinc-200 bg-zinc-50 text-zinc-600"
                          }`}
                        >
                          {a}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-zinc-600">
                    Default budget: ₹{budget}
                  </label>
                  <input
                    type="range"
                    min={150}
                    max={3000}
                    step={50}
                    value={budget}
                    onChange={(e) => setBudget(Number(e.target.value))}
                    className="w-full accent-brand-500"
                  />
                </div>
              </>
            )}

            {authError && (
              <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
                {authError}
              </p>
            )}

            <button
              type="submit"
              disabled={authLoading}
              className="w-full rounded-lg bg-brand-600 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:opacity-60"
            >
              {authLoading
                ? "Signing in..."
                : authMode === "login"
                ? "Log in to Genie"
                : "Create account"}
            </button>
          </form>

          <p className="mt-4 text-center text-[10px] text-zinc-400">
            API: <span className="font-mono">{API_BASE}</span> · MCP: <span className="font-mono">/mcp</span>
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-[#f6f7f9] lg:h-screen lg:overflow-hidden">
      {/* Full-Screen Paytm-style Dish Celebration Overlay */}
      {celebratedOrder && (
        <OrderSuccessOverlay
          order={celebratedOrder}
          onClose={() => setCelebratedOrder(null)}
        />
      )}
      {/* Header */}
      <header className="flex items-center justify-between border-b border-[#1E3A5F]/15 bg-[#1E3A5F] px-5 py-3 text-white shadow-sm">
        <div className="flex items-center gap-2.5">
          <TwiggyLogo size={34} className="ring-1 ring-[#F5B041]/40" />
          <div>
            <h1 className="text-sm font-bold leading-none text-white">Twiggy Genie</h1>
            <p className="mt-0.5 text-[11px] text-[#bcd0e4]">
              Personal dining assistant
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden items-center gap-1.5 rounded-full border border-white/15 bg-white/10 px-3 py-1 text-xs sm:flex">
            <ShieldCheck className="h-3.5 w-3.5 text-[#F5B041]" />
            <span className="font-medium text-white">{user.city}</span>
            <span className={`rounded-full border px-1.5 py-0.5 text-[10px] font-semibold ${DIET_BADGE[user.diet]}`}>
              {user.diet}
            </span>
            {user.allergens.length > 0 && (
              <span className="rounded-full bg-rose-50 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                no {user.allergens.join(", ")}
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={handleResetChat}
            title="New conversation"
            className="rounded-lg border border-white/20 p-1.5 text-white/85 hover:bg-white/15 hover:text-white"
          >
            <RotateCcw className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={handleLogout}
            title="Log out"
            className="rounded-lg border border-white/20 p-1.5 text-white/85 hover:bg-white/15 hover:text-white"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </header>

      {/* Main Content */}
      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[1fr_360px]">
        {/* Chat Column */}
        <main className="flex min-h-0 flex-col">
          {/* Quick Starters */}
          <div className="flex flex-wrap gap-1.5 border-b border-zinc-200/70 bg-white/70 px-4 py-2">
            {STARTER_PROMPTS.map((p) => (
              <button
                key={p}
                type="button"
                disabled={chatLoading}
                onClick={() => sendMessage(p)}
                className="shrink-0 rounded-full border border-zinc-200 bg-white px-3 py-1 text-xs text-zinc-700 transition hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700"
              >
                {p}
              </button>
            ))}
          </div>

          {/* Messages */}
          <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
            {messages.map((m) => (
              <div
                key={m.id}
                className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
              >
                <div
                  className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm shadow-sm ${
                    m.role === "user"
                      ? "bg-zinc-900 text-white"
                      : "border border-zinc-200 bg-white text-zinc-800"
                  }`}
                >
                  <div className="whitespace-pre-wrap leading-relaxed">
                    {m.role === "assistant" ? <FormattedText text={m.content} /> : m.content}
                  </div>
                  {m.role === "assistant" &&
                    m.tool_calls?.some((t) => t.name === "place_order" && t.ok) && (
                      <button
                        type="button"
                        onClick={() => setRightTab("orders")}
                        className="mt-2.5 inline-flex items-center gap-1.5 rounded-lg bg-[#1E3A5F] px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-[#162d4a]"
                      >
                        <Package className="h-3.5 w-3.5 text-[#F5B041]" />
                        View live order status →
                      </button>
                    )}
                  {m.tool_calls && <ToolTrace calls={m.tool_calls} />}
                </div>
              </div>
            ))}

            {chatLoading && (
              <div className="flex justify-start">
                <div className="flex items-center gap-2.5 rounded-2xl border border-stone-200 bg-white px-4 py-3 text-xs text-stone-600 shadow-sm">
                  <span className="flex items-center gap-1" aria-label="Thinking">
                    <span className="genie-dot h-2 w-2 rounded-full bg-[#1E3A5F]" />
                    <span className="genie-dot h-2 w-2 rounded-full bg-[#F5B041]" />
                    <span className="genie-dot h-2 w-2 rounded-full bg-[#1E3A5F]" />
                  </span>
                  <span className="font-medium">Finding the best picks for you…</span>
                </div>
              </div>
            )}

            {chatError && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                {chatError}
              </div>
            )}
            <div ref={endRef} />
          </div>

          {/* Pending Confirmation Action Bar */}
          {pendingConfirmId && !chatLoading && (
            <div
              className={`flex flex-wrap items-center justify-between gap-2 border-t px-4 py-2.5 ${
                pendingReconfirm
                  ? "border-amber-200 bg-amber-50"
                  : "border-emerald-200 bg-emerald-50"
              }`}
            >
              <div className="flex items-center gap-2 text-xs font-medium">
                {pendingReconfirm ? (
                  <>
                    <AlertTriangle className="h-4 w-4 text-amber-600" />
                    <span className="text-amber-800">
                      Order &gt; ₹2,000 — requires explicit second confirmation.
                    </span>
                  </>
                ) : (
                  <>
                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    <span className="text-emerald-800">
                      Ready to place your order
                    </span>
                  </>
                )}
              </div>
              <button
                type="button"
                onClick={() => sendMessage("yes")}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold text-white transition ${
                  pendingReconfirm
                    ? "bg-amber-600 hover:bg-amber-700"
                    : "bg-emerald-600 hover:bg-emerald-700"
                }`}
              >
                {pendingReconfirm ? "Yes, confirm (> ₹2,000)" : "Yes, place order"}
              </button>
            </div>
          )}

          {/* Composer */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendMessage(input);
            }}
            className="flex gap-2 border-t border-zinc-200 bg-white p-3"
          >
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask Genie for food, edits ('make it two'), or 'yes' to confirm..."
              className="flex-1 rounded-xl border border-zinc-300 px-3.5 py-2.5 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
            />
            <button
              type="submit"
              disabled={chatLoading || !input.trim()}
              className="flex items-center gap-1.5 rounded-xl bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:opacity-50"
            >
              <Send className="h-4 w-4" />
              <span className="hidden sm:inline">Send</span>
            </button>
          </form>
        </main>

        {/* Right Side Panel: Live Cart & Orders */}
        <aside className="flex min-h-0 flex-col border-t border-zinc-200 bg-white lg:border-l lg:border-t-0">
          <div className="flex border-b border-zinc-200">
            <button
              type="button"
              onClick={() => setRightTab("cart")}
              className={`flex flex-1 items-center justify-center gap-1.5 py-2.5 text-xs font-semibold transition ${
                rightTab === "cart"
                  ? "border-b-2 border-brand-500 text-brand-600"
                  : "text-zinc-500 hover:text-zinc-800"
              }`}
            >
              <ShoppingBag className="h-3.5 w-3.5" />
              Cart ({cart?.item_count || 0})
            </button>
            <button
              type="button"
              onClick={() => setRightTab("orders")}
              className={`flex flex-1 items-center justify-center gap-1.5 py-2.5 text-xs font-semibold transition ${
                rightTab === "orders"
                  ? "border-b-2 border-brand-500 text-brand-600"
                  : "text-zinc-500 hover:text-zinc-800"
              }`}
            >
              <Package className="h-3.5 w-3.5" />
              Orders ({orders.length})
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-4">
            {rightTab === "cart" ? (
              !cart || cart.items.length === 0 ? (
                <div className="flex h-48 flex-col items-center justify-center text-center text-zinc-400">
                  <ShoppingBag className="mb-2 h-8 w-8 opacity-40" />
                  <p className="text-sm font-medium text-zinc-600">Your cart is empty</p>
                  <p className="mt-1 text-xs">Ask Genie to find dishes and add them here.</p>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="flex items-start justify-between">
                    <div>
                      <p className="text-sm font-bold text-zinc-900">{cart.restaurant?.name}</p>
                      <p className="text-xs text-zinc-500">
                        {cart.restaurant?.city} · {cart.restaurant?.distance_km} km away
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={handleClearCart}
                      className="rounded p-1 text-zinc-400 hover:bg-rose-50 hover:text-rose-600"
                      title="Clear cart"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>

                  <div className="divide-y divide-zinc-100 rounded-xl border border-zinc-200">
                    {cart.items.map((item) => (
                      <div key={item.dish_id} className="flex items-center justify-between gap-2 p-3">
                        <div className="min-w-0">
                          <p className="truncate text-xs font-semibold text-zinc-900">{item.name}</p>
                          <p className="text-[11px] text-zinc-500">
                            ₹{item.unit_price} · {item.veg_type}
                            {item.jain_friendly ? " · jain" : ""}
                          </p>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => handleQtyChange(item.dish_id, item.quantity - 1)}
                            className="rounded border border-zinc-200 p-1 hover:bg-zinc-100"
                          >
                            <Minus className="h-3 w-3" />
                          </button>
                          <span className="w-5 text-center text-xs font-semibold">
                            {item.quantity}
                          </span>
                          <button
                            type="button"
                            disabled={item.quantity >= 50}
                            onClick={() => handleQtyChange(item.dish_id, item.quantity + 1)}
                            className="rounded border border-zinc-200 p-1 hover:bg-zinc-100 disabled:opacity-40"
                          >
                            <Plus className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>

                  <div className="space-y-1.5 rounded-xl bg-zinc-50 p-3 text-xs">
                    <div className="flex justify-between text-zinc-600">
                      <span>Subtotal</span>
                      <span>₹{cart.subtotal}</span>
                    </div>
                    <div className="flex justify-between text-zinc-600">
                      <span>Delivery fee</span>
                      <span>{cart.delivery_fee === 0 ? "FREE" : `₹${cart.delivery_fee}`}</span>
                    </div>
                    <div className="flex justify-between border-t border-zinc-200 pt-1.5 text-sm font-bold text-zinc-900">
                      <span>Total</span>
                      <span>₹{cart.total_amount}</span>
                    </div>
                    {cart.eta_minutes !== null && (
                      <div className="flex items-center gap-1 pt-1 text-[11px] text-zinc-500">
                        <Clock className="h-3 w-3" />
                        Estimated delivery: {cart.eta_minutes} min
                      </div>
                    )}
                  </div>

                  {cart.requires_reconfirm_above_2000 && (
                    <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-[11px] text-amber-800">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      Total exceeds ₹2,000. Genie will require a second explicit confirmation before ordering.
                    </div>
                  )}
                </div>
              )
            ) : orders.length === 0 ? (
              <div className="flex h-48 flex-col items-center justify-center text-center text-zinc-400">
                <Package className="mb-2 h-8 w-8 opacity-40" />
                <p className="text-sm font-medium text-zinc-600">No orders yet</p>
                <p className="mt-1 text-xs">Confirmed orders appear here with live tracking.</p>
              </div>
            ) : (
              <div className="space-y-4">
                {orders.map((ord) => (
                  <LiveDeliveryTracker
                    key={ord.order_id}
                    order={ord}
                    onCancel={handleCancelOrder}
                  />
                ))}
              </div>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
