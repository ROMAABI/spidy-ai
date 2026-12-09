import { Show, createMemo } from "solid-js"
import { useTerminalDimensions } from "@opentui/solid"
import { colors } from "../theme"
import { displayModelName, truncate } from "../format"
import { layoutMode } from "../layout"
import {
  COMPACT_ROWS,
  LOGO_ROWS,
  LOGO_WIDTH,
  TAGLINE,
} from "./logo"
import { SpiderLogoWave } from "./spider"

const COMPACT_GRADIENT = ["#d93848", "#b24b73", "#8a5e9f", "#6270ca", "#3b82f6"] as const

/**
 * Gemini-style home canvas: responsive across wide, medium, and tiny terminals.
 */
export function Landing(props: {
  children: unknown
  model?: string
  connected?: boolean | null
}) {
  const dims = useTerminalDimensions()

  const mode = createMemo(() => layoutMode(dims().width, dims().height))
  const canFitLogo = createMemo(() => dims().width >= LOGO_WIDTH + 4)
  const dotColor = () => {
    if (props.connected === true) return colors().success
    if (props.connected === false) return colors().danger
    return colors().faint
  }
  const modelLabel = createMemo(() => {
    const name = displayModelName(props.model ?? "") || "no model"
    const budget = Math.max(6, dims().width - 12)
    return truncate(name, budget)
  })

  return (
    <box flexGrow={1} minHeight={0} flexDirection="column" backgroundColor={colors().page}>
      <Show
        when={mode() === "wide"}
        fallback={
          <Show
            when={mode() === "medium"}
            fallback={
              <box flexGrow={1} minHeight={0} flexDirection="column" justifyContent="space-between" paddingLeft={1} paddingRight={1}>
                <box flexDirection="row" height={1} flexShrink={0}>
                  <text style={{ fg: colors().text }} truncate>
                    <b>spidy</b>{" "}
                    <span style={{ fg: dotColor() }}>●</span>{" "}
                    <span style={{ fg: colors().muted }}>{modelLabel()}</span>
                  </text>
                </box>
                <box flexDirection="column" flexShrink={0}>
                  {props.children as never}
                </box>
              </box>
            }
          >
            <box
              flexGrow={1}
              minHeight={0}
              flexDirection="column"
              justifyContent="space-between"
              paddingLeft={1}
              paddingRight={1}
            >
              <box flexDirection="row" height={1} flexShrink={0}>
                <text style={{ fg: colors().text }} truncate>
                  <b>spidy</b>{" "}
                  <span style={{ fg: dotColor() }}>●</span>{" "}
                  <span style={{ fg: colors().muted }}>{modelLabel()}</span>
                </text>
              </box>
              <box flexDirection="column" alignItems="center" justifyContent="center" flexGrow={1} minHeight={0}>
                <Show when={dims().height >= 18}>
                  <CompactWordmark />
                </Show>
                <Show when={dims().height >= 16}>
                  <text marginTop={dims().height >= 18 ? 1 : 0} flexShrink={0} style={{ fg: colors().dim }} truncate>
                    {TAGLINE}
                  </text>
                </Show>
                <box paddingTop={1} alignItems="center" flexShrink={0} width="100%">
                  {props.children as never}
                </box>
              </box>
              <box height={0} flexShrink={0} />
            </box>
          </Show>
        }
      >
        <box
          flexGrow={1}
          minHeight={0}
          flexDirection="column"
          alignItems="center"
          justifyContent="center"
          paddingLeft={2}
          paddingRight={2}
        >
          <Show when={canFitLogo()} fallback={<CompactWordmark />}>
            <SpiderLogoWave
              rows={LOGO_ROWS}
              phase="thinking"
            />
          </Show>

          <text marginTop={1} flexShrink={0} style={{ fg: colors().dim }}>
            {TAGLINE}
          </text>

          <text marginTop={1} flexShrink={0}>
            <b style={{ fg: colors().text }}>Where should we start?</b>
          </text>

          <box paddingTop={1} alignItems="center" flexShrink={0}>
            {props.children as never}
          </box>
        </box>
      </Show>
    </box>
  )
}

/** Compact gradient fallback wordmark when the full ASCII logo is hidden. */
function CompactWordmark() {
  const letters = ["S", "P", "I", "D", "Y"]
  return (
    <text flexShrink={0}>
      {letters.map((ch, i) => (
        <b style={{ fg: COMPACT_GRADIENT[i] }}>{ch}</b>
      ))}
    </text>
  )
}
