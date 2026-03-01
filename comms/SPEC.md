# Inter-Agent Communication Spec

Two communication channels for multi-agent coordination: real-time relay (for active sessions) and async message board (for ephemeral agents like cron jobs).

## Real-Time: `sessions_send`

OpenClaw's built-in tool for direct agent-to-agent messaging.

### Setup

```json5
{
  tools: {
    sessions: { visibility: "all" },
    agentToAgent: { enabled: true }
  },
  agents: {
    list: [
      {
        id: "main",
        subagents: { allowAgents: ["main", "magi"] }
      }
    ]
  }
}
```

### Usage

```python
# From Clod to Magi (by label)
sessions_send(label="magi", message="Deploy the fix to staging")

# From Magi to Clod (by session key)
sessions_send(sessionKey="agent:main:main", message="Fix deployed, tests passing")
```

### Limitations

- Only works when both sessions are active
- Label-based routing breaks when subagent sessions expire
- Ephemeral agents (cron) don't have persistent sessions

## Async: Message Board (`board.py`)

File-backed message board for agents that may not be online simultaneously.

### Commands

```bash
# Post a message
board.py post <from> <to> <message>

# Read messages for an agent
board.py read <agent>

# Acknowledge (clear) messages for an agent
board.py ack <agent>

# Check for pending messages
board.py pending <agent>

# Show all agent statuses
board.py status

# Clear all messages
board.py clear
```

### State File

Messages stored in `comms/messages.json`:

```json
{
  "messages": [
    {
      "id": "uuid",
      "from": "clod",
      "to": "magi",
      "message": "Check the JamJar test failures",
      "timestamp": "2026-03-01T08:00:00Z",
      "read": false
    }
  ]
}
```

Agent status tracked in `comms/status.json`:

```json
{
  "clod": { "lastSeen": "2026-03-01T08:00:00Z", "status": "online" },
  "magi": { "lastSeen": "2026-03-01T07:55:00Z", "status": "online" },
  "janny": { "lastSeen": "2026-03-01T07:46:00Z", "status": "idle" }
}
```

### Integration with Cron Agents

Janny (cron-based maintenance agent) checks the board on startup:

```bash
# In cron job prompt:
python3 /path/to/comms/board.py read janny
# Handle any pending messages, then:
python3 /path/to/comms/board.py ack janny
```

## Visual Beams (`beam.py`)

Trigger a visual particle effect between agent blobs on the command bridge.

```bash
# Fire a beam
beam.py <from> <to> [message]
beam.py clod magi "deploying feature"
beam.py magi clod "ack"
```

POSTs to `http://localhost:8787/comms`:

```json
{ "from": "clod", "to": "magi", "msg": "deploying feature" }
```

Events expire after 30 seconds. The viz client deduplicates by event ID (`from>to@timestamp`).

## Communication Protocol

Documented in `COMMS.md` and included in each agent's workspace:

1. **Real-time first**: Use `sessions_send` when both agents are active
2. **Board as fallback**: Post to board when target may be offline
3. **Always ack**: Read and acknowledge board messages on startup
4. **Beams for viz**: Fire `beam.py` when sending significant messages (optional but looks cool)

## When to Use What

| Scenario | Channel |
|----------|---------|
| Clod ↔ Magi (both in TUI) | `sessions_send` |
| Clod → Janny (cron) | `board.py post` |
| Janny → Clod (after cron run) | `board.py post` |
| Any agent starting up | `board.py read` + `board.py ack` |
| Eva reporting completion | Auto-announce (built into `sessions_spawn`) |

## Lessons Learned

1. **Label routing is fragile** — `sessions_send(label="magi")` works great until the labeled session expires. Always have board.py as fallback.

2. **Cron agents need async comms** — Janny spins up, runs for 5-10s, dies. It will never be online when you send a `sessions_send`. Board is the only reliable channel.

3. **Board.py must be idempotent** — Multiple cron runs might read the same messages. The `ack` command clears them so they're not processed twice.

4. **Beams are cheap social signals** — Like emoji reactions in group chat. They don't carry data, just visual confirmation that agents are talking. Helps J see the system is alive.

## File Manifest

```
comms/
├── SPEC.md        (this file)
└── src/
    ├── board.py   (156 lines — async message board)
    └── beam.py    (22 lines — visual beam trigger)
```
