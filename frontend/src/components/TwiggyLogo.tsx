"use client";

import React from "react";

/** Minimal geometric emblem: continuous-line bowl/cloche curve + floating gold 4-point star. */
export function TwiggyLogo({
  size = 38,
  className = "",
}: {
  size?: number;
  className?: string;
}) {
  return (
    <div
      className={`inline-flex shrink-0 items-center justify-center rounded-[12px] bg-[#162C47] shadow-sm ring-1 ring-[#F5B041]/35 ${className}`}
      style={{ width: size, height: size }}
      aria-label="Twiggy Genie logo"
    >
      <svg
        width={size * 0.72}
        height={size * 0.72}
        viewBox="0 0 36 36"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        {/* Subtle inner architectural arc */}
        <circle
          cx="18"
          cy="18"
          r="15.2"
          stroke="#F5B041"
          strokeWidth="0.9"
          strokeOpacity="0.28"
        />
        {/* Clean continuous-line bowl / plate curve (forms an abstract 'G' & serving arc) */}
        <path
          d="M9 19.5C9 24.194 13.029 28 18 28C22.971 28 27 24.194 27 19.5"
          stroke="#FAF9F6"
          strokeWidth="2.4"
          strokeLinecap="round"
        />
        {/* Crisp horizon lid bar */}
        <path
          d="M11 19.5H25"
          stroke="#F5B041"
          strokeWidth="2"
          strokeLinecap="round"
        />
        {/* Minimal cloche dome */}
        <path
          d="M12.5 19.5C12.5 16.462 14.962 14 18 14C21.038 14 23.5 16.462 23.5 19.5"
          stroke="#FAF9F6"
          strokeWidth="2.2"
          strokeLinecap="round"
        />
        {/* Signature floating 4-point genie star */}
        <path
          d="M18 5.2L19.1 8.4L22.3 9.5L19.1 10.6L18 13.8L16.9 10.6L13.7 9.5L16.9 8.4L18 5.2Z"
          fill="#F5B041"
        />
      </svg>
    </div>
  );
}
