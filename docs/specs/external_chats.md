# Claude Code and Antigravity CLI in the chat

Status: **implemented, off by default**. Architecture: §2.37 of
[PROJECT_DESIGN.md](../../PROJECT_DESIGN.md). Do not confuse it with
[external_agents.md](external_agents.md), where an agent in a terminal drives
OpalaBot's window over MCP, or with [acp.md](acp.md), where OpalaBot's own agent
answers in an ACP editor. Here OpalaBot is the ACP **client**: the window's chat
panel shows a conversation that Claude Code or Antigravity CLI holds.

## Decisions

1. **An option, off by default** (`external_chats_enabled` in `ui_settings.json`,
   Settings > External agents in the chat). Off, no agent program is looked for or started, the
   ACP package is not imported, and the window makes one request: whether it is on.
2. **The built-in agent does not change.** Its chats, store, turn (`handle_run`) and
   interface are the same with the option on. The terminal button, the plugins, the MCP
   access and Claude Code in the context actions (§2.13.6) also stay as they are.
3. **A chat belongs to the agent that started it, and its id says so**:
   `ext:<agent>:<session>`. The server recognizes such an id before every built-in route
   (`external_chats.named_chat`), so a request about it cannot reach the built-in store.
4. **What the agent cannot do is refused, never imitated.** `ExternalChats.handle`
   answers the requests an external chat supports; any other gets 409 `external_chat`
   with the reason. The window hides those controls: editing a message, branching,
   resuming, clearing, model and effort selectors, web search, prompt evolution.
5. **The conversations stay in the agent's own history.** OpalaBot keeps no copy, so
   they are not in the chats export, the cloud mirror, the phone or the chat search.
6. **The user's sign-in, whatever it is.** OpalaBot shows no login of its own and never
   reads, stores or passes on a credential; signing in runs `claude auth login` or
   `agy login` in a terminal. It removes no way of signing in: an API key in the user's
   own environment is left there, and the settings say when Claude Code uses one, since
   its messages are then billed to it. The keys OpalaBot loaded for **its own** models are
   not given to the agents (`ide_server._external_agent_env`, from the environment the
   process was started with).
7. **Programs unmodified, from their publishers.** Claude Code from Anthropic, `agy` from
   Google, Node.js from nodejs.org, each checked against the published checksum; the
   adapter from npm, at a pinned version, without install scripts. Nothing is downloaded
   without the user agreeing to a question that lists it.

## How each agent is reached

| Agent | Command | Needs |
| --- | --- | --- |
| Antigravity CLI | `agy acp` | `agy` 1.6.4 or newer |
| Claude Code | `node claude-agent-acp` with `CLAUDE_CODE_EXECUTABLE` | Claude Code 2.1.327, Node.js 22, adapter 0.120.1 |

The adapter goes to `<opalabot home>/agent/claude/<version>`; Node.js, only when the
computer has none new enough, to `<opalabot home>/agent/node/<version>`; `agy` to
`<opalabot home>/bin`; Claude Code where its own installer puts it (`~/.local/bin`).

## A turn

- One process per agent, started at the first request and again after it is lost. One
  turn at a time in the window, by the same slot the built-in agent uses, so Stop, the
  "already running" refusal and keep-awake work without a second mechanism.
- The agent works on the disk. When a tab has unsaved text the window asks to save it
  before sending; refusing gives the message back to the composer.
- The open file, the other tabs and the selection go with the message as one resource
  under `opalabot://editor`, removed again when the history is read.
- A message typed during a turn waits in the window and starts the next one: ACP has no
  way to add to a running turn.
- The turn's checkpoint is taken around it, labelled with the agent, unless the Git
  strategy is `none`. The agent's process has `OPALABOT_CHAT` set, and
  `opalabot agent-hook` does nothing under it, so OpalaBot's plugin installed in the same
  agent does not take a second one.
- With external agent access on (§2.34), the session also gets `opalabot mcp`.
- A permission the agent asks for opens the confirmation dialog with the agent's own
  choices. A question open when the turn stops is answered `cancelled`, never allowed.

## Limits

- `agy` 1.6.4 offers neither rename nor delete over ACP: the buttons are hidden.
- The snap's confinement may hide the programs, as for §2.34.
- **Terms.** Anthropic's (https://code.claude.com/docs/en/legal-and-compliance) and
  Antigravity's (https://antigravity.google/terms) apply to the user's own account. Read
  them again before distributing a change to how the agents are signed in or started.
