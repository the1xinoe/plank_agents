# Infrastructure Spec: Always-On Agent on a VPS

How to run a persistent AI agent on a cheap VPS with a Mac client for local access. The agent is always reachable, survives reboots, and can control a remote MacBook.

## Architecture

```
┌──────────────────────────────────┐
│          Hetzner VPS             │
│   Ubuntu 24.04 / 8 vCPU / 16GB  │
│                                  │
│   ┌──────────────────────────┐   │
│   │   OpenClaw Gateway       │   │
│   │   systemd (Restart=always)│  │
│   │   loopback:18789         │   │
│   └──────────┬───────────────┘   │
│              │                    │
│   ┌──────────┴───────────────┐   │
│   │   Agent Workspaces       │   │
│   │   ~/.openclaw/workspace/ │   │
│   │   - memory/, comms/      │   │
│   │   - tools/, projects/    │   │
│   │   - knowledge graph DB   │   │
│   └──────────────────────────┘   │
│                                  │
│   ┌──────────────────────────┐   │
│   │   Cron Agents            │   │
│   │   (ephemeral Sonnet)     │   │
│   └──────────────────────────┘   │
│                                  │
└──────────────┬───────────────────┘
               │ SSH tunnel (autossh)
               │ ports: 18789, 8787
┌──────────────┴───────────────────┐
│          MacBook (Node)          │
│   LaunchAgent: ai.openclaw.node  │
│   LaunchAgent: ai.openclaw.tunnel│
│   Browser, system caps           │
│   TUI client (`clod` alias)      │
└──────────────────────────────────┘
```

## Key Components

### Gateway (systemd)
- `openclaw.service` with `Restart=always` — survives clean exits AND crashes
- Loopback-only binding (never expose gateway port publicly)
- Auth: Claude Max Pro subscription via setup/OAuth token (NOT API key)
- Never restart from inside the agent — use `systemd-run --on-active=3s /bin/systemctl restart openclaw.service` to schedule restart outside the gateway's cgroup

### SSH Tunnel (autossh)
- Mac LaunchAgent (`ai.openclaw.tunnel`) runs autossh with `ServerAliveInterval=30`
- Forwards gateway port (18789) and any service ports (e.g., 8787 for viz)
- Mac initiates all connections — VPS has no reverse SSH access to Mac
- Key-based auth only, no passwords

### Mac Node
- Paired via OpenClaw node protocol
- Capabilities: `browser`, `system` (system.run, browser.proxy)
- Allowlisted binaries for direct execution
- `osascript` is the escape hatch: `do shell script "any command"`
- Retina displays: multiply model-returned coordinates by ~1.25 for click tools

### Security
- UFW: allow SSH (22) only, deny all other inbound
- Fail2ban active
- Non-root user for everything
- Gateway never exposed publicly (loopback only, SSH tunnel for access)
- 2GB swap (prevents OOM kills)

## Auth Model (Critical Lesson)

**Claude Max Pro ($200/mo) ≠ Anthropic API credits.** These are completely separate:

| | Max Pro Subscription | API Credits |
|---|---|---|
| Auth | setup/OAuth token via claude.ai | ANTHROPIC_API_KEY |
| Gateway | ✅ Primary auth | ❌ Never use for gateway |
| Use for | All agent sessions | Extraction scripts only |
| Token location | `auth-profiles.json` | `.secrets` file |

Setting `ANTHROPIC_API_KEY` in the gateway env will cause it to try API auth (which has no credits) and fail silently. Always use the token auth path.

## File Transfer: VPS ↔ Mac

**Mac → VPS:** Direct SCP works (Mac has SSH key to VPS)
**VPS → Mac:** Not possible directly. Have Mac pull FROM VPS instead.

```bash
# On Mac: pull a file from VPS
scp clod@195.201.136.151:/path/to/file ~/Desktop/

# NEVER: base64 through node commands, temp HTTP servers, or reverse tunnels
```

## Restart Technique

Never run `systemctl restart` from inside the agent process — the agent runs AS the service, so restarting kills your own process before the restart completes.

```bash
# Schedule restart as a transient systemd unit (runs outside gateway cgroup)
sudo systemd-run --on-active=3s /bin/systemctl restart openclaw.service
```

## Lessons Learned

1. **`.bashrc` not sourced in non-interactive shells.** Tools like Foundry, Bun — add to `.profile` too. Use full paths in exec calls.
2. **Webchat breaks hex strings.** Don't paste gateway tokens through chat — use SSH subshell patterns.
3. **`Restart=always` not `on-failure`.** Clean SIGTERM exits (compaction, config reload) should also restart.
4. **systemd service initial setup:** Don't bake API keys into the unit file. Use `EnvironmentFile=` pointing to a secured env file.
5. **Swap matters.** LLM extraction + QMD embedding model can spike memory. 2GB swap prevents hard OOM kills.
