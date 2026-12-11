import * as React from "react"
import { ChevronDownIcon, TriangleAlertIcon } from "lucide-react"

import { HarnessIcon } from "@/components/harness-icon"
import { ScheduleSelect } from "@/components/schedule-select"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Spinner } from "@/components/ui/spinner"
import {
  createAgent,
  listHarnesses,
  listModels,
  listProviders,
  type Agent,
  type Harness,
  type Model,
  type Provider,
  type Role,
  type Schedule,
} from "@/lib/api"
import { DEFAULT_EFFORT, effortLabel, effortOptions } from "@/lib/efforts"
import {
  harnessInfo,
  isReady,
  isSelectable,
  sortHarnesses,
  STATUS_TEXT,
} from "@/lib/harnesses"
import { ROLE_INFO, ROLES } from "@/lib/roles"
import { defaultSchedule } from "@/lib/schedules"
import { cn } from "@/lib/utils"

const DEFAULT_MODEL = "__default__"
/** The Select value for "the harness's own login", with no provider. */
const OWN_LOGIN = "__own__"

/**
 * A name like "Claude Code worker", with a number when the name is taken,
 * like "Claude Code worker 2".
 */
export function defaultName(
  harness: Harness | undefined,
  role: Role,
  takenNames: string[]
): string {
  if (!harness) return ""
  const harnessLabel = harnessInfo(harness.id, harness.label).label
  const base = `${harnessLabel} ${ROLE_INFO[role].label.toLowerCase()}`
  const taken = new Set(takenNames)
  if (!taken.has(base)) return base
  let n = 2
  while (taken.has(`${base} ${n}`)) n++
  return `${base} ${n}`
}

export function CreateAgentDialog({
  open,
  initialRole,
  onOpenChange,
  onCreated,
  takenNames,
}: {
  open: boolean
  /** The role picked when the dialog opens. */
  initialRole: Role
  onOpenChange: (open: boolean) => void
  onCreated: (agent: Agent) => void
  /** Names of the agents that exist, to pick a free default name. */
  takenNames: string[]
}) {
  const [role, setRole] = React.useState<Role>(initialRole)
  const [harnesses, setHarnesses] = React.useState<Harness[] | null>(null)
  const [harness, setHarness] = React.useState<string>("")
  const [providers, setProviders] = React.useState<Provider[]>([])
  const [provider, setProvider] = React.useState<string>(OWN_LOGIN)
  const [models, setModels] = React.useState<Model[]>([])
  const [model, setModel] = React.useState<string>(DEFAULT_MODEL)
  const [effort, setEffort] = React.useState<string>(DEFAULT_EFFORT)
  // `null` until the person types a name. Until then, the name follows
  // the role and the harness.
  const [typedName, setTypedName] = React.useState<string | null>(null)
  // `null` until the person picks one. Until then, it follows the role.
  const [pickedSchedule, setPickedSchedule] = React.useState<Schedule | null>(
    null
  )
  const [creating, setCreating] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [showMore, setShowMore] = React.useState(false)

  // Load the harnesses each time the dialog opens, so the status is fresh.
  React.useEffect(() => {
    if (!open) return
    let active = true
    listHarnesses()
      .then((list) => {
        if (!active) return
        setError(null)
        setTypedName(null)
        setPickedSchedule(null)
        setRole(initialRole)
        const sorted = sortHarnesses(list)
        setHarnesses(sorted)
        // Show the harnesses that are not ready only when none is ready.
        setShowMore(!sorted.some(isReady))
        // Start with the first one that works, or one that only needs sign-in.
        const first = sorted.find(isSelectable)
        setHarness((current) => current || first?.id || "")
      })
      .catch((e: Error) => active && setError(e.message))
    // Most people have no provider. Then the dialog does not show the field.
    listProviders()
      .then((list) => active && setProviders(list))
      .catch(() => active && setProviders([]))
    return () => {
      active = false
    }
  }, [open, initialRole])

  const selected = harnesses?.find((h) => h.id === harness)
  // The providers that serve the API family of the harness.
  const usable = providers.filter(
    (p) => selected?.family && p.families[selected.family]
  )
  const chosen = usable.some((p) => p.id === provider) ? provider : OWN_LOGIN

  React.useEffect(() => {
    if (!harness) return
    let active = true
    listModels(harness, chosen === OWN_LOGIN ? null : chosen)
      .then((list) => {
        if (!active) return
        setModels(list)
        setModel(DEFAULT_MODEL)
        setEffort(DEFAULT_EFFORT)
      })
      .catch(() => active && setModels([]))
    return () => {
      active = false
    }
  }, [harness, chosen])

  const name = typedName ?? defaultName(selected, role, takenNames)
  const schedule = pickedSchedule ?? defaultSchedule(role)
  const efforts = effortOptions(
    selected,
    models,
    model === DEFAULT_MODEL ? null : model
  )

  function changeModel(value: string) {
    setModel(value)
    // A new model may not take the effort picked for the old one.
    const next = effortOptions(
      selected,
      models,
      value === DEFAULT_MODEL ? null : value
    )
    if (!next.includes(effort)) setEffort(DEFAULT_EFFORT)
  }

  async function create(event: React.FormEvent) {
    event.preventDefault()
    setCreating(true)
    setError(null)
    try {
      onCreated(
        await createAgent({
          role,
          harness,
          model: model === DEFAULT_MODEL ? null : model,
          effort: effort === DEFAULT_EFFORT ? null : effort,
          name: name.trim(),
          schedule,
          provider: chosen === OWN_LOGIN ? null : chosen,
        })
      )
      onOpenChange(false)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setCreating(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* Keep the dialog inside a short window: the header and the footer
          stay in place, and only the fields scroll. */}
      <DialogContent className="flex max-h-[calc(100svh-2rem)] flex-col">
        <form
          onSubmit={create}
          className="flex min-h-0 min-w-0 flex-1 flex-col gap-4"
        >
          <DialogHeader className="shrink-0 pr-6">
            <DialogTitle>New agent</DialogTitle>
            <DialogDescription>
              Pick what the agent does and the harness it runs on. You can
              change the model, the reasoning effort, the scheduled runs, and
              the name later, but not the role, the harness, or the provider.
            </DialogDescription>
          </DialogHeader>
          <div className="-mx-4 flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-0.5">
            <div className="flex flex-col gap-2">
              <Label htmlFor="role">Role</Label>
              <Select value={role} onValueChange={(v) => setRole(v as Role)}>
                <SelectTrigger
                  id="role"
                  className="w-full"
                  aria-describedby="role-note"
                >
                  {/* Only the name here. The note goes under the field,
                      where it has room. */}
                  <SelectValue>{ROLE_INFO[role].label}</SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {ROLES.map((r) => (
                    <SelectItem key={r} value={r}>
                      {ROLE_INFO[r].label}
                      <span className="text-muted-foreground">
                        {ROLE_INFO[r].note}
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p id="role-note" className="text-xs text-muted-foreground">
                {ROLE_INFO[role].note}
              </p>
            </div>
            <HarnessPicker
              harnesses={harnesses}
              value={harness}
              onChange={setHarness}
              showMore={showMore}
              onShowMoreChange={setShowMore}
            />
            {usable.length > 0 && (
              <div className="flex flex-col gap-2">
                <Label htmlFor="provider">Provider</Label>
                <Select value={chosen} onValueChange={setProvider}>
                  <SelectTrigger
                    id="provider"
                    className="w-full"
                    aria-describedby="provider-note"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={OWN_LOGIN}>
                      The harness&apos;s own login
                    </SelectItem>
                    {usable.map((p) => (
                      <SelectItem key={p.id} value={p.id}>
                        {p.id}
                        <span className="text-muted-foreground">{p.kind}</span>
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <p id="provider-note" className="text-xs text-muted-foreground">
                  Where the harness gets its model, like Ollama Cloud. The
                  providers come from{" "}
                  <code className="font-mono">~/.omnigent/config.yaml</code>.
                </p>
              </div>
            )}
            <div className="flex flex-col gap-2">
              <Label htmlFor="name">Name</Label>
              <Input
                id="name"
                value={name}
                onChange={(event) => setTypedName(event.target.value)}
                maxLength={100}
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="model">Model</Label>
              <Select
                value={model}
                onValueChange={changeModel}
                disabled={!harness}
              >
                <SelectTrigger id="model" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={DEFAULT_MODEL}>
                    {chosen === OWN_LOGIN
                      ? "Harness default"
                      : "Provider default"}
                  </SelectItem>
                  {models.map((m) => (
                    <SelectItem key={m.id} value={m.id}>
                      {m.name}
                      {m.name !== m.id && (
                        <span className="text-muted-foreground">{m.id}</span>
                      )}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            {efforts.length > 0 && (
              <div className="flex flex-col gap-2">
                <Label htmlFor="effort">Reasoning effort</Label>
                <Select value={effort} onValueChange={setEffort}>
                  <SelectTrigger id="effort" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={DEFAULT_EFFORT}>
                      Harness default
                    </SelectItem>
                    {efforts.map((e) => (
                      <SelectItem key={e} value={e}>
                        {effortLabel(e)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            <div className="flex flex-col gap-2">
              <Label htmlFor="schedule">Scheduled runs</Label>
              <ScheduleSelect
                id="schedule"
                value={schedule}
                onChange={setPickedSchedule}
                className="w-full"
              />
              <p className="text-xs text-muted-foreground">
                The app wakes the agent on its own, so it goes on with its work.
                A run is skipped while the agent is busy.
              </p>
            </div>
            {error && <p className="text-sm text-destructive">{error}</p>}
          </div>
          <DialogFooter className="shrink-0">
            <DialogClose asChild>
              <Button type="button" variant="outline">
                Cancel
              </Button>
            </DialogClose>
            <Button
              type="submit"
              disabled={!harness || !name.trim() || creating}
            >
              {creating && <Spinner />}
              Create
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function HarnessPicker({
  harnesses,
  value,
  onChange,
  showMore,
  onShowMoreChange,
}: {
  harnesses: Harness[] | null
  value: string
  onChange: (id: string) => void
  showMore: boolean
  onShowMoreChange: (show: boolean) => void
}) {
  if (!harnesses) {
    return (
      <div className="flex justify-center py-6">
        <Spinner />
      </div>
    )
  }
  const ready = harnesses.filter(isReady)
  const others = harnesses.filter((h) => !isReady(h))
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <Label id="harness-label">Harness</Label>
      {ready.length === 0 && (
        <p className="flex items-start gap-2 rounded-lg border border-dashed p-3 text-sm text-muted-foreground">
          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
          <span>
            No harness is ready on this machine. Run{" "}
            <code className="font-mono">omnigent setup</code> on the host, or
            pick one that only needs sign-in.
          </span>
        </p>
      )}
      <RadioGroup
        aria-labelledby="harness-label"
        value={value}
        onValueChange={onChange}
        className="flex min-w-0 flex-col gap-1.5"
      >
        {ready.map((h) => (
          <HarnessOption key={h.id} harness={h} checked={h.id === value} />
        ))}
        {others.length > 0 && (
          <button
            type="button"
            className="flex items-center gap-1 self-start py-1 text-xs text-muted-foreground hover:text-foreground"
            aria-expanded={showMore}
            onClick={() => onShowMoreChange(!showMore)}
          >
            <ChevronDownIcon
              className={cn(
                "size-3.5 transition-transform",
                !showMore && "-rotate-90"
              )}
            />
            {showMore ? "Hide" : "Show"} {others.length} more that need setup
          </button>
        )}
        {showMore &&
          others.map((h) => (
            <HarnessOption key={h.id} harness={h} checked={h.id === value} />
          ))}
      </RadioGroup>
    </div>
  )
}

function HarnessOption({
  harness,
  checked,
}: {
  harness: Harness
  checked: boolean
}) {
  const info = harnessInfo(harness.id, harness.label)
  const disabled = !isSelectable(harness)
  const id = `harness-${harness.id}`
  return (
    <label
      htmlFor={id}
      className={cn(
        "flex items-center gap-3 rounded-lg border px-3 transition-colors",
        disabled ? "py-1.5" : "py-2",
        disabled
          ? "cursor-not-allowed opacity-50"
          : "cursor-pointer hover:bg-muted/50",
        checked && "border-primary bg-muted/50"
      )}
    >
      <RadioGroupItem id={id} value={harness.id} disabled={disabled} />
      <HarnessIcon id={harness.id} label={harness.label} />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="text-sm font-medium">{info.label}</span>
        {!disabled && (
          <span className="truncate text-xs text-muted-foreground">
            {info.note ?? harness.id}
          </span>
        )}
      </span>
      {!isReady(harness) && (
        <span className="shrink-0 text-xs text-muted-foreground">
          {STATUS_TEXT[harness.status] ?? harness.status}
        </span>
      )}
    </label>
  )
}
