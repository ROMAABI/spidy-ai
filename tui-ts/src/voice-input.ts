/**
 * Voice input controller: local PipeWire/ALSA recording + lazy persistent
 * connection to the `astra-voice` MCP server (`voice_transcribe`).
 */

import { spawn, type ChildProcess } from "node:child_process"
import { appendFileSync, existsSync, mkdirSync, openSync, readFileSync, readSync, closeSync, statSync, unlinkSync } from "node:fs"
import { homedir, tmpdir } from "node:os"
import { join } from "node:path"
import { createSignal } from "solid-js"
import { FRAMES, isReduceMotion, subscribeScheduler } from "./animations"

export type VoiceState = "idle" | "connecting" | "recording" | "processing" | "error"

export interface VoiceControllerDeps {
  /** Override MCP server command (useful in tests). */
  mcpCommand?: string[]
  /** Override recorder command builder (useful in tests). */
  recorderCmd?: (wavPath: string) => { cmd: string; args: string[] }
  /** Auto-send transcript (defaults to SPIDY_VOICE_AUTOSEND !== "0"). */
  autoSend?: () => boolean
  /** Callback when a transcript is ready to send or place in input. */
  onTranscript: (text: string, autoSend: boolean) => void
}

const MAX_RECORD_MS = 120_000
const ERROR_CLEAR_MS = 4_000
const MCP_TIMEOUT_MS = 20_000
const METER_CHARS = ["▁", "▂", "▃", "▄", "▅", "▆", "▇", "█"] as const
const DEFAULT_ASTRA_SCRIPT = join(homedir(), ".local", "share", "astra-voice", "server.js")

function voiceLog(stage: string, detail: string): void {
  if (process.env.SPIDY_DEBUG !== "1") return
  try {
    const cacheHome = process.env.XDG_CACHE_HOME || join(homedir(), ".cache")
    const dir = join(cacheHome, "spidy")
    mkdirSync(dir, { recursive: true })
    appendFileSync(join(dir, "voice.log"), `${new Date().toISOString()} [${stage}] ${detail}\n`)
  } catch {}
}

/** Discover `astra-voice` (or `asta`) command from opencode/spidy MCP config. */
export function resolveAstaCommand(): string[] | null {
  const candidates = [
    join(process.cwd(), ".spidy", "mcp.json"),
    join(homedir(), ".config", "spidy", "mcp.json"),
    join(homedir(), ".config", "opencode", "opencode.json"),
  ]
  for (const file of candidates) {
    try {
      if (!existsSync(file)) continue
      const parsed = JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>
      const servers =
        (parsed.mcpServers as Record<string, unknown> | undefined) ??
        ((parsed.mcp as Record<string, unknown> | undefined)?.servers as Record<string, unknown> | undefined)
      if (!servers) continue
      for (const key of ["astra-voice", "asta", "astra"]) {
        const entry = servers[key] as { command?: string | string[]; args?: string[] } | undefined
        if (!entry?.command) continue
        if (Array.isArray(entry.command)) return entry.command.map(String)
        return [String(entry.command), ...(entry.args ?? []).map(String)]
      }
    } catch {
      // Ignore malformed config and keep checking.
    }
  }
  if (existsSync(DEFAULT_ASTRA_SCRIPT)) return ["node", DEFAULT_ASTRA_SCRIPT]
  return null
}

/** Persistent lazy JSON-RPC stdio client for an MCP server. */
class McpStdioClient {
  private proc: ChildProcess | null = null
  private nextId = 1
  private buf = ""
  private pending = new Map<number, { resolve: (v: unknown) => void; reject: (e: Error) => void }>()
  private readyPromise: Promise<void> | null = null
  private onUnexpectedExit?: (reason: string) => void

  constructor(private readonly cmd: string[], onUnexpectedExit?: (reason: string) => void) {
    this.onUnexpectedExit = onUnexpectedExit
  }

  isAlive(): boolean {
    return this.proc !== null && this.proc.exitCode === null && !this.proc.killed
  }

  async ensureConnected(): Promise<void> {
    if (this.isAlive() && this.readyPromise) return this.readyPromise
    this.dispose()
    this.readyPromise = this.start()
    return this.readyPromise
  }

  private async start(): Promise<void> {
    const [bin, ...args] = this.cmd
    if (!bin) throw new Error("asta not configured")
    const proc = spawn(bin, args, { stdio: ["pipe", "pipe", "pipe"] })
    this.proc = proc
    this.buf = ""

    proc.stdout?.on("data", (chunk: Buffer) => {
      this.buf += chunk.toString("utf8")
      let idx: number
      while ((idx = this.buf.indexOf("\n")) !== -1) {
        const line = this.buf.slice(0, idx).trim()
        this.buf = this.buf.slice(idx + 1)
        if (!line) continue
        try {
          const msg = JSON.parse(line) as { id?: number; result?: unknown; error?: { message?: string } }
          if (typeof msg.id === "number" && this.pending.has(msg.id)) {
            const entry = this.pending.get(msg.id)!
            this.pending.delete(msg.id)
            if (msg.error) entry.reject(new Error(msg.error.message || "asta error"))
            else entry.resolve(msg.result)
          }
        } catch {
          // Ignore non-JSON lines on stdout.
        }
      }
    })

    const failAll = (reason: string) => {
      for (const [, entry] of this.pending) entry.reject(new Error(reason))
      this.pending.clear()
      this.proc = null
      this.readyPromise = null
      this.onUnexpectedExit?.(reason)
    }

    proc.on("error", () => failAll("asta not reachable"))
    proc.on("exit", (code) => {
      if (this.proc === proc) failAll(code === 0 ? "asta closed" : "asta not reachable")
    })

    await this.request("initialize", {
      protocolVersion: "2024-11-05",
      capabilities: {},
      clientInfo: { name: "spidy-tui", version: "1.0.0" },
    })
    this.notify("notifications/initialized")
  }

  private notify(method: string, params?: Record<string, unknown>) {
    if (!this.proc?.stdin?.writable) return
    this.proc.stdin.write(`${JSON.stringify({ jsonrpc: "2.0", method, ...(params ? { params } : {}) })}\n`)
  }

  private request(method: string, params: Record<string, unknown>, timeoutMs = MCP_TIMEOUT_MS): Promise<unknown> {
    return new Promise((resolve, reject) => {
      if (!this.proc?.stdin?.writable) {
        reject(new Error("asta not reachable"))
        return
      }
      const id = this.nextId++
      const timer = setTimeout(() => {
        if (this.pending.delete(id)) reject(new Error("asta timed out"))
      }, timeoutMs)
      this.pending.set(id, {
        resolve: (v) => {
          clearTimeout(timer)
          resolve(v)
        },
        reject: (e) => {
          clearTimeout(timer)
          reject(e)
        },
      })
      const payload = `${JSON.stringify({ jsonrpc: "2.0", id, method, params })}\n`
      if (method === "tools/call") voiceLog("b.mcp_req", `tool=${String(params.name)} bytes=${payload.length}`)
      this.proc.stdin.write(payload)
    })
  }

  async callTool(name: string, args: Record<string, unknown>): Promise<string> {
    await this.ensureConnected()
    const res = (await this.request("tools/call", { name, arguments: args })) as {
      content?: Array<{ type?: string; text?: string }>
    }
    voiceLog("c.mcp_raw", JSON.stringify(res).slice(0, 500))
    const text = res?.content?.map((c) => c.text ?? "").join(" ").trim() ?? ""
    if (!text) return ""
    try {
      const parsed = JSON.parse(text) as { ok?: boolean; text?: string; error?: string }
      if (parsed.ok === false) throw new Error(parsed.error || "transcription failed")
      if (typeof parsed.text === "string") return parsed.text.trim()
    } catch (err) {
      if (err instanceof SyntaxError) return text.trim()
      throw err
    }
    return text.trim()
  }

  dispose() {
    const p = this.proc
    this.proc = null
    this.readyPromise = null
    for (const [, entry] of this.pending) entry.reject(new Error("asta disconnected"))
    this.pending.clear()
    if (p && p.exitCode === null && !p.killed) {
      try { p.kill("SIGTERM") } catch {}
    }
  }
}

/** Read normalized RMS [0..1] from the tail of a growing 16-bit PCM wav file. */
function readWavLevel(wavPath: string): number {
  try {
    const st = statSync(wavPath)
    if (st.size <= 44) return 0
    const len = Math.min(1600, st.size - 44)
    const fd = openSync(wavPath, "r")
    const buf = Buffer.allocUnsafe(len)
    readSync(fd, buf, 0, len, st.size - len)
    closeSync(fd)
    let sumSq = 0
    const samples = Math.floor(len / 2)
    for (let i = 0; i < samples * 2; i += 2) {
      const s = buf.readInt16LE(i) / 32768
      sumSq += s * s
    }
    const rms = Math.sqrt(sumSq / Math.max(1, samples))
    return Math.min(1, rms * 4.5)
  } catch {
    return 0
  }
}

export function formatElapsedMMSS(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const m = Math.floor(total / 60)
  const s = total % 60
  return `${m}:${s < 10 ? "0" : ""}${s}`
}

export function createVoiceController(deps: VoiceControllerDeps) {
  const [state, setState] = createSignal<VoiceState>("idle")
  const [elapsedSec, setElapsedSec] = createSignal(0)
  const [errorMsg, setErrorMsg] = createSignal("")
  const [meterHistory, setMeterHistory] = createSignal<number[]>([0, 0, 0, 0, 0])
  const [spinnerFrame, setSpinnerFrame] = createSignal(0)

  let mcp: McpStdioClient | null = null
  let recorder: ChildProcess | null = null
  let wavPath: string | null = null
  let startedAt = 0
  let errorAt = 0
  let lastMeterAt = 0
  let lastSpinAt = 0
  let cancelling = false
  let unsubScheduler: (() => void) | null = null

  const cleanupFile = (path: string | null) => {
    if (!path) return
    try {
      if (existsSync(path)) unlinkSync(path)
    } catch {}
  }

  const stopRecorderProcess = (): Promise<void> => {
    const proc = recorder
    recorder = null
    if (!proc || proc.exitCode !== null || proc.killed) return Promise.resolve()
    return new Promise((resolve) => {
      const done = () => resolve()
      proc.once("exit", done)
      try { proc.kill("SIGTERM") } catch { resolve(); return }
      setTimeout(() => {
        if (proc.exitCode === null && !proc.killed) {
          try { proc.kill("SIGKILL") } catch {}
        }
        resolve()
      }, 800).unref?.()
    })
  }

  const ensureScheduler = () => {
    if (unsubScheduler) return
    unsubScheduler = subscribeScheduler((now) => {
      const st = state()
      if (st === "idle") {
        unsubScheduler?.()
        unsubScheduler = null
        return
      }
      if (st === "error") {
        if (now - errorAt >= ERROR_CLEAR_MS) {
          setErrorMsg("")
          setState("idle")
        }
        return
      }
      if (st === "recording") {
        const ms = now - startedAt
        setElapsedSec(Math.floor(ms / 1000))
        if (ms >= MAX_RECORD_MS) {
          void stopAndSend()
          return
        }
        if (now - lastMeterAt >= 120) {
          lastMeterAt = now
          const lvl = wavPath ? readWavLevel(wavPath) : 0
          setMeterHistory((prev) => [...prev.slice(1), lvl])
        }
        return
      }
      if (st === "processing" && now - lastSpinAt >= FRAMES.spinnerMs) {
        lastSpinAt = now
        setSpinnerFrame((f) => f + 1)
      }
    })
  }

  const setError = (msg: string) => {
    stopRecorderProcess()
    cleanupFile(wavPath)
    wavPath = null
    errorAt = Date.now()
    setErrorMsg(msg)
    setState("error")
    ensureScheduler()
  }

  const spawnRecorder = (targetPath: string): ChildProcess => {
    if (deps.recorderCmd) {
      const { cmd, args } = deps.recorderCmd(targetPath)
      return spawn(cmd, args, { stdio: ["ignore", "ignore", "pipe"] })
    }
    return spawn("pw-record", ["--rate=16000", "--channels=1", "--format=s16", targetPath], {
      stdio: ["ignore", "ignore", "pipe"],
    })
  }

  const start = async () => {
    if (state() !== "idle" && state() !== "error") return
    cancelling = false
    setErrorMsg("")
    setState("connecting")
    ensureScheduler()

    const cmd = deps.mcpCommand ?? resolveAstaCommand()
    if (!cmd) {
      setError("asta not reachable")
      return
    }
    if (!mcp) {
      mcp = new McpStdioClient(cmd, (reason) => {
        if (state() === "recording" || state() === "processing" || state() === "connecting") {
          setError(reason)
        }
      })
    }

    try {
      await mcp.ensureConnected()
    } catch {
      mcp?.dispose()
      mcp = null
      setError("asta not reachable")
      return
    }
    if (cancelling) {
      setState("idle")
      return
    }

    const dir = join(tmpdir(), "spidy-voice")
    try { mkdirSync(dir, { recursive: true }) } catch {}
    const targetWav = join(dir, `voice-${Date.now()}.wav`)
    wavPath = targetWav

    let proc: ChildProcess
    try {
      proc = spawnRecorder(targetWav)
      voiceLog("a.rec_start", `cmd=${deps.recorderCmd ? "custom" : "pw-record"} wav=${targetWav}`)
    } catch {
      setError("mic unavailable")
      return
    }
    recorder = proc
    startedAt = Date.now()
    lastMeterAt = startedAt
    setElapsedSec(0)
    setMeterHistory([0, 0, 0, 0, 0])
    setState("recording")

    proc.on("error", (err: NodeJS.ErrnoException) => {
      if (recorder !== proc) return
      if (!deps.recorderCmd && err.code === "ENOENT") {
        // Fallback to arecord when pw-record is absent.
        try {
          const fb = spawn("arecord", ["-f", "S16_LE", "-r", "16000", "-c", "1", targetWav], {
            stdio: ["ignore", "ignore", "pipe"],
          })
          recorder = fb
          fb.on("error", () => {
            if (recorder === fb) setError("mic unavailable")
          })
          return
        } catch {
          setError("mic unavailable")
          return
        }
      }
      setError("mic unavailable")
    })

    proc.on("exit", (code) => {
      if (recorder === proc && state() === "recording" && code !== 0) {
        setError("mic unavailable")
      }
    })
  }

  const stopAndSend = async () => {
    if (state() !== "recording") return
    const targetWav = wavPath
    lastSpinAt = Date.now()
    setState("processing")
    ensureScheduler()
    await stopRecorderProcess()

    const size = targetWav && existsSync(targetWav) ? statSync(targetWav).size : 0
    voiceLog("a.rec_stop", `wav=${targetWav ?? "none"} bytes=${size}`)
    if (!targetWav || size <= 44) {
      setError("mic unavailable")
      return
    }
    if (!mcp) {
      setError("asta not reachable")
      return
    }
    try {
      const text = await mcp.callTool("voice_transcribe", { audio_path: targetWav })
      cleanupFile(targetWav)
      wavPath = null
      if (!text.trim()) {
        voiceLog("d.empty", "no speech detected")
        setError("no speech detected")
        return
      }
      setState("idle")
      const auto = deps.autoSend ? deps.autoSend() : process.env.SPIDY_VOICE_AUTOSEND === "1"
      voiceLog("d.deliver", `autoSend=${auto} text=${JSON.stringify(text.slice(0, 120))}`)
      deps.onTranscript(text, auto)
    } catch (err) {
      setError(err instanceof Error ? err.message.slice(0, 36) : "asta not reachable")
    }
  }

  const cancel = () => {
    cancelling = true
    stopRecorderProcess()
    cleanupFile(wavPath)
    wavPath = null
    setErrorMsg("")
    setState("idle")
  }

  const toggle = () => {
    const st = state()
    if (st === "idle" || st === "error") void start()
    else if (st === "recording") void stopAndSend()
  }

  const meterText = (cells = 5) => {
    if (isReduceMotion()) return ""
    return meterHistory()
      .slice(-cells)
      .map((v) => METER_CHARS[Math.min(METER_CHARS.length - 1, Math.floor(v * METER_CHARS.length))]!)
      .join("")
  }

  const spinnerGlyph = () =>
    isReduceMotion() ? "…" : FRAMES.spinner[spinnerFrame() % FRAMES.spinner.length]!

  const dispose = () => {
    cancelling = true
    stopRecorderProcess()
    cleanupFile(wavPath)
    wavPath = null
    mcp?.dispose()
    mcp = null
    unsubScheduler?.()
    unsubScheduler = null
  }

  const onSig = () => dispose()
  process.once("exit", onSig)

  return {
    state,
    elapsedSec,
    errorMsg,
    meterText,
    spinnerGlyph,
    toggle,
    cancel,
    stopAndSend,
    dispose: () => {
      process.removeListener("exit", onSig)
      dispose()
    },
  }
}
