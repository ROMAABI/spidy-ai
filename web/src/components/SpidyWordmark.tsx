import { useCallback, useEffect, useRef } from "react";

/**
 * The SPIDY voice-assistant wordmark from the design reference: per-letter
 * rose→magenta→indigo gradient, glass rim, and a diagonal specular sweep.
 */

interface SpidyWordmarkProps {
  className?: string;
  autoShimmer?: boolean;
}

export function SpidyWordmark({ className = "", autoShimmer = true }: SpidyWordmarkProps) {
  const shimmerRef = useRef<SVGGElement | null>(null);
  const frameRef = useRef<number | null>(null);

  const triggerShimmer = useCallback(() => {
    const group = shimmerRef.current;
    if (!group) return;
    if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);

    const startX = -180;
    const endX = 640;
    const duration = 900;
    const startTime = performance.now();

    const animate = (now: number) => {
      const progress = Math.min((now - startTime) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      const x = startX + (endX - startX) * eased;
      group.setAttribute("transform", `translate(${x.toFixed(1)}, 0) skewX(-24)`);
      if (progress < 1) {
        frameRef.current = requestAnimationFrame(animate);
      } else {
        group.setAttribute("transform", `translate(${startX}, 0) skewX(-24)`);
        frameRef.current = null;
      }
    };
    frameRef.current = requestAnimationFrame(animate);
  }, []);

  useEffect(() => {
    let timer: number | undefined;
    if (autoShimmer) timer = window.setTimeout(triggerShimmer, 220);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "r" || event.key === "R") triggerShimmer();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      if (timer) window.clearTimeout(timer);
      window.removeEventListener("keydown", onKey);
      if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
    };
  }, [autoShimmer, triggerShimmer]);

  return (
    <button
      type="button"
      onClick={triggerShimmer}
      aria-label="Spidy — replay shimmer"
      className={`relative block cursor-pointer select-none ${className}`}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-6 left-1/2 h-[110px] w-[82%] -translate-x-1/2 rounded-full opacity-30 blur-3xl"
        style={{
          background: "linear-gradient(90deg, #f43f5e 0%, #c026d3 50%, #4f46e5 100%)",
        }}
      />
      <svg
        viewBox="0 0 460 88"
        className="relative h-auto w-full overflow-visible drop-shadow-[0_12px_28px_rgba(0,0,0,0.65)]"
        role="img"
        aria-label="SPIDY"
      >
        <defs>
          <linearGradient id="spidy-letter-grad" gradientUnits="objectBoundingBox" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#f43f5e" />
            <stop offset="48%" stopColor="#c026d3" />
            <stop offset="100%" stopColor="#4f46e5" />
          </linearGradient>
          <linearGradient id="spidy-rim-grad" x1="0%" y1="0%" x2="0%" y2="100%">
            <stop offset="0%" stopColor="rgba(255,255,255,0.38)" />
            <stop offset="50%" stopColor="rgba(255,255,255,0.08)" />
            <stop offset="100%" stopColor="rgba(255,255,255,0.02)" />
          </linearGradient>
          <linearGradient id="spidy-shimmer-beam" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="130" y2="0">
            <stop offset="0%" stopColor="rgba(255,255,255,0)" />
            <stop offset="45%" stopColor="rgba(255,255,255,0.72)" />
            <stop offset="50%" stopColor="rgba(255,255,255,0.95)" />
            <stop offset="55%" stopColor="rgba(255,255,255,0.72)" />
            <stop offset="100%" stopColor="rgba(255,255,255,0)" />
          </linearGradient>

          <g id="spidy-letters">
            <path fill="url(#spidy-letter-grad)" d="M 24 12 H 84 L 92 20 V 26 H 32 L 28 30 V 36 L 32 40 H 84 L 92 48 V 68 L 84 76 H 24 L 16 68 V 62 H 76 L 80 58 V 52 L 76 48 H 24 L 16 40 V 20 Z" />
            <path fill="url(#spidy-letter-grad)" fillRule="evenodd" d="M 114 12 H 178 L 186 20 V 44 L 178 52 H 130 V 76 H 114 Z M 130 25 V 39 H 170 L 172 37 V 27 L 170 25 Z" />
            <path fill="url(#spidy-letter-grad)" d="M 208 12 H 226 V 76 H 208 Z" />
            <path fill="url(#spidy-letter-grad)" fillRule="evenodd" d="M 250 12 H 312 L 324 24 V 64 L 312 76 H 250 Z M 266 26 V 62 H 304 L 308 58 V 30 L 304 26 Z" />
            <path fill="url(#spidy-letter-grad)" d="M 344 12 H 362 L 392 42 L 422 12 H 440 L 400 52 V 76 H 384 V 52 Z" />
          </g>

          <clipPath id="spidy-letters-clip">
            <path d="M 24 12 H 84 L 92 20 V 26 H 32 L 28 30 V 36 L 32 40 H 84 L 92 48 V 68 L 84 76 H 24 L 16 68 V 62 H 76 L 80 58 V 52 L 76 48 H 24 L 16 40 V 20 Z" />
            <path fillRule="evenodd" d="M 114 12 H 178 L 186 20 V 44 L 178 52 H 130 V 76 H 114 Z M 130 25 V 39 H 170 L 172 37 V 27 L 170 25 Z" />
            <path d="M 208 12 H 226 V 76 H 208 Z" />
            <path fillRule="evenodd" d="M 250 12 H 312 L 324 24 V 64 L 312 76 H 250 Z M 266 26 V 62 H 304 L 308 58 V 30 L 304 26 Z" />
            <path d="M 344 12 H 362 L 392 42 L 422 12 H 440 L 400 52 V 76 H 384 V 52 Z" />
          </clipPath>
        </defs>

        <use href="#spidy-letters" />
        <g clipPath="url(#spidy-letters-clip)">
          <path
            d="M 24 12 H 84 L 92 20 V 26 H 32 L 28 30 V 36 L 32 40 H 84 L 92 48 V 68 L 84 76 H 24 L 16 68 V 62 H 76 L 80 58 V 52 L 76 48 H 24 L 16 40 V 20 Z M 114 12 H 178 L 186 20 V 44 L 178 52 H 130 V 76 H 114 Z M 208 12 H 226 V 76 H 208 Z M 250 12 H 312 L 324 24 V 64 L 312 76 H 250 Z M 344 12 H 362 L 392 42 L 422 12 H 440 L 400 52 V 76 H 384 V 52 Z"
            fill="none"
            stroke="url(#spidy-rim-grad)"
            strokeWidth="1.2"
          />
          <g ref={shimmerRef} transform="translate(-180, 0) skewX(-24)">
            <rect x="0" y="-10" width="130" height="110" fill="url(#spidy-shimmer-beam)" />
          </g>
        </g>
      </svg>
    </button>
  );
}

export function SpidyStatusLine({ className = "" }: { className?: string }) {
  return (
    <p className={`flex items-center justify-center gap-3 font-mono text-[11px] tracking-[0.26em] text-zinc-400 sm:text-[13px] ${className}`}>
      <span>ai voice assistant</span>
      <span className="text-zinc-600">·</span>
      <span className="inline-flex items-center gap-2 text-zinc-300">
        <span className="live-dot inline-block h-1.5 w-1.5 rounded-full bg-emerald-400" />
        <span>online</span>
      </span>
    </p>
  );
}
