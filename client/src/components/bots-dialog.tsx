import {
  PlayIcon,
  RefreshCwIcon,
  ScrollTextIcon,
  SquareIcon,
  Trash2Icon,
} from "lucide-react"
import * as React from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Spinner } from "@/components/ui/spinner"
import {
  botLogs,
  deleteBot,
  listBots,
  restartBot,
  stopBot,
  type Bot,
} from "@/lib/api"
import { cn } from "@/lib/utils"

/** How often to load the bots again while the dialog is open, in ms. */
const REFRESH_MS = 5_000

/** How many log lines to show. */
const LOG_LINES = 200

/** True when pitchfork says the bot runs. */
export function isBotRunning(status: string): boolean {
  return status === "running"
}

/** True when the bot ended with an error. */
function isBotFailed(status: string): boolean {
  return status === "errored" || status === "failed"
}

/**
 * See the bots that agents started, read their logs, and stop or start
 * them. Agents start bots with the bots API. The app runs each one as a
 * pitchfork daemon, so a bot keeps running when the agent session ends.
 */
export function BotsDialog({
  open,
  onOpenChange,
  onChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Called with the new list after each load or change. */
  onChange?: (bots: Bot[]) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Bots</DialogTitle>
          <DialogDescription>
            Programs that agents keep running on this machine, like trading
            bots. A bot you stop here stays stopped until you or an agent starts
            it again.
          </DialogDescription>
        </DialogHeader>
        {open && <BotsBody onChange={onChange} />}
      </DialogContent>
    </Dialog>
  )
}

function BotsBody({ onChange }: { onChange?: (bots: Bot[]) => void }) {
  // `undefined` while loading.
  const [bots, setBots] = React.useState<Bot[]>()
  const [error, setError] = React.useState<string | null>(null)
  // The bot with an action in progress.
  const [busy, setBusy] = React.useState<string | null>(null)
  // The bot whose log is open.
  const [logFor, setLogFor] = React.useState<string | null>(null)
  // The bot that asks "Remove?" before it is removed.
  const [confirming, setConfirming] = React.useState<string | null>(null)

  const onChangeRef = React.useRef(onChange)
  React.useEffect(() => {
    onChangeRef.current = onChange
  })

  const show = React.useCallback((list: Bot[]) => {
    setBots(list)
    onChangeRef.current?.(list)
  }, [])

  React.useEffect(() => {
    let active = true
    function load() {
      listBots()
        .then((list) => active && show(list))
        .catch((e: Error) => active && setError(e.message))
    }
    load()
    const timer = window.setInterval(load, REFRESH_MS)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [show])

  async function act(name: string, action: () => Promise<unknown>) {
    setBusy(name)
    setError(null)
    try {
      await action()
      show(await listBots())
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(null)
      setConfirming(null)
    }
  }

  return (
    <div className="flex min-w-0 flex-col gap-2">
      {bots === undefined && !error && (
        <div className="flex justify-center py-2">
          <Spinner />
        </div>
      )}
      {bots?.length === 0 && (
        <p className="text-sm text-muted-foreground">
          No bots yet. Agents start bots when a strategy goes live.
        </p>
      )}
      {bots?.map((bot) => (
        <div key={bot.name} className="flex flex-col rounded-md border text-sm">
          <div className="flex items-center gap-2 px-3 py-2">
            <BotStatusDot status={bot.status} />
            <div className="flex min-w-0 flex-1 flex-col">
              <span className="flex items-center gap-2">
                <span className="truncate font-mono">{bot.name}</span>
                <span
                  className={cn(
                    "shrink-0 text-xs text-muted-foreground",
                    isBotRunning(bot.status) &&
                      "text-emerald-600 dark:text-emerald-400",
                    isBotFailed(bot.status) && "text-destructive"
                  )}
                >
                  {bot.status}
                </span>
              </span>
              <span
                className="truncate font-mono text-xs text-muted-foreground"
                title={`${bot.folder}: ${bot.command.join(" ")}`}
              >
                {bot.folder} · {bot.command.join(" ")}
                {bot.secrets.length > 0 &&
                  ` · secrets: ${bot.secrets.join(", ")}`}
              </span>
            </div>
            {busy === bot.name ? (
              <Spinner className="mx-2" />
            ) : confirming === bot.name ? (
              <>
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => act(bot.name, () => deleteBot(bot.name))}
                >
                  Remove
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setConfirming(null)}
                >
                  Cancel
                </Button>
              </>
            ) : (
              <>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Log of ${bot.name}`}
                  title="Show the log"
                  aria-pressed={logFor === bot.name}
                  className={cn(logFor === bot.name && "bg-muted")}
                  onClick={() =>
                    setLogFor((n) => (n === bot.name ? null : bot.name))
                  }
                >
                  <ScrollTextIcon />
                </Button>
                {isBotRunning(bot.status) ? (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => act(bot.name, () => stopBot(bot.name))}
                  >
                    <SquareIcon />
                    Stop
                  </Button>
                ) : (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => act(bot.name, () => restartBot(bot.name))}
                  >
                    <PlayIcon />
                    Start
                  </Button>
                )}
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Remove ${bot.name}`}
                  title="Stop and remove from the list"
                  onClick={() => setConfirming(bot.name)}
                >
                  <Trash2Icon />
                </Button>
              </>
            )}
          </div>
          {logFor === bot.name && <BotLog name={bot.name} />}
        </div>
      ))}
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  )
}

function BotStatusDot({ status }: { status: string }) {
  return (
    <span
      className={cn(
        "size-2 shrink-0 rounded-full bg-muted-foreground/40",
        isBotRunning(status) && "bg-emerald-500",
        isBotFailed(status) && "bg-destructive"
      )}
      aria-hidden
    />
  )
}

/** The end of a bot log, newest line at the bottom. */
function BotLog({ name }: { name: string }) {
  // `undefined` while loading.
  const [lines, setLines] = React.useState<string[]>()
  const [error, setError] = React.useState<string | null>(null)
  // True while loading. The first load starts at once.
  const [loading, setLoading] = React.useState(true)
  // Goes up by one each time the person loads the log again.
  const [version, setVersion] = React.useState(0)
  const ref = React.useRef<HTMLPreElement>(null)

  React.useEffect(() => {
    let active = true
    botLogs(name, LOG_LINES)
      .then((l) => {
        if (!active) return
        setLines(l)
        setError(null)
      })
      .catch((e: Error) => active && setError(e.message))
      .finally(() => active && setLoading(false))
    return () => {
      active = false
    }
  }, [name, version])

  function reload() {
    setLoading(true)
    setVersion((v) => v + 1)
  }

  // Show the newest lines first.
  React.useEffect(() => {
    if (ref.current) ref.current.scrollTop = ref.current.scrollHeight
  }, [lines])

  return (
    <div className="flex flex-col gap-1 border-t px-3 py-2">
      <div className="flex items-center justify-between text-xs text-muted-foreground">
        <span>Last {LOG_LINES} lines. Secret values show as ***.</span>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label="Load the log again"
          title="Load the log again"
          disabled={loading}
          onClick={reload}
        >
          <RefreshCwIcon className={cn(loading && "animate-spin")} />
        </Button>
      </div>
      {error && <p className="text-xs text-destructive">{error}</p>}
      {lines?.length === 0 && (
        <p className="text-xs text-muted-foreground">The log is empty.</p>
      )}
      {lines && lines.length > 0 && (
        <pre
          ref={ref}
          className="max-h-64 overflow-auto rounded bg-muted p-2 font-mono text-xs leading-relaxed break-all whitespace-pre-wrap"
        >
          {lines.join("\n")}
        </pre>
      )}
    </div>
  )
}
