"use client";

import React from "react";
import { Clock, MapPin } from "lucide-react";
import type { OrderRecord } from "@/lib/api";

type DishKind =
  | "idli"
  | "dosa"
  | "biryani"
  | "curry"
  | "noodles"
  | "salad"
  | "dessert"
  | "snack"
  | "cloche";

function detectDishKind(name: string): DishKind {
  const n = (name || "").toLowerCase();
  if (n.includes("idli")) return "idli";
  if (n.includes("dosa") || n.includes("uttapam") || n.includes("paratha") || n.includes("naan") || n.includes("roti")) return "dosa";
  if (n.includes("biryani") || n.includes("pulao") || n.includes("rice") || n.includes("khichdi")) return "biryani";
  if (n.includes("paneer") || n.includes("curry") || n.includes("dal") || n.includes("masala") || n.includes("kadai") || n.includes("prawn") || n.includes("chicken")) return "curry";
  if (n.includes("noodle") || n.includes("hakka") || n.includes("chinese") || n.includes("manchurian")) return "noodles";
  if (n.includes("salad") || n.includes("quinoa") || n.includes("sprout")) return "salad";
  if (n.includes("jamun") || n.includes("kheer") || n.includes("cake") || n.includes("dessert") || n.includes("sweet") || n.includes("halwa") || n.includes("ice")) return "dessert";
  if (n.includes("vada") || n.includes("puri") || n.includes("chaat") || n.includes("dabeli") || n.includes("roll") || n.includes("samosa")) return "snack";
  return "cloche";
}

function getCalmOneLiner(kind: DishKind, order: OrderRecord): string {
  const r = order.restaurant_name;
  const d = order.items[0]?.name || "your meal";
  switch (kind) {
    case "idli":
      return `Take it easy — ${r} is steaming soft, fluffy ${d} with hot sambar just for you.`;
    case "dosa":
      return `Sit back — ${r} is crisping up your ${d} fresh off the tawa.`;
    case "biryani":
      return `Relax and get ready — aromatic ${d} from ${r} is being packed piping hot.`;
    case "curry":
      return `All set — ${r} is simmering your ${d} fresh with rich spices right now.`;
    case "noodles":
      return `Good choice — ${r} is wok-tossing your ${d} hot and fresh.`;
    case "salad":
      return `Freshness on the way — ${r} is preparing your crisp ${d}.`;
    case "dessert":
      return `Something sweet is coming — ${r} is packing your ${d} with care.`;
    case "snack":
      return `Fresh bite coming right up — ${r} is preparing your ${d} hot.`;
    default:
      return `Sit back and relax — ${r} is preparing ${d} fresh for you.`;
  }
}

/** Each dish renders in the exact same outline-stroke -> color-fill sequence. */
function DishIllustration({ kind }: { kind: DishKind }) {
  if (kind === "idli") {
    return (
      <>
        {/* Plate */}
        <ellipse cx="90" cy="110" rx="54" ry="18" pathLength="100" stroke="#1E3A5F" strokeWidth="3" className="genie-draw-platter genie-fill-cream" />
        {/* 3 fluffy idlis */}
        <ellipse cx="66" cy="94" rx="18" ry="11" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-dome genie-fill-white" />
        <ellipse cx="104" cy="96" rx="17" ry="10.5" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-knob genie-fill-white" />
        <ellipse cx="84" cy="82" rx="19" ry="11.5" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-dome genie-fill-white" />
        {/* Sambar bowl */}
        <path d="M98 112 C98 128, 130 128, 130 112 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="2.6" className="genie-draw-platter genie-fill-saffron" />
        <ellipse cx="114" cy="112" rx="16" ry="5" pathLength="100" stroke="#1E3A5F" strokeWidth="2.2" className="genie-draw-knob genie-fill-gold" />
      </>
    );
  }
  if (kind === "dosa") {
    return (
      <>
        {/* Plate */}
        <ellipse cx="90" cy="116" rx="54" ry="14" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-platter genie-fill-cream" />
        {/* Crisp rolled golden dosa cone */}
        <path d="M40 108 L114 70 C126 65, 134 80, 124 90 L48 120 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="3" strokeLinejoin="round" className="genie-draw-dome genie-fill-gold" />
        <ellipse cx="44" cy="114" rx="7" ry="9" transform="rotate(-18 44 114)" pathLength="100" stroke="#1E3A5F" strokeWidth="2.4" className="genie-draw-knob genie-fill-saffron" />
        {/* Chutney bowl */}
        <circle cx="118" cy="114" r="10" pathLength="100" stroke="#1E3A5F" strokeWidth="2.4" className="genie-draw-knob genie-fill-emerald-soft" />
      </>
    );
  }
  if (kind === "biryani") {
    return (
      <>
        {/* Clay handi / bowl */}
        <path d="M44 92 C44 128, 136 128, 136 92 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="3.2" strokeLinejoin="round" className="genie-draw-dome genie-fill-sapphire" />
        {/* Fluffy saffron rice mound */}
        <path d="M48 92 C58 68, 122 68, 132 92 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-platter genie-fill-gold" />
        {/* Rim */}
        <ellipse cx="90" cy="92" rx="46" ry="9" pathLength="100" stroke="#1E3A5F" strokeWidth="2.6" className="genie-draw-knob genie-fill-cream" />
        {/* Saffron garnish specks */}
        <circle cx="78" cy="80" r="2.2" fill="#B45309" className="genie-shine" />
        <circle cx="96" cy="77" r="2.2" fill="#10B981" className="genie-shine" />
        <circle cx="106" cy="83" r="2" fill="#B45309" className="genie-shine" />
      </>
    );
  }
  if (kind === "curry") {
    return (
      <>
        {/* Kadai handles */}
        <path d="M36 92 C28 92, 28 104, 38 104" pathLength="100" stroke="#1E3A5F" strokeWidth="3" strokeLinecap="round" className="genie-draw-knob" />
        <path d="M144 92 C152 92, 152 104, 142 104" pathLength="100" stroke="#1E3A5F" strokeWidth="3" strokeLinecap="round" className="genie-draw-knob" />
        {/* Kadai body */}
        <path d="M40 90 C40 128, 140 128, 140 90 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="3.2" className="genie-draw-dome genie-fill-sapphire" />
        {/* Rich gravy surface */}
        <ellipse cx="90" cy="90" rx="50" ry="12" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-platter genie-fill-saffron" />
        {/* Paneer cubes */}
        <rect x="66" y="84" width="12" height="10" rx="2" pathLength="100" stroke="#1E3A5F" strokeWidth="1.8" className="genie-draw-knob genie-fill-white" />
        <rect x="92" y="82" width="12" height="10" rx="2" pathLength="100" stroke="#1E3A5F" strokeWidth="1.8" className="genie-draw-knob genie-fill-white" />
      </>
    );
  }
  if (kind === "noodles") {
    return (
      <>
        {/* Chopsticks */}
        <line x1="94" y1="62" x2="142" y2="54" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" strokeLinecap="round" className="genie-draw-knob" />
        <line x1="98" y1="70" x2="144" y2="66" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" strokeLinecap="round" className="genie-draw-knob" />
        {/* Bowl */}
        <path d="M44 92 C44 130, 136 130, 136 92 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="3.2" className="genie-draw-dome genie-fill-sapphire" />
        {/* Swirling noodles */}
        <path d="M54 90 Q70 76, 90 88 T126 88" pathLength="100" stroke="#1E3A5F" strokeWidth="3" strokeLinecap="round" className="genie-draw-platter genie-fill-gold" />
        <path d="M58 84 Q74 70, 94 82 T122 82" pathLength="100" stroke="#D9921E" strokeWidth="2.6" strokeLinecap="round" className="genie-draw-knob" />
      </>
    );
  }
  if (kind === "salad") {
    return (
      <>
        <path d="M44 94 C44 130, 136 130, 136 94 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="3" className="genie-draw-dome genie-fill-cream" />
        <circle cx="72" cy="86" r="14" pathLength="100" stroke="#1E3A5F" strokeWidth="2.4" className="genie-draw-platter genie-fill-emerald-soft" />
        <circle cx="106" cy="86" r="14" pathLength="100" stroke="#1E3A5F" strokeWidth="2.4" className="genie-draw-knob genie-fill-emerald-soft" />
        <circle cx="90" cy="80" r="11" pathLength="100" stroke="#1E3A5F" strokeWidth="2.4" className="genie-draw-dome genie-fill-gold" />
      </>
    );
  }
  if (kind === "dessert") {
    return (
      <>
        {/* Dessert cup */}
        <path d="M52 94 L62 126 H118 L128 94 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="3" strokeLinejoin="round" className="genie-draw-dome genie-fill-sapphire" />
        {/* Scoop / sweet dome */}
        <path d="M56 94 C56 68, 124 68, 124 94 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-platter genie-fill-gold" />
        {/* Top cherry */}
        <circle cx="90" cy="64" r="7" pathLength="100" stroke="#1E3A5F" strokeWidth="2.4" className="genie-draw-knob genie-fill-saffron" />
      </>
    );
  }
  if (kind === "snack") {
    return (
      <>
        {/* Plate */}
        <ellipse cx="90" cy="114" rx="52" ry="14" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-platter genie-fill-cream" />
        {/* Golden crispy rounds / puffs */}
        <circle cx="72" cy="96" r="16" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-dome genie-fill-gold" />
        <circle cx="108" cy="98" r="15" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-knob genie-fill-saffron" />
      </>
    );
  }
  // Default signature cloche
  return (
    <>
      <rect x="36" y="112" width="108" height="13" rx="6.5" pathLength="100" stroke="#1E3A5F" strokeWidth="3" className="genie-draw-platter genie-fill-gold" />
      <path d="M46 108 C46 77, 65.5 58, 90 58 C114.5 58, 134 77, 134 108 Z" pathLength="100" stroke="#1E3A5F" strokeWidth="3.2" strokeLinejoin="round" className="genie-draw-dome genie-fill-sapphire" />
      <circle cx="90" cy="50" r="7.5" pathLength="100" stroke="#1E3A5F" strokeWidth="2.8" className="genie-draw-knob genie-fill-gold" />
      <path d="M62 94 C65 78, 74 69, 86 67" stroke="#FAF9F6" strokeWidth="3.2" strokeLinecap="round" className="genie-shine" />
    </>
  );
}

export function OrderSuccessOverlay({
  order,
  onClose,
}: {
  order: OrderRecord;
  onClose: () => void;
}) {
  const mainDish = order.items[0]?.name || order.restaurant_name;
  const kind = detectDishKind(mainDish);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#0f1e33]/60 p-5 backdrop-blur-md"
      role="dialog"
      aria-modal="true"
      aria-label="Order successful"
    >
      <div className="relative w-full max-w-md rounded-[28px] border border-[#1E3A5F]/15 bg-[#FAF9F6] px-8 py-9 text-center shadow-2xl genie-modal-in">
        <div className="relative mx-auto mb-5 flex h-44 w-44 items-center justify-center">
          <span className="genie-halo absolute inset-3 rounded-full bg-[#F5B041]/18" />

          <svg viewBox="0 0 180 180" className="relative h-44 w-44" fill="none" aria-hidden="true">
            {/* Outer medallion ring */}
            <circle cx="90" cy="90" r="76" pathLength="100" stroke="#1E3A5F" strokeWidth="2.5" className="genie-draw-ring genie-fill-medallion" />

            {/* Dish-specific outline-then-fill illustration */}
            <DishIllustration kind={kind} />

            {/* Rising aroma steam wisps */}
            <path d="M72 44 C72 38, 77 36, 77 31" pathLength="100" stroke="#D9921E" strokeWidth="2.6" strokeLinecap="round" className="genie-draw-steam-1" />
            <path d="M90 40 C90 33, 95 31, 95 25" pathLength="100" stroke="#D9921E" strokeWidth="2.6" strokeLinecap="round" className="genie-draw-steam-2" />
            <path d="M108 44 C108 38, 113 36, 113 31" pathLength="100" stroke="#D9921E" strokeWidth="2.6" strokeLinecap="round" className="genie-draw-steam-3" />

            {/* Emerald success badge + white checkmark */}
            <circle cx="134" cy="132" r="21" pathLength="100" stroke="#10B981" strokeWidth="3" className="genie-draw-badge genie-fill-emerald" />
            <path d="M124.5 132.5 L131 139 L144 125.5" pathLength="100" stroke="#FFFFFF" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" className="genie-draw-tick" />
          </svg>
        </div>

        <div className="genie-text-rise">
          <h2 className="text-[28px] font-bold tracking-tight text-[#1E3A5F]">
            Order successful
          </h2>
          <p className="mx-auto mt-2 max-w-xs text-sm leading-relaxed text-slate-600">
            {getCalmOneLiner(kind, order)}
          </p>

          <div className="mt-6 grid grid-cols-2 gap-3 rounded-2xl border border-slate-200/80 bg-white p-4 text-left">
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Total
              </p>
              <p className="mt-0.5 text-lg font-bold text-[#1E3A5F]">₹{order.total_amount}</p>
            </div>
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Arrives in
              </p>
              <p className="mt-0.5 flex items-center gap-1.5 text-lg font-bold text-emerald-700">
                <Clock className="h-4 w-4" /> {order.eta_minutes} mins
              </p>
            </div>
            <div className="col-span-2 flex items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-[11px] text-slate-500">
              <span className="flex min-w-0 items-center gap-1.5">
                <MapPin className="h-3.5 w-3.5 shrink-0 text-[#1E3A5F]" />
                <span className="truncate">{order.delivery_address}</span>
              </span>
              <span className="shrink-0 font-mono text-[10px] text-slate-400">{order.order_id}</span>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="mt-6 w-full rounded-xl bg-[#1E3A5F] py-3.5 text-sm font-semibold text-white shadow-md transition hover:bg-[#162d4a]"
          >
            Track live on map
          </button>
        </div>
      </div>
    </div>
  );
}
