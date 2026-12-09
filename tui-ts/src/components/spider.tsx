import { For, Show, createMemo } from "solid-js"
import type { ColorInput } from "@opentui/core"
import { useTerminalDimensions } from "@opentui/solid"
import {
  ANIM_COLORS,
  FRAMES,
  isReduceMotion,
  useOneShotReveal,
  useScheduledFrame,
} from "../animations"
import { colors, theme } from "../theme"
import { logoRows, LOGO_WIDTH } from "./logo"

/** Restrained spider-themed working state driven by the live agent phase. */
export type SpiderPhase = "thinking" | "searching" | "reading" | "writing" | "bash"

const PHASE_LABEL: Record<SpiderPhase, string> = {
  thinking: "thinking",
  searching: "searching",
  reading: "reading",
  writing: "writing",
  bash: "running",
}

/**
 * Landing SPIDY wordmark: clean 2-stop red->blue gradient, no duplicate outline,
 * no particle dots. Plays one ~600ms eased reveal on startup, then stays static.
 */
export function SpiderLogoWave(props: { rows: string[]; phase?: SpiderPhase }) {
  const dims = useTerminalDimensions()
  const reduce = () => isReduceMotion(dims().width, dims().height)
  const progress = useOneShotReveal(FRAMES.revealDurationMs, reduce)

  const baseRows = createMemo(() =>
    logoRows(props.rows, {
      accent: theme().accent,
      info: colors().info,
      danger: colors().danger,
      page: colors().page,
      light: theme().mode === "light",
      sweep: null,
      solid: props.rows.length <= 3,
    }),
  )

  const bannerCells = createMemo(() => {
    const p = progress()
    const rows = baseRows()
    const rowCount = rows.length
    const maxCols = Math.max(LOGO_WIDTH, ...rows.map((r) => r.cells.length))
    const revealCol = p >= 1 ? maxCols : Math.floor(p * maxCols)
    const spiderRow = p >= 1 ? -1 : Math.min(rowCount - 1, Math.floor(p * rowCount))

    return rows.map((row, y) =>
      row.cells.map((cell, x) => {
        if (p < 1 && x === revealCol) {
          if (y === spiderRow) {
            return { ch: FRAMES.spiderGlyph, color: ANIM_COLORS.red as ColorInput, bold: false }
          }
          if (y < spiderRow) {
            return { ch: FRAMES.threadVertical, color: ANIM_COLORS.silkDim as ColorInput, bold: false }
          }
        }
        if (p < 1 && x > revealCol) {
          return { ch: " ", color: "" as ColorInput, bold: false }
        }
        if (!cell.ch.trim()) return { ch: cell.ch, color: "" as ColorInput, bold: false }
        return {
          ch: cell.ch,
          color: cell.color as ColorInput,
          bold: cell.ch === "█",
        }
      }),
    )
  })

  return (
    <box flexDirection="column" alignItems="center" flexShrink={0}>
      <For each={bannerCells()}>
        {(row) => (
          <text flexShrink={0}>
            <For each={row}>
              {(cell) => (
                <Show
                  when={cell.bold}
                  fallback={<span style={cell.color ? { fg: cell.color } : {}}>{cell.ch}</span>}
                >
                  <b style={cell.color ? { fg: cell.color } : {}}>{cell.ch}</b>
                </Show>
              )}
            </For>
          </text>
        )}
      </For>
    </box>
  )
}

/** Single-line status bar indicator while agent mode is busy (no particles). */
export function SpiderCorridorBar(props: {
  phase: SpiderPhase
  elapsed: number
  width: number
  tokensPerSecond?: number
}) {
  const dims = useTerminalDimensions()
  const reduce = () => isReduceMotion(dims().width, dims().height)
  const frame = useScheduledFrame(() => true, FRAMES.spinnerMs, reduce)
  const glyph = () => FRAMES.spinner[frame() % FRAMES.spinner.length]!
  const label = () => PHASE_LABEL[props.phase ?? "thinking"]
  const secs = () => (props.elapsed >= 3 ? ` ${Math.floor(props.elapsed)}s` : "")

  return (
    <box flexDirection="row" height={1} gap={1} flexShrink={0}>
      <Show
        when={!reduce()}
        fallback={<text style={{ fg: colors().dim }}>{`${label()}…${secs()}`}</text>}
      >
        <text style={{ fg: ANIM_COLORS.red }}>{glyph()}</text>
        <text style={{ fg: colors().dim }}>{`${label()}${secs()}`}</text>
      </Show>
      <text style={{ fg: colors().faint }}>· esc stop</text>
    </box>
  )
}

/** Single-cell braille spinner + dim phase label; shows elapsed seconds after 3s. */
export function SpiderHeaderSpinner(props: { phase: SpiderPhase; elapsed: number }) {
  const dims = useTerminalDimensions()
  const reduce = () => isReduceMotion(dims().width, dims().height)
  const frame = useScheduledFrame(() => true, FRAMES.spinnerMs, reduce)
  const glyph = () => FRAMES.spinner[frame() % FRAMES.spinner.length]!
  const label = () => PHASE_LABEL[props.phase ?? "thinking"]
  const secs = () => (props.elapsed >= 3 ? ` ${Math.floor(props.elapsed)}s` : "")

  return (
    <box flexDirection="row" height={1} gap={1} alignItems="center" flexShrink={0}>
      <Show
        when={!reduce()}
        fallback={<text style={{ fg: colors().dim }}>{`${label()}…${secs()}`}</text>}
      >
        <text style={{ fg: ANIM_COLORS.red }}>{glyph()}</text>
        <text style={{ fg: colors().dim }}>{`${label()}${secs()}`}</text>
      </Show>
    </box>
  )
}
