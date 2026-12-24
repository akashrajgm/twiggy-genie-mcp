"use client";

import React from "react";
import dynamic from "next/dynamic";
import { Check, Clock, PackageCheck, XCircle } from "lucide-react";
import type { OrderRecord } from "@/lib/api";

const RealDeliveryMap = dynamic(
  () => import("./RealDeliveryMap").then((m) => m.RealDeliveryMap),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-48 w-full items-center justify-center rounded-xl border border-slate-200 bg-slate-100 text-xs text-slate-400">
        Loading live city map…
      </div>
    ),
  }
);

const STAGES = [
  { key: "PLACED", label: "Placed", headline: "Order sent to kitchen", sub: "Waiting for restaurant confirmation", progress: 0.08 },
  { key: "ACCEPTED", label: "Accepted", headline: "Kitchen accepted your order", sub: "Chef assigned to your dishes", progress: 0.24 },
  { key: "PREPARING", label: "Cooking", headline: "Preparing fresh in kitchen", sub: "Packing shortly for dispatch", progress: 0.46 },
  { key: "OUT_FOR_DELIVERY", label: "On way", headline: "Rider is on the way", sub: "Live 3D route updated automatically", progress: 0.78 },
  { key: "DELIVERED", label: "Delivered", headline: "Delivered — enjoy your meal", sub: "Thank you for ordering with Twiggy Genie", progress: 1.0 },
] as const;

function pointOnRoute(t: number): { x: number; y: number } {
  const p0 = { x: 64, y: 122 };
  const p1 = { x: 132, y: 126 };
  const p2 = { x: 184, y: 54 };
  const p3 = { x: 256, y: 56 };
  const u = 1 - t;
  const x = u * u * u * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t * t * t * p3.x;
  const y = u * u * u * p0.y + 3 * u * u * t * p1.y + 3 * u * t * t * p2.y + t * t * t * p3.y;
  return { x, y };
}

function IsoBuilding({
  x,
  y,
  w,
  d,
  h,
  top,
  left,
  right,
}: {
  x: number;
  y: number;
  w: number;
  d: number;
  h: number;
  top: string;
  left: string;
  right: string;
}) {
  const pRight = `${x + w},${y + d}`;
  const pBottom = `${x + w - d},${y + d + w * 0.55}`;
  const pLeft = `${x - d},${y + w * 0.55}`;
  const bx = x;
  const by = y - h;
  const bRightX = x + w;
  const bRightY = y + d - h;
  const bBottomX = x + w - d;
  const bBottomY = y + d + w * 0.55 - h;
  const bLeftX = x - d;
  const bLeftY = y + w * 0.55 - h;
  return (
    <g>
      <polygon points={`${bLeftX},${bLeftY} ${bBottomX},${bBottomY} ${pBottom} ${pLeft}`} fill={left} />
      <polygon points={`${bBottomX},${bBottomY} ${bRightX},${bRightY} ${pRight} ${pBottom}`} fill={right} />
      <polygon points={`${bx},${by} ${bRightX},${bRightY} ${bBottomX},${bBottomY} ${bLeftX},${bLeftY}`} fill={top} />
      <polyline points={`${bLeftX},${bLeftY} ${bx},${by} ${bRightX},${bRightY}`} fill="none" stroke="#ffffff" strokeWidth="0.6" opacity="0.7" />
    </g>
  );
}

/** Iconic architectural silhouette matching the user's exact city. */
function CityLandmark({ city }: { city: string }) {
  const c = (city || "").toLowerCase();
  if (c.includes("mumbai")) {
    return (
      <g opacity="0.9">
        {/* Arabian sea strip */}
        <path d="M -8 56 Q 80 42, 160 32 T 330 22 L 330 68 L -8 82 Z" fill="#bcd5ec" opacity="0.55" />
        {/* Bandra-Worli Sea Link cable bridge */}
        <path d="M 10 62 Q 66 28, 122 50" fill="none" stroke="#64748b" strokeWidth="1.6" />
        <line x1="66" y1="24" x2="66" y2="56" stroke="#475569" strokeWidth="2.2" />
        <path d="M 66 26 L 34 55 M 66 26 L 98 48" stroke="#64748b" strokeWidth="0.8" />
        <text x="66" y="19" textAnchor="middle" fontSize="6.5" fontWeight="700" fill="#1E3A5F" opacity="0.7">Sea Link</text>
      </g>
    );
  }
  if (c.includes("hyderabad")) {
    return (
      <g transform="translate(158, 28)" opacity="0.92">
        <rect x="-12" y="0" width="24" height="16" rx="2" fill="#e5dccb" stroke="#9e927c" strokeWidth="0.8" />
        <path d="M -4 16 V 8 A 4 4 0 0 1 4 8 V 16" fill="#9e927c" />
        {[-12, -5, 5, 12].map((mx) => (
          <g key={mx}>
            <rect x={mx - 1.5} y="-12" width="3" height="14" fill="#d6cbb6" stroke="#9e927c" strokeWidth="0.5" />
            <circle cx={mx} cy="-13" r="2.2" fill="#c7baa2" />
          </g>
        ))}
        <text x="0" y="-19" textAnchor="middle" fontSize="6.5" fontWeight="700" fill="#1E3A5F" opacity="0.7">Charminar</text>
      </g>
    );
  }
  if (c.includes("delhi")) {
    return (
      <g transform="translate(158, 30)" opacity="0.92">
        <rect x="-13" y="-14" width="26" height="30" rx="1.5" fill="#e5ccb2" stroke="#a68a6d" strokeWidth="0.8" />
        <path d="M -5 16 V 1 A 5 5 0 0 1 5 1 V 16" fill="#8b7157" />
        <rect x="-16" y="-17" width="32" height="4" rx="1" fill="#d6b898" />
        <text x="0" y="-21" textAnchor="middle" fontSize="6.5" fontWeight="700" fill="#1E3A5F" opacity="0.7">India Gate</text>
      </g>
    );
  }
  if (c.includes("chennai")) {
    return (
      <g opacity="0.92">
        {/* Marina Beach coastline */}
        <path d="M 190 12 Q 245 48, 330 74 L 330 12 Z" fill="#bcd5ec" opacity="0.55" />
        {/* Temple Gopuram silhouette */}
        <g transform="translate(156, 32)">
          <polygon points="-11,14 -7,-6 7,-6 11,14" fill="#d6c3a5" stroke="#8f7c5e" strokeWidth="0.7" />
          <polygon points="-6,-6 -3,-16 3,-16 6,-6" fill="#c9b28f" stroke="#8f7c5e" strokeWidth="0.6" />
          <text x="0" y="-20" textAnchor="middle" fontSize="6.5" fontWeight="700" fill="#1E3A5F" opacity="0.7">Marina</text>
        </g>
      </g>
    );
  }
  if (c.includes("pune")) {
    return (
      <g transform="translate(156, 30)" opacity="0.92">
        {/* Sahyadri green hills */}
        <path d="M -60 12 Q -28 -16, 6 10 Q 34 -14, 72 14 Z" fill="#b7d3be" opacity="0.7" />
        {/* Shaniwar Wada fort wall */}
        <rect x="-14" y="0" width="28" height="14" fill="#c9bfb1" stroke="#857968" strokeWidth="0.7" />
        <path d="M -4 14 V 6 A 4 4 0 0 1 4 6 V 14" fill="#6f6354" />
        <text x="0" y="-6" textAnchor="middle" fontSize="6.5" fontWeight="700" fill="#1E3A5F" opacity="0.7">Shaniwar Wada</text>
      </g>
    );
  }
  // Bengaluru default: Vidhana Soudha domed facade + Cubbon Park canopy
  return (
    <g transform="translate(156, 30)" opacity="0.94">
      <rect x="-24" y="2" width="48" height="15" rx="1" fill="#ede7da" stroke="#a69c88" strokeWidth="0.7" />
      <path d="M -11 2 A 11 11 0 0 1 11 2 Z" fill="#dfd6c3" stroke="#a69c88" strokeWidth="0.7" />
      <circle cx="0" cy="-10" r="2.2" fill="#d9921e" />
      <rect x="-21" y="-3" width="5" height="5" rx="2.5" fill="#dfd6c3" />
      <rect x="16" y="-3" width="5" height="5" rx="2.5" fill="#dfd6c3" />
      <text x="0" y="-16" textAnchor="middle" fontSize="6.5" fontWeight="700" fill="#1E3A5F" opacity="0.72">Vidhana Soudha</text>
    </g>
  );
}

export function LiveDeliveryTracker({
  order,
  onCancel,
}: {
  order: OrderRecord;
  onCancel: (orderId: string) => void;
}) {
  const isCancelled = order.status === "CANCELLED";
  const stageIdx = Math.max(0, STAGES.findIndex((s) => s.key === order.status));
  const stage = STAGES[stageIdx] || STAGES[0];
  const progress = isCancelled ? 0 : stage.progress;
  const rider = pointOnRoute(progress);
  const cancellable = ["PLACED", "ACCEPTED", "PREPARING"].includes(order.status);
  const isDelivered = order.status === "DELIVERED";
  const isPreparing = order.status === "PREPARING";
  const isOnWay = order.status === "OUT_FOR_DELIVERY";
  const itemCount = order.items.reduce((sum, i) => sum + i.quantity, 0);

  return (
    <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      {/* Status Header */}
      <div className="flex items-start justify-between gap-2 px-4 pt-3.5 pb-2.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            {!isCancelled && !isDelivered && (
              <span className="relative flex h-2.5 w-2.5">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-500" />
              </span>
            )}
            <p className="truncate text-xs font-bold tracking-tight text-[#1E3A5F]">
              {isCancelled ? "Order cancelled" : stage.headline}
            </p>
          </div>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {isCancelled ? "This order will not be prepared." : `${order.restaurant_city} · ${stage.sub}`}
          </p>
        </div>

        {!isCancelled && (
          <div className="shrink-0 rounded-full border border-[#1E3A5F]/15 bg-[#eef3f8] px-2.5 py-1 text-[10px] font-semibold text-[#1E3A5F]">
            {isDelivered ? (
              <span className="flex items-center gap-1 text-emerald-700">
                <Check className="h-3 w-3" /> Delivered
              </span>
            ) : (
              <span className="flex items-center gap-1">
                <Clock className="h-3 w-3 text-[#1E3A5F]" /> {order.eta_minutes}m
              </span>
            )}
          </div>
        )}
      </div>

      {/* Real Interactive City Street Map (Leaflet + CartoDB Voyager, zero API key) */}
      {!isCancelled && (
        <div className="mx-3 mb-3">
          <RealDeliveryMap
            city={order.restaurant_city}
            progress={progress}
            status={order.status}
          />
        </div>
      )}

      {/* 5-Stage Timeline */}
      {!isCancelled && (
        <div className="px-4 pb-3">
          <div className="grid grid-cols-5 gap-1">
            {STAGES.map((s, idx) => {
              const done = idx < stageIdx || isDelivered;
              const active = idx === stageIdx && !isDelivered;
              return (
                <div key={s.key} className="flex flex-col items-center gap-1">
                  <div
                    className={`h-1.5 w-full rounded-full transition-colors duration-500 ${
                      done
                        ? isDelivered
                          ? "bg-emerald-500"
                          : "bg-[#1E3A5F]"
                        : active
                        ? "animate-pulse bg-[#F5B041]"
                        : "bg-slate-200"
                    }`}
                  />
                  <span
                    className={`text-[9px] font-semibold ${
                      done || active ? "text-[#1E3A5F]" : "text-slate-400"
                    }`}
                  >
                    {s.label}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Footer */}
      <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50/70 px-4 py-2.5 text-[11px]">
        <div className="min-w-0">
          <p className="truncate font-semibold text-[#1E3A5F]">{order.restaurant_name}</p>
          <p className="truncate text-[10px] text-slate-500">
            {itemCount} {itemCount === 1 ? "item" : "items"} · ₹{order.total_amount} · {order.delivery_address}
          </p>
        </div>
        {isDelivered && <PackageCheck className="h-4 w-4 shrink-0 text-emerald-600" />}
      </div>

      {cancellable && (
        <div className="border-t border-slate-100 px-3 py-2">
          <button
            type="button"
            onClick={() => onCancel(order.order_id)}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white py-1.5 text-[11px] font-semibold text-rose-600 transition hover:border-rose-200 hover:bg-rose-50"
          >
            <XCircle className="h-3.5 w-3.5" />
            Cancel order
          </button>
        </div>
      )}
    </div>
  );
}
