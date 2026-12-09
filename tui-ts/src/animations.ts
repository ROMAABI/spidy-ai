/**
 * Restrained, spider-themed animation system with a single shared frame scheduler.
 * Zero decorative background loops; every animation reflects active state.
 */

import { createSignal, onCleanup } from "solid-js"
import { layoutMode } from "./layout"

/** Max 2 accent colours (cyberpunk red + blue) plus neutral grey silk. */
export const ANIM_COLORS = {
  red: "#d93848",
  blue: "#3b82f6",
  silk: "#9ca3af",
  silkDim: "#4b5563",
} as const

/** Named frame sets for easy tuning. Plain unicode only (no emoji). */
export const FRAMES = {
  spinner: ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"] as const,
  spinnerMs: 100,
  revealMs: 35,
  revealDurationMs: 600,
  spiderGlyph: "╬",
  threadVertical: "│",
  toolThread: ["", "─", "──", "───", "────", "─────"] as const,
  toolThreadMs: 120,
  voiceIdle: "·",
  voiceRings: ["·", "◦", "○", "◎", "○", "◦"] as const,
  voiceMs: 150,
  cursor: "█",
} as const

/** Fast start, slow end easing for startup reveal (never linear). */
export function easeOutCubic(t: number): number {
  const clamped = Math.max(0, Math.min(1, t))
  return 1 - (1 - clamped) ** 3
}

/** True when motion should be disabled (env flag or tiny terminal). */
export function isReduceMotion(cols = 80, rows = 24): boolean {
  if (process.env.SPIDY_REDUCE_MOTION === "1") return true
  return layoutMode(cols, rows) === "tiny"
}

/** Single shared frame scheduler: one 50ms timer only while subscribers exist. */
const TICK_MS = 50
type Listener = (now: number) => void
const listeners = new Set<Listener>()
let sharedTimer: ReturnType<typeof setInterval> | undefined

function ensureTimer() {
  if (sharedTimer || listeners.size === 0) return
  sharedTimer = setInterval(() => {
    const now = Date.now()
    for (const fn of listeners) fn(now)
  }, TICK_MS)
}

function stopTimerIfIdle() {
  if (listeners.size === 0 && sharedTimer) {
    clearInterval(sharedTimer)
    sharedTimer = undefined
  }
}

export function subscribeScheduler(fn: Listener): () => void {
  listeners.add(fn)
  ensureTimer()
  return () => {
    listeners.delete(fn)
    stopTimerIfIdle()
  }
}

/**
 * Subscribe a component to the shared scheduler at `stepMs` cadence.
 * Automatically unsubscribes on cleanup or when `active()` is false.
 */
export function useScheduledFrame(
  active: () => boolean,
  stepMs: number,
  reduceMotion: () => boolean = () => isReduceMotion(),
): () => number {
  const [frame, setFrame] = createSignal(0)
  let lastStep = Date.now()

  const unsub = subscribeScheduler((now) => {
    if (!active() || reduceMotion()) return
    if (now - lastStep >= stepMs) {
      lastStep = now
      setFrame((f) => f + 1)
    }
  })

  onCleanup(unsub)
  return frame
}

/**
 * One-shot startup progress [0..1] over `durationMs` with easeOutCubic.
 * Resolves immediately to 1 in reduce-motion mode and stops ticking once done.
 */
export function useOneShotReveal(
  durationMs: number = FRAMES.revealDurationMs,
  reduceMotion: () => boolean = () => isReduceMotion(),
): () => number {
  const [progress, setProgress] = createSignal(reduceMotion() ? 1 : 0)
  if (reduceMotion()) return progress

  const startedAt = Date.now()
  let unsub: (() => void) | undefined
  unsub = subscribeScheduler((now) => {
    if (reduceMotion()) {
      setProgress(1)
      unsub?.()
      unsub = undefined
      return
    }
    const raw = (now - startedAt) / durationMs
    if (raw >= 1) {
      setProgress(1)
      unsub?.()
      unsub = undefined
    } else {
      setProgress(easeOutCubic(raw))
    }
  })

  onCleanup(() => {
    unsub?.()
    unsub = undefined
  })
  return progress
}
