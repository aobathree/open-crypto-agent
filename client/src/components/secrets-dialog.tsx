import { Trash2Icon } from "lucide-react"
import * as React from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Spinner } from "@/components/ui/spinner"
import {
  deleteSecret,
  listSecretKinds,
  listSecrets,
  saveSecret,
  type Secret,
  type SecretKind,
} from "@/lib/api"
import { cn } from "@/lib/utils"

const NAME_PATTERN = /^[a-z0-9][a-z0-9-]{0,62}$/

const FIELD_LABELS: Record<string, string> = {
  api_key: "API key",
  api_secret: "API secret",
  passphrase: "Passphrase",
  private_key: "Private key",
  address: "Address",
  account_id: "Account ID",
  gateway_id: "Gateway ID",
  api_token: "API token",
}

const KIND_NOTES: Record<string, string> = {
  exchange: "Binance, Bybit, Kraken, and most exchanges",
  "exchange-passphrase": "OKX, Bitget, KuCoin",
  wallet: "DEX and DeFi, like Hyperliquid",
  "ollama-cloud": "For agents on Ollama Cloud models. Only the app uses it",
  "cloudflare-ai-gateway":
    "For agents that run through the gateway. Only the app uses it",
}

/**
 * Save the secrets that agents and bots use: exchange API keys and wallet
 * keys. The values are never shown again. To change one, save it again with
 * the same name.
 */
export function SecretsDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[calc(100svh-2rem)] flex-col sm:max-w-lg">
        <DialogHeader className="shrink-0 pr-6">
          <DialogTitle>Secrets</DialogTitle>
          <DialogDescription>
            Exchange API keys and wallet keys for agents and bots. Agents use
            them by name. Values are never shown again. To change one, save it
            again with the same name.
          </DialogDescription>
        </DialogHeader>
        {open && <SecretsBody />}
      </DialogContent>
    </Dialog>
  )
}

function SecretsBody() {
  // `undefined` while loading.
  const [secrets, setSecrets] = React.useState<Secret[]>()
  const [kinds, setKinds] = React.useState<SecretKind[]>()
  const [error, setError] = React.useState<string | null>(null)
  const [deleting, setDeleting] = React.useState<string | null>(null)
  // The secret that asks "Delete?" now. A deleted value cannot come back.
  const [confirming, setConfirming] = React.useState<string | null>(null)

  React.useEffect(() => {
    Promise.all([listSecrets(), listSecretKinds()])
      .then(([s, k]) => {
        setSecrets(s)
        setKinds(k)
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  function onSaved(saved: Secret) {
    setSecrets((list) =>
      [...(list ?? []).filter((s) => s.name !== saved.name), saved].sort(
        (a, b) => a.name.localeCompare(b.name)
      )
    )
  }

  async function remove(name: string) {
    setDeleting(name)
    setConfirming(null)
    setError(null)
    try {
      await deleteSecret(name)
      setSecrets((list) => list?.filter((s) => s.name !== name))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setDeleting(null)
    }
  }

  const kindLabel = (id: string) => kinds?.find((k) => k.id === id)?.label ?? id

  const list = (
    <>
      <div className="flex flex-col gap-1">
        {secrets === undefined && !error && (
          <div className="flex justify-center py-2">
            <Spinner />
          </div>
        )}
        {secrets?.length === 0 && (
          <p className="text-sm text-muted-foreground">No secrets yet.</p>
        )}
        {secrets?.map((secret) => (
          <div
            key={secret.name}
            className="flex items-center gap-2 rounded-md border px-3 py-2 text-sm"
          >
            {confirming === secret.name ? (
              <>
                <p className="min-w-0 flex-1">
                  Delete <span className="font-mono">{secret.name}</span>?
                  Agents and bots that use it stop working.
                </p>
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  onClick={() => void remove(secret.name)}
                >
                  Delete
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setConfirming(null)}
                >
                  Cancel
                </Button>
              </>
            ) : (
              <>
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate font-mono">{secret.name}</span>
                  <span className="truncate text-xs text-muted-foreground">
                    {[
                      secret.venue,
                      kindLabel(secret.kind),
                      secret.source === "1password" && "1Password",
                      secret.note,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Delete ${secret.name}`}
                  title="Delete"
                  disabled={deleting === secret.name}
                  onClick={() => setConfirming(secret.name)}
                >
                  {deleting === secret.name ? <Spinner /> : <Trash2Icon />}
                </Button>
              </>
            )}
          </div>
        ))}
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
    </>
  )

  // The form holds the list too, so that only the middle scrolls and the
  // Save button stays in view.
  if (!kinds) return <Scrolling>{list}</Scrolling>
  return (
    <SecretForm kinds={kinds} onSaved={onSaved}>
      {list}
    </SecretForm>
  )
}

/** The part of the dialog between the header and the footer. It scrolls. */
function Scrolling({ children }: { children: React.ReactNode }) {
  return (
    <div className="-mx-4 flex min-h-0 min-w-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-0.5">
      {children}
    </div>
  )
}

function SecretForm({
  kinds,
  onSaved,
  children,
}: {
  kinds: SecretKind[]
  onSaved: (secret: Secret) => void
  /** Shown above the form, in the part that scrolls. */
  children: React.ReactNode
}) {
  const [venue, setVenue] = React.useState("")
  const [kindId, setKindId] = React.useState(kinds[0]?.id ?? "exchange")
  const [name, setName] = React.useState("")
  // Until the person types a name, the name follows the venue.
  const [nameTouched, setNameTouched] = React.useState(false)
  const [values, setValues] = React.useState<Record<string, string>>({})
  const [note, setNote] = React.useState("")
  const [saving, setSaving] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  // The name of the secret just saved, shown for a moment.
  const [saved, setSaved] = React.useState<string | null>(null)
  React.useEffect(() => {
    if (saved === null) return
    const timer = window.setTimeout(() => setSaved(null), 4000)
    return () => window.clearTimeout(timer)
  }, [saved])

  const kind = kinds.find((k) => k.id === kindId) ?? kinds[0]
  const trimmed = name.trim()
  const nameOk = NAME_PATTERN.test(trimmed)
  const filled = kind.fields.every(
    (f) => !f.required || (values[f.name] ?? "").trim() !== ""
  )

  function changeKind(id: string) {
    setKindId(id)
    // An LLM gateway has no venue. Name it after its kind.
    const next = kinds.find((k) => k.id === id)
    if (next?.app_only && !nameTouched) {
      setVenue("")
      setName(id)
    }
  }

  function changeVenue(next: string) {
    setVenue(next)
    const key = next.trim().toLowerCase()
    if (!nameTouched) {
      const slug = key.replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "")
      setName(slug ? `${slug}-main` : "")
    }
  }

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    setSaved(null)
    try {
      const own = Object.fromEntries(
        kind.fields.map((f) => [f.name, values[f.name] ?? ""])
      )
      onSaved(
        await saveSecret(trimmed, {
          kind: kind.id,
          venue: venue.trim().toLowerCase(),
          note: note.trim(),
          values: own,
        })
      )
      setSaved(trimmed)
      setVenue("")
      setName("")
      setNameTouched(false)
      setValues({})
      setNote("")
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <form
      onSubmit={save}
      autoComplete="off"
      className="flex min-h-0 min-w-0 flex-1 flex-col gap-4"
    >
      <Scrolling>
        {children}
        <h3 className="border-t pt-4 font-medium">Add a secret</h3>
        <div className="flex flex-col gap-2">
          <Label id="secret-kind-label">Kind</Label>
          <RadioGroup
            aria-labelledby="secret-kind-label"
            value={kind.id}
            onValueChange={changeKind}
            className="flex flex-col gap-1.5"
          >
            {kinds.map((k) => (
              <label
                key={k.id}
                htmlFor={`secret-kind-${k.id}`}
                className={cn(
                  "flex cursor-pointer items-center gap-3 rounded-lg border px-3 py-2 transition-colors hover:bg-muted/50",
                  k.id === kind.id && "border-primary bg-muted/50"
                )}
              >
                <RadioGroupItem id={`secret-kind-${k.id}`} value={k.id} />
                <span className="flex min-w-0 flex-col">
                  <span className="text-sm font-medium">{k.label}</span>
                  {KIND_NOTES[k.id] && (
                    <span className="text-xs text-muted-foreground">
                      {KIND_NOTES[k.id]}
                    </span>
                  )}
                </span>
              </label>
            ))}
          </RadioGroup>
        </div>
        {kind.app_only && (
          <p className="text-xs text-muted-foreground">
            The app adds this key to the agents&apos; model requests. Agents and
            bots cannot read it. See &quot;LLM gateways&quot; in the README.
          </p>
        )}
        <div className={cn("flex flex-col gap-2", kind.app_only && "hidden")}>
          <Label htmlFor="secret-venue">Exchange or chain</Label>
          <Input
            id="secret-venue"
            placeholder="For example: binance"
            autoComplete="off"
            value={venue}
            onChange={(e) => changeVenue(e.target.value)}
          />
        </div>
        <p className="text-xs text-muted-foreground">
          Or keep the values in 1Password: paste a secret reference, like{" "}
          <code>op://Trading/Binance/api_key</code>, in each field. Then the app
          keeps only the references, and only bots get the values.
        </p>
        {kind.fields.map((field) => (
          <div key={field.name} className="flex flex-col gap-2">
            <Label htmlFor={`secret-${field.name}`}>
              {FIELD_LABELS[field.name] ?? field.name}
              {!field.required && " (optional)"}
            </Label>
            <Input
              id={`secret-${field.name}`}
              // A text field drawn with dots, not type="password", so the
              // browser does not offer to save or generate a password.
              type="text"
              className={cn(
                field.secret &&
                  !(values[field.name] ?? "").startsWith("op://") &&
                  "[-webkit-text-security:disc]"
              )}
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="off"
              spellCheck={false}
              // Ask password managers (1Password, LastPass, Bitwarden) to skip it.
              data-1p-ignore
              data-lpignore="true"
              data-bwignore
              data-form-type="other"
              value={values[field.name] ?? ""}
              onChange={(e) =>
                setValues((v) => ({ ...v, [field.name]: e.target.value }))
              }
            />
          </div>
        ))}
        <div className="flex flex-col gap-2">
          <Label htmlFor="secret-name">Name</Label>
          <Input
            id="secret-name"
            placeholder="binance-main"
            autoComplete="off"
            value={name}
            onChange={(e) => {
              setName(e.target.value)
              setNameTouched(true)
            }}
            aria-invalid={trimmed !== "" && !nameOk}
          />
          <p
            className={cn(
              "text-xs",
              trimmed !== "" && !nameOk
                ? "text-destructive"
                : "text-muted-foreground"
            )}
          >
            Agents use this name. Lowercase letters, digits, and dashes.
          </p>
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="secret-note">Note (optional)</Label>
          <Input
            id="secret-note"
            placeholder="Trade only, no withdrawals"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
        {error && <p className="text-sm text-destructive">{error}</p>}
      </Scrolling>
      <DialogFooter className="shrink-0 items-center">
        {saved !== null && (
          <p role="status" className="text-sm text-muted-foreground sm:mr-auto">
            Saved <span className="font-mono">{saved}</span>.
          </p>
        )}
        <Button type="submit" disabled={saving || !nameOk || !filled}>
          {saving && <Spinner />}
          Save secret
        </Button>
      </DialogFooter>
    </form>
  )
}
