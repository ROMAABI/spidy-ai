import { afterEach, describe, expect, test } from "bun:test"
import { testRender } from "@opentui/solid"
import { ANIM_COLORS, FRAMES, easeOutCubic, isReduceMotion, subscribeScheduler } from "./animations"
import { App } from "./app"
import { createChat } from "./chat"
import { SpiderHeaderSpinner, SpiderLogoWave } from "./components/spider"
import { LOGO_ROWS } from "./components/logo"

describe("animations", () => {
  const prevEnv = process.env.SPIDY_REDUCE_MOTION
  afterEach(() => {
    if (prevEnv === undefined) delete process.env.SPIDY_REDUCE_MOTION
    else process.env.SPIDY_REDUCE_MOTION = prevEnv
  })

  test("easeOutCubic starts fast and slows down", () => {
    expect(easeOutCubic(0)).toBe(0)
    expect(easeOutCubic(0.5)).toBeCloseTo(0.875, 4)
    expect(easeOutCubic(1)).toBe(1)
  })

  test("isReduceMotion respects SPIDY_REDUCE_MOTION=1 and tiny terminals", () => {
    delete process.env.SPIDY_REDUCE_MOTION
    expect(isReduceMotion(80, 24)).toBe(false)
    expect(isReduceMotion(39, 24)).toBe(true)
    expect(isReduceMotion(80, 11)).toBe(true)
    process.env.SPIDY_REDUCE_MOTION = "1"
    expect(isReduceMotion(120, 40)).toBe(true)
  })

  test("shared scheduler unsubscribes cleanly", () => {
    let calls = 0
    const unsub = subscribeScheduler(() => {
      calls += 1
    })
    unsub()
    expect(calls).toBe(0)
    expect(ANIM_COLORS.red).toBe("#d93848")
    expect(ANIM_COLORS.blue).toBe("#3b82f6")
  })

  test("startup reveal finishes to static SPIDY logo and reduce-motion is instant", async () => {
    process.env.SPIDY_REDUCE_MOTION = "1"
    const setup = await testRender(() => <SpiderLogoWave rows={LOGO_ROWS} />, { width: 60, height: 10 })
    await setup.renderOnce()
    const frame = setup.captureCharFrame()
    expect(frame).toContain("███████╗")
    expect(frame).not.toContain(FRAMES.spiderGlyph)
    setup.renderer.destroy()
  })

  test("thinking spinner renders braille in normal mode, static in reduce-motion, and shows elapsed >= 3s", async () => {
    delete process.env.SPIDY_REDUCE_MOTION
    const s1 = await testRender(() => <SpiderHeaderSpinner phase="thinking" elapsed={4.2} />, { width: 40, height: 14 })
    await s1.renderOnce()
    const f1 = s1.captureCharFrame()
    expect(f1).toContain("⠋")
    expect(f1).toContain("thinking 4s")
    s1.renderer.destroy()

    process.env.SPIDY_REDUCE_MOTION = "1"
    const s2 = await testRender(() => <SpiderHeaderSpinner phase="thinking" elapsed={1.0} />, { width: 40, height: 3 })
    await s2.renderOnce()
    const f2 = s2.captureCharFrame()
    expect(f2).toContain("thinking…")
    expect(f2).not.toContain("⠋")
    s2.renderer.destroy()
  })

  test("resizing App across wide, medium, tiny keeps clean output with zero particle dots", async () => {
    delete process.env.SPIDY_REDUCE_MOTION
    const chat = createChat({ health: async () => ({ status: "ok", app: "spidy" }) } as never)
    const setup = await testRender(() => <App chat={chat} />, { width: 120, height: 30 })
    for (const [w, h] of [[120, 30], [60, 20], [30, 8], [120, 30]] as const) {
      setup.resize(w, h)
      await setup.renderOnce()
      const frame = setup.captureCharFrame()
      const lines = frame.split("\n").filter((l, i) => i < h || l.length > 0)
      expect(lines.length).toBe(h)
      for (const l of lines) expect(l.length).toBe(w)
      expect(frame).not.toContain("⣀⣀⣀")
    }
    setup.renderer.destroy()
  })
})
