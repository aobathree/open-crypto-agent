// Types and calls for the FastAPI backend. See the "API" part of the
// root README.md.

export type Harness = {
  id: string
  status: "ready" | "needs-auth" | "binary-missing" | "unavailable" | string
  /** The name Omnigent gives the harness, if it gives one. */
  label?: string | null
  /** Reasoning efforts the harness takes, weakest first. Empty if none. */
  efforts: string[]
  /**
   * The API family of the providers it can use, like `anthropic`. `null` if
   * it can use none.
   */
  family?: string | null
}

/**
 * An Omnigent provider: another place a harness can get its model from,
 * like Ollama Cloud. They are in `~/.omnigent/config.yaml`.
 */
export type Provider = {
  id: string
  kind: string
  /** Each API family it serves, with its models, the default first. */
  families: Record<string, string[]>
}

export type Model = {
  id: string
  name: string
  default: boolean
  /** Reasoning efforts this model takes, weakest first. */
  efforts: string[]
}

export type Role = "coordinator" | "research" | "worker"

/**
 * When the app wakes the agent on its own. When `enabled`, the app sends
 * it a message every `every_minutes`, unless it is still busy.
 */
export type Schedule = {
  enabled: boolean
  every_minutes: number
}

export type Agent = {
  id: string
  role: Role
  name: string
  harness: string | null
  /** `null` for the harness default. Always `null` in the list. */
  model: string | null
  /** Reasoning effort. `null` for the harness default. */
  effort: string | null
  status: string
  created_at: number
  schedule: Schedule
  /** Only when you get one agent. `null` in the list. */
  usage?: Usage | null
  /** The Omnigent provider. `null` when the harness uses its own login. */
  provider?: string | null
}

/** How much of the context window the agent uses, and what it cost. */
export type Usage = {
  context_tokens: number | null
  context_window: number | null
  cost_usd: number | null
}

/** One tool call. `output` is `null` until the tool is done. */
export type ToolCall = {
  name: string
  /** The arguments, as the harness sent them (usually JSON). */
  input: string
  output: string | null
}

/**
 * One item in the chat: a message (`user`, `assistant`, `error`), the
 * agent's thinking (`reasoning`), or a tool call (`tool`, with `tool` set
 * and the call id as `id`).
 */
export type ChatMessage = {
  id: string
  role: "user" | "assistant" | "error" | "reasoning" | "tool"
  text: string
  created_at: number | null
  tool?: ToolCall | null
}

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  })
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`
    try {
      const body = (await response.json()) as { detail?: unknown }
      if (typeof body.detail === "string") message = body.detail
    } catch {
      // Keep the status text.
    }
    throw new ApiError(response.status, message)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export function listHarnesses(): Promise<Harness[]> {
  return request("/api/harnesses")
}

/** The models of a harness, or of an Omnigent provider on that harness. */
export function listModels(
  harness: string,
  provider?: string | null
): Promise<Model[]> {
  const query = provider ? `?provider=${encodeURIComponent(provider)}` : ""
  return request(`/api/harnesses/${encodeURIComponent(harness)}/models${query}`)
}

export function listProviders(): Promise<Provider[]> {
  return request("/api/providers")
}

function agentPath(id: string, rest = ""): string {
  return `/api/agents/${encodeURIComponent(id)}${rest}`
}

/** All agents of every role, newest first. */
export function listAgents(): Promise<Agent[]> {
  return request("/api/agents")
}

export function getAgent(id: string): Promise<Agent> {
  return request(agentPath(id))
}

export function createAgent(input: {
  role: Role
  harness: string
  model: string | null
  effort: string | null
  name: string
  /** Leave it out for the default of the role. */
  schedule?: Partial<Schedule>
  /** An Omnigent provider. Leave it out for the harness's own login. */
  provider?: string | null
}): Promise<Agent> {
  return request("/api/agents", {
    method: "POST",
    // The browser's language. A new coordinator uses it for onboarding.
    body: JSON.stringify({ ...input, language: navigator.language }),
  })
}

/**
 * Send only what changes. `model: null` and `effort: null` go back to the
 * harness default.
 */
/** What `updateAgent` can change. Leave out what stays the same. */
export type AgentChanges = {
  name?: string
  model?: string | null
  effort?: string | null
  schedule?: Partial<Schedule>
}

export function updateAgent(id: string, changes: AgentChanges): Promise<Agent> {
  return request(agentPath(id), {
    method: "PATCH",
    body: JSON.stringify(changes),
  })
}

/** Delete an agent and its chat for good. */
export function deleteAgent(id: string): Promise<void> {
  return request(agentPath(id), { method: "DELETE" })
}

export function listMessages(id: string): Promise<ChatMessage[]> {
  return request(agentPath(id, "/messages"))
}

export async function sendMessage(id: string, text: string): Promise<string> {
  const result = await request<{ id: string }>(agentPath(id, "/messages"), {
    method: "POST",
    body: JSON.stringify({ text }),
  })
  return result.id
}

/** Stop the turn that is going on. */
export function interruptAgent(id: string): Promise<void> {
  return request(agentPath(id, "/interrupt"), { method: "POST" })
}

export type StreamHandlers = {
  onOpen: () => void
  onTextDelta: (delta: string) => void
  /** A piece of the agent's thinking. Not every harness sends it. */
  onReasoningDelta?: (delta: string) => void
  onMessage: (message: ChatMessage) => void
  /** The tool call with the id `callId` ended. */
  onToolOutput?: (callId: string, output: string) => void
  onUsage?: (usage: Usage) => void
  onStatus: (status: string, error: string | null) => void
  /** The connection broke. It tries again, and calls `onOpen` when back. */
  onError?: () => void
}

/** How long to wait before opening a stream again that the browser gave up on. */
const REOPEN_MS = 3_000

/** Follow live chat events. Returns a function that stops it. */
export function followStream(id: string, handlers: StreamHandlers): () => void {
  // EventSource reconnects by itself after most errors. The stream does
  // not replay old events, so the caller reloads the history on every
  // open. After some errors (like a 502 from a proxy while the app
  // restarts) the browser gives up, so open it again here.
  let source: EventSource
  let timer: number | undefined
  let stopped = false

  function open() {
    source = new EventSource(agentPath(id, "/stream"))
    source.onopen = () => handlers.onOpen()
    source.onerror = () => {
      handlers.onError?.()
      if (source.readyState === EventSource.CLOSED && !stopped)
        timer = window.setTimeout(open, REOPEN_MS)
    }
    source.addEventListener("text_delta", (event) => {
      handlers.onTextDelta((JSON.parse(event.data) as { delta: string }).delta)
    })
    source.addEventListener("reasoning_delta", (event) => {
      handlers.onReasoningDelta?.(
        (JSON.parse(event.data) as { delta: string }).delta
      )
    })
    source.addEventListener("tool_output", (event) => {
      const data = JSON.parse(event.data) as {
        call_id: string
        output: string
      }
      handlers.onToolOutput?.(data.call_id, data.output)
    })
    source.addEventListener("usage", (event) => {
      handlers.onUsage?.(JSON.parse(event.data) as Usage)
    })
    source.addEventListener("message", (event) => {
      handlers.onMessage(JSON.parse(event.data) as ChatMessage)
    })
    source.addEventListener("status", (event) => {
      const data = JSON.parse(event.data) as {
        status: string
        error: string | null
      }
      handlers.onStatus(data.status, data.error)
    })
  }

  open()
  return () => {
    stopped = true
    window.clearTimeout(timer)
    source.close()
  }
}

/** A field of a secret kind. `secret: false` is a public value, like an address. */
export type SecretField = {
  name: string
  required: boolean
  secret: boolean
}

/** A kind of secret, like `exchange` (API key and secret). */
export type SecretKind = {
  id: string
  label: string
  fields: SecretField[]
  /** `true` for an LLM gateway key, which only the app uses. */
  app_only: boolean
}

/** A saved secret. The app never sends its values to the web client. */
export type Secret = {
  name: string
  kind: string
  /** The exchange or chain, like `binance` or `hyperliquid`. */
  venue: string
  note: string
  /** The fields it has, like `["api_key", "api_secret"]`. */
  fields: string[]
  updated_at: number
  /**
   * `app` if the app keeps the values. `1password` if 1Password keeps them
   * and the app has only `op://` references: then only bots get the values.
   */
  source: "app" | "1password"
  /** `false` for an LLM gateway key: agents and bots cannot read it. */
  readable: boolean
}

export function listSecretKinds(): Promise<SecretKind[]> {
  return request("/api/secret-kinds")
}

export function listSecrets(): Promise<Secret[]> {
  return request("/api/secrets")
}

/** Save a secret, or replace it. `name` is lowercase letters, digits, and dashes. */
export function saveSecret(
  name: string,
  input: {
    kind: string
    venue: string
    note: string
    values: Record<string, string>
  }
): Promise<Secret> {
  return request(`/api/secrets/${encodeURIComponent(name)}`, {
    method: "PUT",
    body: JSON.stringify(input),
  })
}

export function deleteSecret(name: string): Promise<void> {
  return request(`/api/secrets/${encodeURIComponent(name)}`, {
    method: "DELETE",
  })
}

/**
 * A bot: a program that keeps running, like a trading bot. Agents start
 * bots. The app runs each one as a pitchfork daemon.
 */
export type Bot = {
  name: string
  /** The folder it runs in, relative to the workspace. */
  folder: string
  command: string[]
  /** The pitchfork status, like `running`, `stopped`, or `errored`. */
  status: string
  /** The saved secrets it gets as environment variables, by name. */
  secrets: string[]
}

function botPath(name: string, rest = ""): string {
  return `/api/bots/${encodeURIComponent(name)}${rest}`
}

/** All bots the agents have started, sorted by name. */
export function listBots(): Promise<Bot[]> {
  return request("/api/bots")
}

export function stopBot(name: string): Promise<Bot> {
  return request(botPath(name, "/stop"), { method: "POST" })
}

/** Start a bot again with its saved folder and command. */
export function restartBot(name: string): Promise<Bot> {
  return request(botPath(name, "/start"), { method: "POST" })
}

/** Stop a bot and remove it from the list. Its log stays on disk. */
export function deleteBot(name: string): Promise<void> {
  return request(botPath(name), { method: "DELETE" })
}

/** The last `lines` lines of the bot log. Secret values are hidden. */
export function botLogs(name: string, lines = 200): Promise<string[]> {
  return request(botPath(name, `/logs?lines=${lines}`))
}
