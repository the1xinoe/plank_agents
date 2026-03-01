# COMMS.md — Inter-Agent Communication Protocol

## Agents

| Agent | Role | Session Type | Comms Method |
|-------|------|-------------|--------------|
| Clod  | Commander | Persistent (main) | Real-time: `sessions_send` / Async: board |
| Magi  | 2nd Command / Programmer | On-demand (`agent:magi:subagent:*`) | Real-time: `sessions_send` / Async: board |
| Janny | Memory Maintenance | Ephemeral (cron) | Async only: board |

## Real-Time Communication (sessions_send)

For agents with active sessions, use the `sessions_send` tool:

```
# Clod → Magi
sessions_send(label="magi", message="...")

# Magi → Clod  
sessions_send(sessionKey="webchat:main:...", message="...")
```

Messages arrive as user-role messages in the target session.

## Async Communication (Message Board)

For agents that aren't always running (Janny) or for non-urgent messages:

### Post a message:
```bash
python3 /home/clod/.openclaw/workspace/comms/board.py post <from> <to> "<message>"
```

### Read messages for you:
```bash
python3 /home/clod/.openclaw/workspace/comms/board.py read <agent>
```

### Acknowledge (mark read):
```bash
python3 /home/clod/.openclaw/workspace/comms/board.py ack <agent>
```

Messages are stored in `comms/board.json`. Each message has: from, to, timestamp, body, read status.

## Task Handoff Protocol

When assigning work to another agent:
1. Post a clear task description (what, why, where, acceptance criteria)
2. For Magi: use `sessions_send` if active, otherwise post to board
3. For Janny: always post to board (Janny checks on each cron run)
4. Receiving agent acknowledges receipt, then reports completion the same way

## Status File

`comms/status.json` — each agent updates their status on boot/completion:
```json
{
  "clod": {"status": "active", "since": "...", "doing": "..."},
  "magi": {"status": "active", "since": "...", "doing": "..."},
  "janny": {"status": "idle", "lastRun": "...", "nextRun": "..."}
}
```
