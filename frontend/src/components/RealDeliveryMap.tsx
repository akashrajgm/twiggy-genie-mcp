"use client";

import React, { useEffect, useMemo, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

interface LatLng {
  lat: number;
  lng: number;
}

const CITY_COORDS: Record<string, { rest: LatLng; home: LatLng }> = {
  bengaluru: { rest: { lat: 12.9784, lng: 77.6408 }, home: { lat: 12.9716, lng: 77.5946 } },
  mumbai: { rest: { lat: 19.0653, lng: 72.8350 }, home: { lat: 19.0760, lng: 72.8777 } },
  delhi: { rest: { lat: 28.6315, lng: 77.2167 }, home: { lat: 28.6139, lng: 77.2090 } },
  hyderabad: { rest: { lat: 17.4126, lng: 78.4480 }, home: { lat: 17.3850, lng: 78.4867 } },
  chennai: { rest: { lat: 13.0604, lng: 80.2496 }, home: { lat: 13.0827, lng: 80.2707 } },
  pune: { rest: { lat: 18.5362, lng: 73.8939 }, home: { lat: 18.5204, lng: 73.8567 } },
};

function getRoutePoints(city: string): LatLng[] {
  const key = (city || "bengaluru").trim().toLowerCase();
  const pair = CITY_COORDS[key] || CITY_COORDS.bengaluru;
  const { rest, home } = pair;
  // Smooth 5-waypoint slightly curved corridor mimicking real city turns
  return [
    rest,
    { lat: rest.lat + (home.lat - rest.lat) * 0.25 + 0.004, lng: rest.lng + (home.lng - rest.lng) * 0.18 },
    { lat: rest.lat + (home.lat - rest.lat) * 0.52 + 0.002, lng: rest.lng + (home.lng - rest.lng) * 0.54 },
    { lat: rest.lat + (home.lat - rest.lat) * 0.78 - 0.003, lng: rest.lng + (home.lng - rest.lng) * 0.80 },
    home,
  ];
}

function interpolateAlongPath(points: LatLng[], t: number): LatLng {
  const clamped = Math.max(0, Math.min(1, t));
  if (clamped <= 0) return points[0];
  if (clamped >= 1) return points[points.length - 1];
  const segCount = points.length - 1;
  const scaled = clamped * segCount;
  const idx = Math.floor(scaled);
  const localT = scaled - idx;
  const a = points[idx];
  const b = points[Math.min(idx + 1, segCount)];
  return {
    lat: a.lat + (b.lat - a.lat) * localT,
    lng: a.lng + (b.lng - a.lng) * localT,
  };
}

function makeKitchenIcon(): L.DivIcon {
  return L.divIcon({
    className: "",
    iconSize: [30, 30],
    iconAnchor: [15, 15],
    html: `<div style="width:30px;height:30px;border-radius:9999px;background:#1E3A5F;border:2.5px solid #fff;box-shadow:0 3px 10px rgba(15,30,51,0.35);display:flex;align-items:center;justify-content:center;">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#F5B041" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M3 11l19-9-9 19-2-8-8-2z" style="display:none"/>
        <path d="M6 13.87A4 4 0 0 1 7.41 6a5.11 5.11 0 0 1 1.05-1.54 5 5 0 0 1 7.08 0A5.11 5.11 0 0 1 16.59 6 4 4 0 0 1 18 13.87V21H6Z"/>
        <line x1="6" y1="17" x2="18" y2="17"/>
      </svg>
    </div>`,
  });
}

function makeHomeIcon(delivered: boolean): L.DivIcon {
  const bg = delivered ? "#10B981" : "#FFFFFF";
  const stroke = delivered ? "#FFFFFF" : "#1E3A5F";
  const border = delivered ? "#059669" : "#1E3A5F";
  return L.divIcon({
    className: "",
    iconSize: [32, 32],
    iconAnchor: [16, 16],
    html: `<div style="width:32px;height:32px;border-radius:9999px;background:${bg};border:2.5px solid ${border};box-shadow:0 3px 10px rgba(15,30,51,0.28);display:flex;align-items:center;justify-content:center;">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="${stroke}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
        <path d="M3 9.5L12 3l9 6.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>
      </svg>
    </div>`,
  });
}

function makeScooterIcon(delivered: boolean, isPreparing: boolean): L.DivIcon {
  if (delivered) {
    return L.divIcon({
      className: "",
      iconSize: [34, 34],
      iconAnchor: [17, 17],
      html: `<div style="width:34px;height:34px;border-radius:9999px;background:#10B981;border:3px solid #fff;box-shadow:0 4px 14px rgba(16,185,129,0.45);display:flex;align-items:center;justify-content:center;">
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
          <polyline points="20 6 9 17 4 12"/>
        </svg>
      </div>`,
    });
  }
  const pulse = `<span style="position:absolute;inset:-6px;border-radius:9999px;background:rgba(245,176,65,0.32);animation:ping 1.8s cubic-bezier(0,0,0.2,1) infinite;"></span>`;
  const inner = isPreparing
    ? `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#1E3A5F" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 13.87A4 4 0 0 1 7.41 6a5.11 5.11 0 0 1 1.05-1.54 5 5 0 0 1 7.08 0A5.11 5.11 0 0 1 16.59 6 4 4 0 0 1 18 13.87V21H6Z"/></svg>`
    : `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="#1E3A5F" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="5.5" cy="17.5" r="2.8" fill="#1E3A5F"/>
        <circle cx="18.5" cy="17.5" r="2.8" fill="#1E3A5F"/>
        <path d="M8 17.5h6l2.5-6.5h-4"/>
        <path d="M13 7h3l2.5 10.5"/>
        <rect x="4" y="9.5" width="6" height="5" rx="1" fill="#1E3A5F"/>
      </svg>`;
  return L.divIcon({
    className: "",
    iconSize: [38, 38],
    iconAnchor: [19, 19],
    html: `<div style="position:relative;width:38px;height:38px;display:flex;align-items:center;justify-content:center;">
      ${pulse}
      <div style="position:relative;width:36px;height:36px;border-radius:9999px;background:#F5B041;border:3px solid #ffffff;box-shadow:0 4px 14px rgba(15,30,51,0.35);display:flex;align-items:center;justify-content:center;">
        ${inner}
      </div>
    </div>`,
  });
}

export function RealDeliveryMap({
  city,
  progress,
  status,
}: {
  city: string;
  progress: number;
  status: string;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const scooterRef = useRef<L.Marker | null>(null);
  const completedLineRef = useRef<L.Polyline | null>(null);
  const route = useMemo(() => getRoutePoints(city), [city]);

  const isDelivered = status === "DELIVERED";
  const isPreparing = status === "PREPARING";

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const map = L.map(containerRef.current, {
      zoomControl: false,
      attributionControl: false,
      scrollWheelZoom: false,
      dragging: true,
    });

    // Free OpenStreetMap street tiles (zero API key, zero watermark)
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
    }).addTo(map);

    const latLngs = route.map((p) => [p.lat, p.lng] as [number, number]);

    // Dashed remaining path
    L.polyline(latLngs, {
      color: "#64748b",
      weight: 4,
      opacity: 0.55,
      dashArray: "6 8",
    }).addTo(map);

    // Solid completed path
    const startPt = interpolateAlongPath(route, progress);
    const completed = L.polyline(
      [
        [route[0].lat, route[0].lng],
        [startPt.lat, startPt.lng],
      ],
      {
        color: isDelivered ? "#10B981" : "#1E3A5F",
        weight: 5,
        opacity: 0.95,
      }
    ).addTo(map);
    completedLineRef.current = completed;

    // Kitchen + Home pins
    L.marker([route[0].lat, route[0].lng], { icon: makeKitchenIcon() }).addTo(map);
    L.marker([route[route.length - 1].lat, route[route.length - 1].lng], {
      icon: makeHomeIcon(isDelivered),
    }).addTo(map);

    // Live scooter marker
    const scooter = L.marker([startPt.lat, startPt.lng], {
      icon: makeScooterIcon(isDelivered, isPreparing),
      zIndexOffset: 500,
    }).addTo(map);
    scooterRef.current = scooter;

    map.fitBounds(L.latLngBounds(latLngs), { padding: [36, 36] });
    mapRef.current = map;

    // Ensure all tiles render properly inside flex/tabbed containers (fixes diagonal blank tiles)
    const resizeTimer = window.setTimeout(() => {
      map.invalidateSize();
      map.fitBounds(L.latLngBounds(latLngs), { padding: [36, 36] });
    }, 180);

    return () => {
      window.clearTimeout(resizeTimer);
      map.remove();
      mapRef.current = null;
      scooterRef.current = null;
      completedLineRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route]);

  // Smoothly update scooter position & completed line when live status advances
  useEffect(() => {
    if (!scooterRef.current || !completedLineRef.current) return;
    const pt = interpolateAlongPath(route, progress);
    scooterRef.current.setLatLng([pt.lat, pt.lng]);
    scooterRef.current.setIcon(makeScooterIcon(isDelivered, isPreparing));

    const segs = route.length - 1;
    const filled: [number, number][] = [];
    for (let i = 0; i <= Math.floor(progress * segs); i++) {
      filled.push([route[i].lat, route[i].lng]);
    }
    filled.push([pt.lat, pt.lng]);
    completedLineRef.current.setLatLngs(filled);
    completedLineRef.current.setStyle({ color: isDelivered ? "#10B981" : "#1E3A5F" });
  }, [route, progress, isDelivered, isPreparing]);

  return (
    <div
      className="relative h-52 w-full overflow-hidden rounded-xl border border-slate-200/80 bg-[#e9edf1] shadow-inner"
      style={{ perspective: "900px" }}
    >
      <div
        className="h-[130%] w-[130%] -ml-[15%] -mt-[12%]"
        style={{
          transform: "rotateX(34deg) rotateZ(-4deg) scale(1.06)",
          transformOrigin: "center center",
        }}
      >
        <div ref={containerRef} className="h-full w-full z-0" />
      </div>
      {/* Subtle atmospheric top horizon vignette for true 3D depth */}
      <div className="pointer-events-none absolute inset-x-0 top-0 h-8 bg-gradient-to-b from-white/55 to-transparent" />
      <span className="pointer-events-none absolute left-2.5 top-2.5 z-[400] rounded-full bg-[#1E3A5F]/90 px-2.5 py-0.5 text-[10px] font-semibold text-[#FAF9F6] shadow">
        {city} · 3D Live
      </span>
    </div>
  );
}
