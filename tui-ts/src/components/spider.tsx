import { For, Show, createMemo, createSignal, onCleanup } from "solid-js"
import type { ColorInput } from "@opentui/core"
import { colors, theme } from "../theme"
import { logoRows, LOGO_WIDTH } from "./logo"

/** Spider-themed working animation driven by the live agent phase. */
export type SpiderPhase = "thinking" | "searching" | "reading" | "writing" | "bash"

export const SPIDER_PHASE_COLOR: Record<SpiderPhase, string> = {
  thinking: "#00E5FF",
  searching: "#FFB852",
  reading: "#FFB8FF",
  writing: "#FFD700",
  bash: "#FF3B30",
}

const PHASE_LABEL: Record<SpiderPhase, string> = {
  thinking: "thinking",
  searching: "searching the web",
  reading: "reading pages",
  writing: "writing answer",
  bash: "running tool",
}

const RED = "#e23636"
const SILK = "#d7e4ff"
const SILK_DIM = "#394255"
const WING = "#cfe6ff"

/** Small braille canvas: 2x4 dots per cell. */
class Braille {
  private bits: number[]
  private cols: string[]
  constructor(readonly w: number, readonly h: number) {
    this.bits = new Array(w * h).fill(0)
    this.cols = new Array(w * h).fill("")
  }

  plot(x: number, y: number, color: string) {
    x = Math.round(x)
    y = Math.round(y)
    if (x < 0 || y < 0 || x >= this.w * 2 || y >= this.h * 4) return
    const bit = (x & 1) === 0
      ? [0x01, 0x02, 0x04, 0x40][y & 3]!
      : [0x08, 0x10, 0x20, 0x80][y & 3]!
    const i = (y >> 2) * this.w + (x >> 1)
    this.bits[i]! |= bit
    this.cols[i] = color
  }

  rows(): Array<Array<{ ch: string; color: string }>> {
    const out: Array<Array<{ ch: string; color: string }>> = []
    for (let r = 0; r < this.h; r++) {
      const row: Array<{ ch: string; color: string }> = []
      for (let c = 0; c < this.w; c++) {
        const i = r * this.w + c
        row.push({
          ch: this.bits[i] ? String.fromCodePoint(0x2800 + this.bits[i]!) : " ",
          color: this.cols[i] || "",
        })
      }
      out.push(row)
    }
    return out
  }
}

function drawSpider(b: Braille, cx: number, cy: number, tick: number, color: string) {
  for (let dy = -2; dy <= 2; dy++) {
    for (let dx = -3; dx <= 3; dx++) {
      if ((dx / 3) ** 2 + (dy / 2) ** 2 <= 1) b.plot(cx + dx, cy + dy, color)
    }
  }
  b.plot(cx + 3, cy - 1, "#ffffff")
  b.plot(cx + 3, cy, "#ffffff")
  for (let i = 0; i < 4; i++) {
    const y = cy + i - 2
    const swing = Math.round(Math.sin(tick * 0.5 + i))
    b.plot(cx - 3 - i, y + swing, color)
    b.plot(cx + 3 + i, y - swing, color)
  }
}

function drawFly(b: Braille, x: number, y: number, tick: number, color: string) {
  const flap = tick % 2
  b.plot(x, y, color)
  b.plot(x + 1, y, color)
  b.plot(x, y - 1 - flap, WING)
  b.plot(x + 1, y - 1 - flap, WING)
}

export function useSpiderTick(intervalMs = 80) {
  const [tick, setTick] = createSignal(0)
  const timer = setInterval(() => setTick((value) => value + 1), intervalMs)
  onCleanup(() => clearInterval(timer))
  return tick
}

/** Landing: the SPIDY banner with a silk-lit shimmer and a spider below it. */
export function SpiderLogoWave(props: { rows: string[]; phase?: SpiderPhase }) {
  const tick = useSpiderTick(80)
  const phase = () => props.phase ?? "thinking"
  const color = () => SPIDER_PHASE_COLOR[phase()]

  // Rebuild the banner using the real cell index for the shimmer band.
  const bannerCells = createMemo(() => {
    const sweep = ((tick() * 1.6) % (LOGO_WIDTH + 12)) - 6
    const base = logoRows(props.rows, {
      accent: theme().accent,
      info: colors().info,
      danger: colors().danger,
      page: colors().page,
      light: theme().mode === "light",
      sweep: null,
      solid: props.rows.length <= 3,
    })
    return base.map((row) =>
      row.cells.map((cell, x) => {
        if (!cell.ch.trim()) return { ch: cell.ch, color: "" as ColorInput, bold: false }
        const lit = Math.abs(x - sweep) < 3
        return {
          ch: cell.ch,
          color: (lit ? "#ffffff" : cell.color) as ColorInput,
          bold: lit || cell.ch === "█",
        }
      }),
    )
  })
  const strip = createMemo(() => {
    const b = new Braille(LOGO_WIDTH, 2)
    const px = Math.floor((tick() * 0.8) % (LOGO_WIDTH + 18)) - 9
    for (let x = 0; x < LOGO_WIDTH; x++) b.plot(x, 7, x < px ? SILK : SILK_DIM)
    drawSpider(b, px, 3, tick(), RED)
    drawFly(b, px + 13, 3, tick(), color())
    return b.rows()
  })

  return (
    <box flexDirection="column" alignItems="center" flexShrink={0}>
      <For each={bannerCells()}>
        {(row) => (
          <text flexShrink={0}>
            <For each={row}>
              {(cell) => (
                <Show when={cell.bold} fallback={<span style={cell.color ? { fg: cell.color } : {}}>{cell.ch}</span>}>
                  <b style={cell.color ? { fg: cell.color } : {}}>{cell.ch}</b>
                </Show>
              )}
            </For>
          </text>
        )}
      </For>
      <box flexDirection="row" marginTop={1} height={2} flexShrink={0}>
        <For each={strip()}>
          {(row) => (
            <text flexShrink={0}>
              <For each={row}>
                {(cell) => <span style={cell.color ? { fg: cell.color } : {}}>{cell.ch}</span>}
              </For>
            </text>
          )}
        </For>
      </box>
    </box>
  )
}

/** Two-row silk bar above the composer while agent mode is busy. */
export function SpiderCorridorBar(props: {
  phase: SpiderPhase
  elapsed: number
  width: number
  tokensPerSecond?: number
}) {
  const tick = useSpiderTick(70)
  const cols = Math.max(20, Math.floor(props.width / 2))
  const phase = () => props.phase ?? "thinking"
  const cells = createMemo(() => {
    const b = new Braille(cols, 2)
    const px = Math.floor((tick() * 1.2) % (cols * 2 + 24)) - 12
    for (let x = 0; x < cols * 2; x++) b.plot(x, 7, x < px ? SILK : SILK_DIM)
    drawSpider(b, px, 3, tick(), RED)
    drawFly(b, px + 16, 3, tick(), SPIDER_PHASE_COLOR[phase()])
    if (phase() === "bash" && tick() % 4 < 2) {
      for (let x = px + 3; x < px + 16; x += 2) b.plot(x, 3, "#e8f1ff")
    }
    return b.rows()
  })

  return (
    <box flexDirection="column" height={2} flexShrink={0}>
      <For each={cells()}>
        {(row) => (
          <text flexShrink={0}>
            <For each={row}>
              {(cell) => <span style={cell.color ? { fg: cell.color } : {}}>{cell.ch}</span>}
            </For>
          </text>
        )}
      </For>
    </box>
  )
}

/** Compact hanging spider + phase text for a streaming message header. */
export function SpiderHeaderSpinner(props: { phase: SpiderPhase; elapsed: number }) {
  const tick = useSpiderTick(90)
  const phase = () => props.phase ?? "thinking"
  const cells = createMemo(() => {
    const b = new Braille(9, 1)
    for (let y = 0; y < 3; y++) b.plot(7, y, SILK)
    drawSpider(b, 7, 3, tick(), RED)
    return b.rows()[0]!
  })
  const label = () => PHASE_LABEL[phase()]

  return (
    <box flexDirection="row" height={1} gap={1} alignItems="center" flexShrink={0}>
      <text>
        <For each={cells()}>
          {(cell) => <span style={cell.color ? { fg: cell.color } : {}}>{cell.ch}</span>}
        </For>
      </text>
      <text style={{ fg: SPIDER_PHASE_COLOR[phase()] }}>
        <b>{label()}</b>
      </text>
      <text style={{ fg: colors().muted }}>· {props.elapsed.toFixed(1)}s</text>
    </box>
  )
}
