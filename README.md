# open-crypto-agent
A meta-harness for crypto agents.

## Get started

### What you need

- [Git](https://git-scm.com/downloads)
- [mise](https://mise.jdx.dev/getting-started.html). It installs the other
  tools (uv, Node.js, pnpm, and [pitchfork](https://pitchfork.jdx.dev/)).
- A GitHub account, for the workspace backup. The
  [GitHub CLI](https://cli.github.com/) (`gh`) makes the steps below easier.
- On Linux only: [bubblewrap](https://github.com/containers/bubblewrap)
  (`bwrap`). The Claude Code harness (`claude-native`) needs it for the
  Omnigent sandbox. Without it, the harness fails before Claude starts.
  Install it with your package manager, for example
  `sudo apt install bubblewrap` or `sudo dnf install bubblewrap`.

### 1. Clone this repository

```sh
git clone https://github.com/MtkN1/open-crypto-agent
cd open-crypto-agent
mise install
```

### 2. Make a GitHub repository for your workspace

The **workspace** is the folder where your agents work. They keep their
notes, ideas, and strategies there. The app backs up the workspace to a
GitHub repository.

If you start fresh, make a new **private** repository, for example
`crypto-agent`. Leave it empty: no README, no license. You can do this on
https://github.com/new, or with:

```sh
gh repo create crypto-agent --private
```

If you already have a workspace repository, skip this step.

### 3. Clone your workspace repository

Clone it to its own folder, outside `open-crypto-agent`:

```sh
git clone https://github.com/<your-name>/crypto-agent ~/crypto-agent
```

Git may say "You appear to have cloned an empty repository". That is fine.

Git must be able to push to this repository without asking for a password,
because the app pushes in the background. If you use `gh`, run
`gh auth setup-git` once. An SSH key works too.

### 4. Start the app with your workspace

From the `open-crypto-agent` folder:

```sh
mise run start ~/crypto-agent
```

Then open http://localhost:8000 and create a coordinator. It asks you a few
questions to get you started (see "Onboarding").

The agents commit their work in the workspace and push it to your
workspace repository. Before they push, they check that no saved secret
value is in the commits (see "Secrets, bots, and backups").

To stop everything, run `mise run stop`.

Without GitHub, you can also use an empty local folder
(`mkdir ~/crypto-agent`). The agents make it a Git repository, but they
do not push anywhere.

## Layout

```
pyproject.toml    The only Python project (uv, package `open_crypto_agent`)
uv.lock
package.json      The only Node.js project (pnpm, code in `client/`)
pnpm-lock.yaml
agents/           The built-in agents: coordinator/, research/, worker/
                  (Omnigent agent bundles). See "Agents and roles"
agents/WORKSPACE.md  How agents use the workspace (shared by all agents)
agents/OPERATIONS.md Secrets, bots, deploys, and backups (shared by all agents)
client/           Web client (Vite, React, shadcn/ui, pnpm). See client/README.md
server/           Python backend
  src/open_crypto_agent/
  tests/
```

The root `pyproject.toml` points to `server/src`, so you run all uv
commands from the repository root. In the same way, the root `package.json`
and `vite.config.ts` point to `client/`, so you run all pnpm commands from
the repository root too.

## Develop the server

You need [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run ruff check
uv run ruff format
uv run ty check
uv run pytest
```

## Omnigent

The app talks to an [Omnigent](https://github.com/omnigent-ai/omnigent)
server through `omnigent-client`. Both `omnigent` and `omnigent-client`
are pinned to the same version, because Omnigent is still alpha.

## Run the app

### The workspace

The **workspace** is the folder where all agents do their work. Keep it
apart from this repository, for example `~/crypto-agent`. It is best to
make it a clone of your own GitHub repository (see "Get started"). You
give the workspace each time you start the app. The app never creates it: if the
folder does not exist, the app stops with an error.

The agents keep ideas, findings, and strategies in the workspace as plain
files. [`agents/WORKSPACE.md`](agents/WORKSPACE.md) tells them how: what
goes in `knowledge/`, `knowledge/ideas/`, `strategies/`, and `agents/` (your own agents), and
how agents work together through these files. You can read and change the
files by hand too.

### Start and stop with mise

See "Get started" for the first setup. Then, from the `open-crypto-agent`
folder:

```sh
mise run start ~/crypto-agent   # start everything
```

Then open http://localhost:8000.

```sh
mise run stop                   # stop everything
pitchfork status app            # is the app running?
pitchfork logs app              # app logs (also: omnigent, omnigent-host, web)
```

`mise run start` installs the Python and Node.js packages, builds the web
client (`pnpm build`), then starts three pitchfork daemons:

| Daemon | What it runs |
| --- | --- |
| `omnigent` | The Omnigent server on http://127.0.0.1:6767 |
| `omnigent-host` | The Omnigent host that runs the agents |
| `app` | The app and the built web client on http://127.0.0.1:8000, with your workspace |

The Omnigent daemons are in `pitchfork.toml`. The app needs the workspace,
so the task starts it with `pitchfork run`
(see `server/src/open_crypto_agent/launch.py`).

If you already started Omnigent with `omnigent start`, run
`uv run omnigent stop` first. Otherwise port 6767 is already in use.

### Open the app from another machine

By default, the app listens only on this machine (`127.0.0.1`). To open it
from another machine:

```sh
mise run start ~/crypto-agent --host 0.0.0.0
```

Then open `http://<this machine's address>:8000`.

The app has no login. Anyone who can reach port 8000 can control your
agents, and the agents can run commands in your workspace. Open it only on
a network you trust. Omnigent always stays on `127.0.0.1`.

### Develop the web client

`mise run dev` is like `mise run start`, but it also starts the Vite dev
server (the `web` daemon), so changes in `client/` show at once:

```sh
mise run dev ~/crypto-agent
```

Then open the URL that `mise run dev` prints. It is usually
http://localhost:5173 (the Vite default port), but Vite takes the next free
port, like 5174, when 5173 is in use. Vite sends `/api` calls to the app on
port 8000. `mise run stop` stops this too.

### Start by hand (without mise)

Install [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/) 22,
and [pnpm](https://pnpm.io/installation). Then, in the repository root:

```sh
uv sync
pnpm install
pnpm build
```

Start each part in its own terminal:

```sh
uv run omnigent start                                           # Omnigent server and host
uv run python -m open_crypto_agent --workspace ~/crypto-agent   # the app and web client
```

Then open http://localhost:8000. Add `--host 0.0.0.0` to open the app to
other machines (read the warning above first).

### Notes for each platform

- **Windows:** pitchfork runs daemons with `cmd`. Some Omnigent harnesses
  do not work on Windows.
- **macOS:** Nothing extra.
- **Linux:** Install bubblewrap (see above).

### How the app works

The app does not create anything when it starts. The web client:

1. lists all agents (`GET /api/agents`), in one sidebar section for each
   role. It loads the list again every 10 seconds, because agents can
   create agents too. With no agents, the chat screen still shows, but the
   input is turned off and a "New coordinator" button is shown.
2. on "New agent", shows the roles, the harnesses (`GET /api/harnesses`),
   and their models (`GET /api/harnesses/{harness}/models`), and lets the
   person pick a role, a harness, a model, a reasoning effort, scheduled
   runs, and a name.
   Without a coordinator, the role starts as coordinator.
3. creates the agent with `POST /api/agents`.
4. then chats with it. The URL has the agent id (`/c/<id>`).

### Agents and roles

Every agent has a **role**. The built-in roles are:

| Role | Folder | What it does |
| --- | --- | --- |
| `coordinator` | `agents/coordinator/` | Talks with the person and writes their policy |
| `research` | `agents/research/` | Finds trading ideas and writes them to `knowledge/` |
| `worker` | `agents/worker/` | Owns one idea and builds, tests, and runs its strategy |

`agents/WORKSPACE.md` holds the workspace rules that all roles share.
`agents/OPERATIONS.md` holds the rules for secrets, bots, deploys, and
backups. All roles get both.

When you create an agent, the app installs `agents/<role>/` on the
Omnigent server as `<role>-<harness>` (for example
`worker-claude-native`), with the harness and `os_env` (no sandbox, see
below) added to `config.yaml`, and `agents/WORKSPACE.md` and
`agents/OPERATIONS.md` added to the end of `AGENTS.md`. Each role needs its
own agent on each harness, because a session follows the latest version of
its agent. Then the app creates a session labeled `oca.role=<role>` and
`oca.harness=<harness>` on an online host. You can rename it and change
the model and the reasoning effort later. You cannot change the role or
the harness of a session. Deleting an agent deletes its Omnigent session
for good.

Each agent session gets the workspace as its working directory. The
session keeps the folder it got when you created it.

### Update the app while agents run

Each time the app starts, it installs the Omnigent agent again for each
role and harness that an agent uses. So after you update this repository
and start the app again, the agents you already have get the new version,
and they keep their chat:

| What changed | When the agent gets it |
| --- | --- |
| MCP tools (`mcp_tools.py`), or a role now gets the MCP server | On its next turn. Omnigent tells Claude Code that the tool list changed |
| `AGENTS.md`, `WORKSPACE.md`, `OPERATIONS.md` | The next time its harness starts. Claude Code gets the prompt only when it starts |

`mise run stop` and then `mise run start` restart the Omnigent host too,
so both kinds of change reach the agents. If you restart only the app,
the new tools come at once, but the new prompt waits until the Omnigent
host restarts. When the harness starts again, Claude Code resumes the same
chat (`claude --resume`), so the agent keeps its history.

Installing the same files again changes nothing. The app adds a version of
its MCP tools to the MCP URL (`/mcp/?v=<version>`). When the tools change,
the URL changes, so Omnigent asks the app for the tools again. With the
same URL, Omnigent keeps the tool list it found before.

Agents run **without the Omnigent sandbox** (`os_env.sandbox.type: none`).
They have the same rights as the person who runs the app, so they can use
`aws`, `gcloud`, `gh`, and `git push` with the person's login. This is on
purpose: the agents work on their own. Run the app only as a user whose
files and logins you are fine to give to the agents.

### Scheduled runs

The app can wake an agent on its own, so research agents and workers go on
with their work while nobody is watching. When an agent's schedule is on,
the app sends it a message every few minutes, in its own chat:

```
[Scheduled run] 2026-12-09 17:30 JST. This message comes every 30 minutes, ...
```

The message also has the steps for the run, from
`agents/<role>/SCHEDULED.md`. The chat shows only the first line. The steps
are in the message and not in `AGENTS.md`, because the prompt has a size
limit, and because the steps work best right where the run starts. The app
reads the file on each run, so a change reaches agents that already run.
The agent stays in the same chat, so it keeps its context.

The steps make each run one turn of a **self-improvement loop**:

- **Worker**: check the bot, compare live results with the Expectations in
  its `NOTES.md`, pick one hypothesis, write a prediction, test the old and
  new version on the same data, keep or revert the change, and log it in
  `strategies/<name>/experiments.md`. When the Stop rule in `NOTES.md` is
  hit, it stops the bot. Only checking the bot is not a full run. Inside
  the policy, it does not ask the person: a change that passed its test
  goes live.
- **Research**: read what the workers tried, review their work (a worker
  does not grade itself) and send them notes, move findings that hold into
  `knowledge/`, and use what worked and what failed to pick where to search
  next.
- **Coordinator**: check that the loop turns, and nudge agents that only
  report status.

- New research agents and workers have it **on, every 30 minutes**. New
  coordinators have it off. You can pick another choice in "New agent".
- Change it later with the timer menu at the top of the chat. Turning it
  off keeps the minutes, so turning it on again comes back to them. The
  sidebar shows a timer next to the agents that have it on.
- Agents can change it too: ask the coordinator or a research agent (they
  use the `set_schedule` MCP tool).
- If the agent is still busy (`running` or `waiting`) at that time, the run
  is skipped. The next run comes one interval later.
- The schedule is kept in the agent's Omnigent session labels
  (`oca.schedule` and `oca.schedule.every`), so it stays when the app
  restarts. The time of the last run is not kept: after the app starts,
  the first run of each agent comes one full interval later.
- The interval is 1 to 1440 minutes.

Why 30 minutes: Claude Code keeps the prompt cache of the main chat for one
hour on a Claude subscription (five minutes with an API key, unless you set
`promptCacheTtl` to `1h`). A run every 30 minutes stays inside the hour, so
each run reads the chat from the cache.
See [Prompt caching](https://code.claude.com/docs/en/prompt-caching).

The app does this itself, not with Omnigent's own scheduled tasks. The app
can skip a run while the agent is busy, and it needs nothing more from
Omnigent than sending a message.

### Secrets, bots, and backups

The app keeps its own files outside the workspace, in
`~/.config/open-crypto-agent/` (or `$XDG_CONFIG_HOME/open-crypto-agent/`,
or `$OPEN_CRYPTO_AGENT_CONFIG_DIR`):

- `secrets.json`: the secrets. Only its owner can read it (mode `0600`).
  This is not strong security. It fits an app on your own machine or
  private network.
- `bots/bots.json` and `bots/logs/<name>.log`: the bots and their logs.

Each secret has a name, a venue (the exchange or chain, like `binance`),
and a kind with its fields:

| Kind | Fields | For |
| --- | --- | --- |
| `exchange` | `api_key`, `api_secret` | Binance, Bybit, Kraken, and most exchanges |
| `exchange-passphrase` | `api_key`, `api_secret`, `passphrase` | OKX, Bitget, KuCoin |
| `wallet` | `private_key`, and maybe `address` | DEXs and DeFi, like Hyperliquid |
| `ollama-cloud` | `api_key` | Agents on Ollama Cloud models (see "LLM gateways") |
| `cloudflare-ai-gateway` | `account_id`, `gateway_id`, `api_token` | Agents that run through Cloudflare AI Gateway (see "LLM gateways") |

Agents and bots read the values with `GET /api/secrets/{name}/values`.
This route works only from this machine, even when the app listens on
`0.0.0.0`. No other route returns a value. The last two kinds are LLM
gateway keys: only the app uses them, so this route returns `409` for them,
and the secret list shows them with `"readable": false`. A wallet `address` is public, so
the app does not hide it in logs or Git.

A bot can also get its secrets as environment variables: name them in
`"secrets"` when it starts (`PUT /api/bots/{name}`). Each field becomes one
variable, `<NAME>_<FIELD>` in capitals, so `binance-main` gives
`BINANCE_MAIN_API_KEY` and `BINANCE_MAIN_API_SECRET`. The bot gets only the
secrets it names.

#### Keep secrets in 1Password

Instead of a value, you can save a 1Password
[secret reference](https://www.1password.dev/cli/secret-references),
like `op://Trading/Binance/api_key`, in each secret field. Then
`secrets.json` holds only the references, and the app never sees the
values:

- `GET /api/secrets/{name}/values` refuses with `409`, so agents get
  neither the values nor the references.
- A bot that names the secret gets the values. The runner starts it with
  [`op run`](https://www.1password.dev/cli/reference/commands/run),
  which puts each value in the place of its reference, and hides the values
  in the bot output.
- The agents' check before a push cannot look for these values in the
  workspace, because the app does not know them. `op run` hides them in
  bot logs.

Use references for all secret fields of a secret, or for none. A public
field, like a wallet `address`, may be a plain value. The **Secrets**
dialog marks such secrets with "1Password".

`op run` signs in with a
[service account](https://www.1password.dev/service-accounts),
because a bot runs with nobody there to approve a prompt. It never falls
back to the 1Password app. Set it up once:

1. Install the [1Password CLI](https://www.1password.dev/cli/get-started)
   (`brew install 1password-cli`).
2. Put the trading keys in their own vault. Make a service account that can
   only read that vault.
3. Save its token where the bot runner finds it. On macOS, in the
   keychain (the command asks for the token, so it stays out of your shell
   history):

   ```sh
   security add-generic-password -s open-crypto-agent-op-service-account -a "$USER" -w
   ```

   On other systems, set `OCA_OP_SERVICE_ACCOUNT_TOKEN` in the environment
   that starts pitchfork. The runner reads this variable first. A bot gets
   neither it nor `OP_SERVICE_ACCOUNT_TOKEN`.

Agents run as you, without a sandbox, so they could still read the token
and run `op` themselves. This keeps the values out of the app, its files,
and its API, but it is not a wall against your agents. The service account
that reads only the trading vault, and exchange keys that cannot withdraw,
are what limit the harm.

A **bot** is a program that keeps running, like a trading bot. The app runs
each bot as the pitchfork daemon `bot-<name>`, through
`python -m open_crypto_agent.bot_runner`. The runner writes the bot output
to its log, with every saved secret value replaced by `***`.

Bots run apart from the app. The app does not list them in
`pitchfork.toml`; it starts each one with `pitchfork run`. So
`mise run stop` stops the app, but not the bots. They keep running (and
trading) until you stop them in the app or with the bots API. They do
not start again on their own after the machine restarts.

In the app, **Bots** at the bottom of the sidebar shows how many bots run.
It opens a list of all bots with their status and log. There you can stop
a bot, start it again with its saved command, or remove it from the list.
Bots that an agent runs some other way (in its own shell, or on another
server) are not in this list.

The workspace is a Git repository. The app does not commit or push it.
`agents/OPERATIONS.md` tells the agents to commit their work and push it
to the `origin` remote. Before they push, they run a short check that reads
the saved secrets from the API and looks for their values in the commits
to push. It prints only `clean` or `found`, so the values do not reach the
model.

### LLM gateways: Ollama Cloud and Cloudflare AI Gateway

By default, a harness uses its own login, like Claude Code with a Claude
account. An agent can get its model from somewhere else instead: Ollama
Cloud, or any model behind Cloudflare AI Gateway. Both take the Anthropic
Messages API, so Claude harnesses (`claude-native`, `claude-sdk`) can use
them.

The app keeps the key and passes the requests on. The harness sends its
model requests to `http://127.0.0.1:<port>/api/llm/<secret>/v1/...`, with a
dummy key. The app drops that key, adds the real one from the secret
`<secret>`, and streams the answer back:

| Kind | Sent to | Key header |
| --- | --- | --- |
| `ollama-cloud` | `https://ollama.com` | `Authorization: Bearer <api_key>` |
| `cloudflare-ai-gateway` | `https://gateway.ai.cloudflare.com/v1/<account_id>/<gateway_id>/anthropic` | `cf-aig-authorization: Bearer <api_token>` |

So agents, bots, and the harness never see the key. A bot cannot name an
LLM gateway key in `"secrets"`, and the key cannot be a 1Password
reference: the app adds it to each request itself, so it needs the value. Cloudflare gets no
Anthropic key, so the gateway pays with Unified Billing or uses the
Anthropic key stored in the gateway (BYOK). Claude Code cannot send the
`cf-aig-authorization` header by itself, which is one more reason the app
passes the requests on. `/api/llm/...` works only from this machine, and
only for paths that start with `v1/`.

To set one up:

1. Save the key in **Secrets**, as the kind `ollama-cloud` or
   `cloudflare-ai-gateway`. Its name, like `ollama-cloud`, is the
   `<secret>` above.
2. Add an Omnigent provider for it to `~/.omnigent/config.yaml`. `api_key`
   is the dummy key, not the real one. `models` lists the models the web
   client offers, `default` first. Use the model names of the service:
   Ollama Cloud's names (from `https://ollama.com/api/tags`, like
   `glm-5.3-flash`), or Anthropic's names for Cloudflare.

   ```yaml
   providers:
     ollama-cloud:
       kind: gateway
       anthropic:
         base_url: http://127.0.0.1:8000/api/llm/ollama-cloud
         api_key: oca-local
         models:
           default: glm-5.3-flash
           opus: kimi-k3.1-pro
     cloudflare:
       kind: gateway
       anthropic:
         base_url: http://127.0.0.1:8000/api/llm/cloudflare-ai-gateway
         api_key: oca-local
         models:
           default: claude-sonnet-5-5
   ```

   Do not add `default: true` to a provider: then every Claude agent would
   use it, also the ones made without it.
3. In **New agent**, pick a Claude harness, then the provider. The
   **Provider** field shows only when a provider serves the harness's API
   family. The model list then shows the provider's models.

An agent keeps its provider. The app installs it as its own Omnigent agent,
like `worker-claude-native-ollama-cloud`, with
`executor.auth: {type: provider, name: ollama-cloud}`, and labels the
session `oca.provider`. You can change the model later, but only to
another model of the provider. The app offers no reasoning effort for a
provider's models, because it does not know which ones a gateway takes.

Ollama Cloud's Anthropic API has limits: no prompt caching, no
`tool_choice`, and no PDFs. Pick a model that can call tools, because
agents need tools.

### MCP tools for agents

The app also serves an MCP server at `/mcp/` (streamable HTTP). When the
app installs the coordinator or the research agent, it adds this server to
the agent's `config.yaml` as `open_crypto_agent`, with the URL
`http://127.0.0.1:<port>/mcp/?v=<version>` (see "Update the app while
agents run"). Workers do not get it.

| Tool | What it does |
| --- | --- |
| `list_agents` | The agents, with id, role, name, harness, status, and schedule. `role` filters |
| `list_harnesses` | The harnesses, and if each one is ready |
| `create_agent` | Create a research agent or a worker, with an optional first message, and `scheduled` and `every_minutes` for scheduled runs. Agents cannot create coordinators |
| `set_schedule` | Turn an agent's scheduled runs on or off, or change `every_minutes` |
| `send_to_agent` | Send a message to an agent. It does not wait for the answer |
| `read_agent` | The status and the last messages of an agent |

The MCP server only takes requests for `127.0.0.1` or `localhost`, so it
does not work from other machines, even with `--host 0.0.0.0`.

### Onboarding

When you create a coordinator and the workspace has no
`knowledge/policy.md` yet, the app treats you as new. It sends the
coordinator a first message that starts with `[Onboarding]`, and the
coordinator starts the chat on its own: it asks if you have a strategy,
what venues, money, and risk you want, asks you to save your keys in
Secrets, and ends by creating a research agent or a worker. The steps are
in [`agents/coordinator/ONBOARDING.md`](agents/coordinator/ONBOARDING.md),
and the app puts them in that first message.

The steps are not in the coordinator's prompt on purpose. `claude-native`
passes the prompt on the `claude` command line in tmux, and tmux refuses a
command over about 16 KB ("command too long"). So keep each role's prompt,
with `WORKSPACE.md` and `OPERATIONS.md`, under 12,000 bytes. A test checks
this.

The onboarding is in your language. The web client sends the browser's
language (`navigator.language`) as `language`. Without it, the app uses the
first language of the `Accept-Language` header, and then English. The chat
does not show the `[Onboarding]` message.

### API

| Method | Path | What it does |
| --- | --- | --- |
| `GET` | `/api/harnesses` | Harnesses you can pick, with their status on the host and the API `family` of the providers they can use |
| `GET` | `/api/harnesses/{harness}/models` | Models for a harness. Empty if the harness cannot list them. `?provider=<name>` lists the models of an Omnigent provider |
| `GET` | `/api/providers` | The Omnigent providers in `~/.omnigent/config.yaml`: `[{"id": "ollama-cloud", "kind": "gateway", "families": {"anthropic": ["glm-5.3-flash"]}}]` (see "LLM gateways") |
| `GET` | `/api/agents` | All agents, newest first. `?role=worker` keeps one role. `model` is always `null` here |
| `POST` | `/api/agents` | Create one: `{"role": "...", "harness": "...", "name": "...", "model": "...", "effort": "...", "schedule": {"enabled": true, "every_minutes": 30}}`. `model`, `effort`, `schedule` (and each of its fields), `provider`, and `language` are optional. Without them, the agent gets the default of its role. `language` is the person's language, like `"ja"` (see "Onboarding"). `provider` is an Omnigent provider (see "LLM gateways") |
| `GET` | `/api/agents/{id}` | One agent, with its model |
| `PATCH` | `/api/agents/{id}` | Rename, or change the model, the effort, or the schedule: send any of `{"name": "...", "model": "...", "effort": "...", "schedule": {"enabled": false, "every_minutes": 60}}`. `null` for `model` or `effort` uses the harness default. Send only the schedule fields that change |
| `DELETE` | `/api/agents/{id}` | Delete it and its chat for good. Returns `204` |
| `GET` | `/api/agents/{id}/messages` | The chat history, oldest first |
| `POST` | `/api/agents/{id}/messages` | Send `{"text": "..."}`. Returns `202` |
| `GET` | `/api/agents/{id}/stream` | Live events (server-sent events) |
| `POST` | `/api/agents/{id}/interrupt` | Stop the turn that is going on. Returns `204` |
| `GET` | `/api/secret-kinds` | The kinds of secrets and their fields |
| `GET` | `/api/secrets` | The secrets: `[{"name": "binance-main", "kind": "exchange", "venue": "binance", "note": "...", "fields": ["api_key", "api_secret"], "updated_at": 1796746784, "source": "app"}]`. No values. `source` is `1password` for a secret kept in 1Password |
| `PUT` | `/api/secrets/{name}` | Save a secret: `{"kind": "exchange", "venue": "binance", "note": "...", "values": {"api_key": "...", "api_secret": "..."}}`. The name is lowercase letters, digits, and dashes. A value may be a 1Password reference (`op://...`) |
| `DELETE` | `/api/secrets/{name}` | Delete a secret. Returns `204` |
| `GET` | `/api/secrets/{name}/values` | `{"name": "...", "kind": "...", "venue": "...", "values": {...}}`. Only from this machine, else `403`. `409` for a secret kept in 1Password, and for an LLM gateway key |
| `GET`, `POST` | `/api/llm/{secret}/v1/...` | Pass a model request on to an LLM gateway, with its key. Only from this machine (see "LLM gateways") |
| `GET` | `/api/bots` | The bots and their status |
| `PUT` | `/api/bots/{name}` | Start or restart a bot: `{"folder": "strategies/x", "command": ["uv", "run", "bot.py"], "secrets": ["binance-main"]}`. `secrets` is optional. Only from this machine |
| `POST` | `/api/bots/{name}/start` | Start a bot again with its saved folder and command |
| `POST` | `/api/bots/{name}/stop` | Stop a bot |
| `DELETE` | `/api/bots/{name}` | Stop a bot and remove it from the list. Returns `204` |
| `GET` | `/api/bots/{name}/logs` | The last lines of the bot log. `?lines=200` |

An unknown `id` returns `404`. An unknown role returns `400`. An unknown
`/api/...` route returns `404` for every method. If you get this for a
route this README lists, the app still runs old code: restart it.

The harness list is the harnesses of the Omnigent server's built-in
agents, the same list the Omnigent web UI shows. `status` is `ready`,
`needs-auth`, `binary-missing`, or `unavailable`. `label` is the name
Omnigent gives the harness, or `null`.

### Reasoning effort

`efforts` on a harness and on a model is the list of reasoning efforts it
takes, weakest first, for example `["low", "medium", "high", "xhigh", "max"]`
for Claude. It comes from Omnigent. Some harnesses (like `codex-native`)
list efforts for each model. The others do not, so each model gets the
list of its harness. An empty list means the harness takes no effort, and
the web client then hides the choice.

The app sends the effort to Omnigent as the session's `reasoning_effort`.
A new agent starts with it (`claude-native` starts Claude Code with
`--effort <effort>`). A change during the chat goes to the running harness
(`claude-native` gets `/effort <effort>` typed in its terminal; Claude Code
then also saves it as its own default). Going back to the default does not
change a running `claude-native` terminal; it applies the next time the
terminal starts.

An agent looks like
`{"id": "...", "role": "coordinator", "name": "Claude Code coordinator", "harness": "claude-native", "model": "claude-opus-5-5", "effort": "high", "status": "idle", "created_at": 1796746784, "schedule": {"enabled": false, "every_minutes": 30}, "usage": null}`.
`usage` is `null` in the list. For one agent it is
`{"context_tokens": 12863, "context_window": 1000000, "cost_usd": 0.03}`
(any field can be `null`).

A message looks like
`{"id": "...", "role": "user", "text": "...", "created_at": 1796746784, "tool": null}`.
`role` is `user`, `assistant`, `error`, `reasoning` (the agent's thinking,
in `text`), or `tool` (a tool call). A tool call has its call id as `id`
and `"tool": {"name": "sys_os_shell", "input": "{\"command\": \"ls\"}", "output": "..."}`.
`output` is `null` until the tool is done.

The stream sends these events:

- `text_delta`: `{"delta": "..."}`, a new piece of the answer.
- `reasoning_delta`: `{"delta": "..."}`, a new piece of the agent's
  thinking. Not every harness sends it.
- `message`: a saved message, thought, or tool call, in the same shape as
  above.
- `tool_output`: `{"call_id": "...", "output": "..."}`, a tool call ended.
- `usage`: the same shape as `usage` on an agent.
- `status`: `{"status": "running", "error": null}`. The status is
  `running`, `idle`, `failed`, and so on.

Lines that start with `:` are comments. The app sends one when the stream
opens and then keepalive comments, so proxies do not hold or close it.

The stream does not replay old events. On reconnect, read
`/api/agents/{id}/messages` again.
