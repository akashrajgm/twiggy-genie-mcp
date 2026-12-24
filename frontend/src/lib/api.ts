export const API_BASE =
  (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");

export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export interface UserProfile {
  id: string;
  email: string;
  name: string;
  city: string;
  address: string;
  diet: DietType;
  allergens: string[];
  budget: number;
}

export interface CartItem {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
}

export interface CartState {
  user_id: string;
  restaurant: {
    id: string;
    name: string;
    city: string;
    is_open: boolean;
    distance_km: number;
  } | null;
  items: CartItem[];
  item_count: number;
  subtotal: number;
  delivery_fee: number;
  total_amount: number;
  eta_minutes: number | null;
  requires_reconfirm_above_2000: boolean;
}

export interface OrderRecord {
  order_id: string;
  restaurant_id: string;
  restaurant_name: string;
  restaurant_city: string;
  status: string;
  total_amount: number;
  delivery_address: string;
  eta_minutes: number;
  created_at: string;
  updated_at: string;
  items: {
    dish_id: string;
    name: string;
    quantity: number;
    unit_price: number;
    line_total: number;
  }[];
}

export interface ToolTraceItem {
  name: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  error: string | null;
  duration_ms: number;
}

export interface ChatTurnResponse {
  reply: string;
  provider: string;
  model: string;
  fallback_used: boolean;
  tool_calls: ToolTraceItem[];
  pending_confirmation_id: string | null;
  pending_requires_reconfirm: boolean;
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  estimated_cost_usd: number;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      msg = body.detail || body.message || body.error || msg;
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(msg, res.status);
  }
  return res.json() as Promise<T>;
}

export const api = {
  login: (email: string, password: string) =>
    apiRequest<{ token: string; user: UserProfile }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  signup: (payload: {
    email: string;
    password: string;
    name: string;
    city: string;
    address?: string;
    diet: DietType;
    allergens: string[];
    budget: number;
  }) =>
    apiRequest<{ token: string; user: UserProfile }>("/api/auth/signup", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  me: (token: string) => apiRequest<UserProfile>("/api/auth/me", {}, token),

  cart: (token: string) => apiRequest<CartState>("/api/cart", {}, token),

  updateCartItem: (token: string, dishId: string, quantity: number) =>
    apiRequest<CartState>(
      `/api/cart/items/${encodeURIComponent(dishId)}`,
      { method: "PATCH", body: JSON.stringify({ quantity }) },
      token
    ),

  clearCart: (token: string) =>
    apiRequest<CartState>("/api/cart", { method: "DELETE" }, token),

  orders: (token: string) =>
    apiRequest<{ orders: OrderRecord[]; count: number }>("/api/orders", {}, token),

  cancelOrder: (token: string, orderId: string) =>
    apiRequest<OrderRecord>(
      `/api/orders/${encodeURIComponent(orderId)}/cancel`,
      { method: "POST" },
      token
    ),

  chat: (token: string, message: string) =>
    apiRequest<ChatTurnResponse>(
      "/api/chat",
      { method: "POST", body: JSON.stringify({ message }) },
      token
    ),

  resetChat: (token: string) =>
    apiRequest<{ status: string }>(
      "/api/chat/session",
      { method: "DELETE" },
      token
    ),
};
