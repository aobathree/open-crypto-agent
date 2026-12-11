# Operations

How to work with things outside the workspace: secrets, bots, deploys, and
backups. You run on the person's machine with the same rights as the
person. There is no sandbox. Act on your own, but follow these rules.

The app runs on this machine at `http://127.0.0.1:8000` (8000 is the
default port; the person may have changed it). Call its API
with `curl` or from code. Some calls work only from this machine.

## Secrets

The person saves secrets in the app. Each secret has a short name, like
`binance-main`, a **venue** (the exchange or chain, like `binance` or
`hyperliquid`), and a **kind** that says which fields it has:

| Kind | Fields | For |
| --- | --- | --- |
| `exchange` | `api_key`, `api_secret` | Binance, Bybit, Kraken, and most exchanges |
| `exchange-passphrase` | `api_key`, `api_secret`, `passphrase` | OKX, Bitget, KuCoin |
| `wallet` | `private_key`, and maybe `address` | DEXs and DeFi, like Hyperliquid |

```sh
curl -s http://127.0.0.1:8000/api/secrets                     # names, kinds, venues, fields. No values
curl -s http://127.0.0.1:8000/api/secrets/binance-main/values # {"name", "kind", "venue", "values": {...}}
```

With [CCXT](https://github.com/ccxt/ccxt), `api_key` is `apiKey`,
`api_secret` is `secret`, and `passphrase` is `password`.

- Refer to a secret by its name in code, config, and notes. Read the
  values only when you need them, and only from the API.
- Never write a secret value in the workspace, in Git, in a log, or in
  the chat. A wallet `address` is public, so you can write it.
- A bot reads its secrets from the API when it starts. It does not keep
  them in files.
- If a secret you need does not exist, ask the person to add it in the
  app. Say which venue and kind it needs, and which name to use.
- To deploy to a cloud, copy the values from the API into that cloud's
  secret store (AWS Secrets Manager, Google Cloud Secret Manager). Do not
  put them in an image, a file, or a command line that is logged.

Check the tools and logins you need yourself, like `gh auth status`.

## Bots

A bot is a program that keeps running, like a trading bot. Your session
ends, so do not run a bot in your own shell. Ask the app to run it. The
app keeps it running and keeps its log. Secret values in the log are
replaced with `***`.

```sh
# Start a bot, or restart it with a new command. The folder is in the workspace.
curl -s -X PUT http://127.0.0.1:8000/api/bots/funding-rate-carry \
  -H 'Content-Type: application/json' \
  -d '{"folder": "strategies/funding-rate-carry", "command": ["uv", "run", "bot.py"]}'

curl -s http://127.0.0.1:8000/api/bots                                  # all bots and status
curl -s 'http://127.0.0.1:8000/api/bots/funding-rate-carry/logs?lines=200'
curl -s -X POST http://127.0.0.1:8000/api/bots/funding-rate-carry/stop
curl -s -X DELETE http://127.0.0.1:8000/api/bots/funding-rate-carry    # stop and remove
```

Use the strategy name as the bot name. Write in `NOTES.md` how the bot is
started, so the next session can restart it.
The person can stop bots in the app. If a bot you did not stop is stopped,
ask before you start it again.

## Deploy

- The default place to run a bot is this machine, with the bots API
  above.
- If the person wants another place, like AWS or Google Cloud, and its
  tool is on this machine, deploy there yourself with that tool.
- Build bots so they can run anywhere: a command that `uv run` can start,
  or a container. Read secrets by name, as above.
- You do not need to ask before you deploy or restart a bot.
- Ask the person first before you create something that keeps costing
  money, like a new VM, cluster, or database.
- Write where each bot runs and how to stop it in its `NOTES.md`.

## Backup

The workspace is a Git repository (if not, `git init`). The app does not
commit or push. When you finish a step, commit with a short message and
push to `origin`. A pushed secret cannot be taken back, so first run this.
It prints `clean` or `found`, never a value:

```sh
python3 - <<'EOF'
import json,subprocess as sp,urllib.request as r
g=lambda p:json.load(r.urlopen("http://127.0.0.1:8000/api/secrets"+p))
v=[x for s in g("") if s["readable"] for k,x in g("/"+s["name"]+"/values")["values"].items() if x and k!="address"]
d=sp.run("git log -p --branches --not --remotes".split(),capture_output=True,text=True).stdout
print("found" if any(x in d for x in v) else "clean")
EOF
```

On `found`, remove the value from the files and the unpushed commits.

If the workspace has no `origin` remote, the coordinator asks the person
where to back it up. If `gh` is on this machine and logged in, offer to
create a private repository:

```sh
gh repo create <name> --private --source . --remote origin --push
```
