# Multi-Agent Spec: Agent Teams on OpenClaw

How to run multiple AI agents with distinct identities, roles, and communication channels on a single OpenClaw gateway.

## Architecture

```
                    ┌─────────────────┐
                    │   J (Human)     │
                    │   Webchat/TUI   │
                    └────────┬────────┘
                             │
              ┌──────────────┴──────────────┐
              │       OpenClaw Gateway       │
              │     (single instance)        │
              └──┬──────────┬───────────┬────┘
                 │          │           │
          ┌──────┴──┐ ┌────┴────┐ ┌────┴────┐
          │  Clod   │ │  Magi   │ │  Janny  │
          │  (main) │ │ (agent) │ │  (cron) │
          │  Opus   │ │ Sonnet  │ │ Sonnet  │
          │ Always  │ │On-demand│ │Ephemeral│
          └─────────┘ └─────────┘ └─────────┘
```

## Agent Roster

| Agent | Role | Model | Lifecycle | Identity |
|-------|------|-------|-----------|----------|
| **Clod** 🪨 | Commander | Opus | Always-on (main) | Direct, competent, no fluff |
| **Magi** 🔮 | 2nd Command / Programmer | Sonnet | On-demand (subagent) | Precise, ships clean code |
| **Janny** 🌿 | Memory Maintenance | Sonnet | Ephemeral (cron) | Runs tasks, goes to sleep |

## Setting Up a New Agent

### 1. Create the agent
```bash
openclaw agents add magi \
  --workspace ~/.openclaw/workspace/agents/magi \
  --model anthropic/claude-sonnet-4-6 \
  --non-interactive
```

### 2. Set identity
```bash
openclaw agents set-identity --agent magi --name "Magi" --emoji "🔮"
```

### 3. Allow spawning from main agent
Edit `openclaw.json` — add to the main agent's config:
```json
{
  "id": "main",
  "subagents": {
    "allowAgents": ["main", "magi"]
  }
}
```

### 4. Enable cross-agent communication
```bash
openclaw config set tools.sessions.visibility all
openclaw config set tools.agentToAgent.enabled true
# Restart gateway to apply
```

### 5. Create workspace files
```
agents/magi/
├── AGENTS.md      # Role, tools, comms protocol
└── IDENTITY.md    # Name, emoji, vibe
```

### 6. Spawn the agent
From the main agent, use `sessions_spawn`:
```
sessions_spawn(agentId="magi", task="...", mode="run", label="magi")
```

## TUI Access

Each agent gets its own TUI session using the compound session key format:

```bash
# Direct to agent
openclaw tui --session agent:magi:main

# Or connect and switch
openclaw tui --session main
# Then: Ctrl+G or /agent magi
```

### Aliases
```bash
alias magi="openclaw tui --session agent:magi:main"
alias bridge='<script that opens both TUIs side by side>'
```

## Communication

### Real-Time: `sessions_send`
For agents with active sessions:
```
# Main → Magi
sessions_send(label="magi", message="...")

# Any agent → any agent (with agentToAgent.enabled)
sessions_send(sessionKey="agent:magi:main", message="...")
```

### Async: Message Board
File-backed (`comms/board.py`) for agents that aren't always running:

```bash
# Post a message
python3 comms/board.py post clod magi "implement feature X"

# Read messages
python3 comms/board.py read magi

# Acknowledge
python3 comms/board.py ack magi

# Broadcast to all
python3 comms/board.py post clod all "heads up: schema changed"

# Update status
python3 comms/board.py status magi active "implementing feature X"

# View all statuses
python3 comms/board.py status
```

### Status Tracking
`comms/status.json` — each agent updates on boot/completion:
```json
{
  "clod": {"status": "active", "since": "...", "doing": "..."},
  "magi": {"status": "active", "since": "...", "doing": "..."},
  "janny": {"status": "idle", "lastRun": "..."}
}
```

### Cron Agent Integration
Cron agents (like Janny) check the board on every run:
```
## Step 0 of every cron task:
python3 comms/board.py read janny
python3 comms/board.py ack janny
python3 comms/board.py status janny active "running"
# ... do work ...
python3 comms/board.py status janny idle
```

## Task Delegation Pattern

```
J (human) → Clod (commander) → Magi (programmer)
                                    │
                                    ├── implements feature
                                    ├── runs tests
                                    ├── reports back to Clod
                                    │
Clod relays result to J ←───────────┘
```

1. J describes what they want to Clod
2. Clod formulates a clear task with acceptance criteria
3. Clod sends to Magi via `sessions_send`
4. Magi implements, tests, reports back
5. Clod reviews and relays to J

## Model Selection Strategy

- **Opus** for commander: complex reasoning, conversation, judgment calls
- **Sonnet** for programmers: fast, good at code, cheaper for iterative work
- **Sonnet** for maintenance: mechanical tasks don't need Opus-level reasoning

## Workspace Layout

```
~/.openclaw/workspace/
├── AGENTS.md              # Main agent operating manual
├── SOUL.md                # Main agent personality
├── USER.md                # Human profile
├── IDENTITY.md            # Main agent identity
├── MEMORY.md              # Long-term curated memory
├── HEARTBEAT.md           # Periodic check tasks
├── memory/                # Daily notes
│   └── YYYY-MM-DD.md
├── comms/                 # Inter-agent communication
│   ├── COMMS.md           # Protocol spec
│   ├── board.py           # Message board CLI
│   ├── board.json         # Message store
│   └── status.json        # Agent statuses
├── agents/                # Sub-agent workspaces
│   └── magi/
│       ├── AGENTS.md
│       └── IDENTITY.md
├── tools/
│   └── knowledge-graph/   # Graph DB, extraction, viz
└── projects/              # Code projects
```

## Key Config (openclaw.json)

```json
{
  "agents": {
    "list": [
      {
        "id": "main",
        "subagents": { "allowAgents": ["main", "magi"] }
      },
      {
        "id": "magi",
        "workspace": "~/.openclaw/workspace/agents/magi",
        "model": "anthropic/claude-sonnet-4-6",
        "identity": { "name": "Magi", "emoji": "🔮" }
      }
    ]
  },
  "tools": {
    "sessions": { "visibility": "all" },
    "agentToAgent": { "enabled": true }
  }
}
```

## Lessons Learned

1. **`--session magi` ≠ agent magi.** It creates a session *named* "magi" under the default agent. Use `--session agent:magi:main` or `/agent magi` in the TUI.
2. **Subagent allowlists**: Must explicitly add agents to `subagents.allowAgents` — default is self-only.
3. **Two config flags for cross-agent chat**: Need BOTH `tools.sessions.visibility=all` AND `tools.agentToAgent.enabled=true`.
4. **Ephemeral vs persistent**: Cron agents don't need persistent sessions. `mode="run"` spawns, executes, dies. Clean.
5. **Message board > shared files**: Structured async comms with read/ack tracking beats dumping notes in shared files.
6. **Model per role**: Don't run everything on Opus. Sonnet handles code and maintenance at 1/5 the cost.
