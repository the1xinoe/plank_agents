# Mac ↔ VPS Node Architecture

How to run an AI agent on a VPS that can reach out and control a MacBook sitting on a desk somewhere. Covers: OpenClaw node pairing, SSH tunnels, auto-start on both sides, remote command execution, GUI automation, audio playback, file transfer, and all the things that go wrong.

## Overview

```
┌─────────────────────┐              ┌─────────────────────┐
│     VPS (Hetzner)   │              │    MacBook (desk)    │
│                     │◄── SSH ─────►│                      │
│  OpenClaw Gateway   │   tunnels    │  OpenClaw Node       │
│  Agent runtime      │              │  TUI (chat interface)│
│  tmux services      │              │  Mic capture         │
│  Web servers        │              │  GUI automation      │
│  Knowledge graph    │              │  Audio playback      │
│                     │              │  Screenshots         │
└─────────────────────┘              └──────────────────────┘
```

The agent lives on the VPS. The Mac is a peripheral — the agent reaches into it to take screenshots, play audio, run AppleScript, automate GUIs, and capture ambient audio. The Mac connects to the VPS via SSH tunnels and OpenClaw's node protocol.

## Architecture

### What runs where

**VPS (always-on, the brain):**
- OpenClaw gateway (websocket + HTTP API)
- Agent sessions (main, sub-agents, cron jobs)
- Knowledge graph (SQLite)
- Web services in tmux (dashboards, webhooks, etc.)
- Ambient audio monitor (processes transcripts from Mac mic)
- TTS generation (Edge TTS)

**Mac (laptop, the body):**
- OpenClaw node daemon (receives commands from gateway)
- TUI chat interface (terminal-based UI for talking to the agent)
- Ambient mic capture (VAD + WhisperKit → streams to VPS)
- Audio playback (afplay for TTS output)
- Screenshots, GUI automation (screencapture, cliclick, osascript)

### Communication Flow

```
Agent (VPS) ──► Gateway ──► Node Protocol ──► Mac Node Daemon ──► Execute Command
                                                                         │
                                                                    ◄────┘
                                                              stdout/stderr/exit code
```

The agent calls `nodes(action="run", node="MacBook", command=[...])` and gets back stdout, stderr, and exit code. That's the fundamental primitive. Everything else is built on top of it.

## Setup

### 1. VPS: Install OpenClaw + Gateway

```bash
# Install OpenClaw
npm install -g openclaw

# Run setup wizard
openclaw config

# Start gateway
openclaw gateway start
```

The gateway listens on port 18789 by default (websocket + HTTP). It handles:
- Agent sessions
- Chat completions API (proxies to Anthropic/OpenAI)
- Node protocol (commands to/from paired devices)
- Webhook endpoints

### 2. Mac: Install OpenClaw + Pair

```bash
# Install OpenClaw
npm install -g openclaw

# Configure to connect to VPS gateway
openclaw config
# Set gateway URL to ws://127.0.0.1:18789 (will tunnel to VPS)
# Set gateway auth token (from VPS openclaw.json)

# Pair the Mac as a node
openclaw node pair
# This generates a pairing code — approve it on the VPS side
```

### 3. SSH Tunnels

The Mac needs SSH tunnels to reach the VPS gateway and any web services.

**Essential tunnel (gateway):**
```bash
ssh -f -N -L 18789:127.0.0.1:18789 user@vps-ip
```

**Service tunnels (as needed):**
```bash
ssh -f -N -L 8787:localhost:8787 user@vps-ip   # web dashboard
ssh -f -N -L 8788:localhost:8788 user@vps-ip   # another service
ssh -f -N -L 8545:localhost:8545 user@vps-ip   # local blockchain node
```

### 4. TUI Connection

Create a shell alias that establishes the tunnel and launches the TUI:

```bash
# In ~/.zshrc or ~/.bashrc
alias agent='autossh -M 0 -f -N -L 18789:127.0.0.1:18789 user@vps-ip 2>/dev/null; openclaw tui --url ws://127.0.0.1:18789 --token <gateway-token>'
```

`autossh` keeps the tunnel alive. If the connection drops, it reconnects automatically.

**Install autossh:**
```bash
brew install autossh
```

## Remote Command Execution

### The Primitive

From the agent's perspective, running a command on the Mac looks like this:

```python
nodes(action="run", node="MacBook", command=["/full/path/to/binary", "arg1", "arg2"])
```

Returns:
```json
{
  "exitCode": 0,
  "stdout": "...",
  "stderr": "...",
  "success": true
}
```

### Rules

1. **Always use full binary paths.** `/usr/bin/osascript`, not `osascript`. The node daemon uses an allowlist — basename-only entries are rejected.

2. **No shell features by default.** Pipes, redirects, env vars, globs don't work in the command array. For those, wrap in osascript:
   ```
   ["/usr/bin/osascript", "-e", "do shell script \"ls -la /tmp | grep foo\""]
   ```

3. **Escape quotes carefully.** When using `do shell script`, inner quotes need `\\\"`:
   ```
   ["/usr/bin/osascript", "-e", "do shell script \"echo \\\"hello world\\\"\""]
   ```

### Common Binary Paths (macOS)

| Tool | Path | Purpose |
|------|------|---------|
| osascript | `/usr/bin/osascript` | AppleScript (the Swiss army knife) |
| open | `/usr/bin/open` | Open URLs, files, apps |
| screencapture | `/usr/sbin/screencapture` | Screenshots |
| base64 | `/usr/bin/base64` | Encode/decode for file transfer |
| cat | `/bin/cat` | Read files |
| afplay | `/usr/bin/afplay` | Play audio |
| scp | `/usr/bin/scp` | Secure copy files |
| pbcopy | `/usr/bin/pbcopy` | Write to clipboard |
| cliclick | `/opt/homebrew/bin/cliclick` | Mouse control (install via brew) |
| brew | `/opt/homebrew/bin/brew` | Package manager |
| tmux | `/opt/homebrew/bin/tmux` | Terminal multiplexer |

### The osascript Escape Hatch

When you need shell features, `osascript -e 'do shell script "..."'` is the universal workaround. It runs a full shell command and returns stdout:

```
["/usr/bin/osascript", "-e", "do shell script \"pip3 list | grep torch\""]
```

This is how you get pipes, environment variables, command chaining, etc.

## Allowlist / Permissions

The node daemon has an allowlist of approved binaries. New binaries must be approved before use.

### Approving new binaries

From the VPS (or via the agent):
```bash
openclaw approvals allowlist add --node MacBook '/full/path/to/binary'
```

### Self-approval

If the node is configured with `security: full`, the agent can approve its own commands. This is convenient but means the agent can run anything — use judgment about what to auto-approve.

### Practical tip

`/usr/bin/osascript` is the one binary you really need approved. With `do shell script`, it can run anything. The allowlist for individual binaries is defense-in-depth, not the primary control.

## Screenshots & GUI Automation

### Taking Screenshots

```
["/usr/sbin/screencapture", "-x", "-t", "jpg", "/tmp/screenshot.jpg"]
```
- `-x` = no shutter sound
- `-t jpg` = JPEG (much smaller than PNG)
- `-R x,y,w,h` = crop region

### Retrieving Screenshots

Screenshots are on the Mac filesystem. To get them to the VPS/agent:

```
["/usr/bin/base64", "-i", "/tmp/screenshot.jpg"]
```

Returns base64 in stdout → agent can decode and analyze with a vision model.

⚠️ **Retina displays**: Screenshots are 2x resolution. A 1710×1107 logical screen produces a 3420×2214 image. This matters for coordinate math.

### Coordinate Math (Retina)

When using a vision model to identify UI elements and then clicking them:

1. Image model receives a downscaled image (~1370×882 for a standard MacBook Air)
2. Model returns coordinates in that downscaled space
3. **Multiply by 1.25** to get logical screen coordinates for cliclick
4. `cliclick_x = model_x * 1.25`, `cliclick_y = model_y * 1.25`

This ratio depends on the exact downscaling. Calibrate by clicking a known element and adjusting.

### Mouse Control (cliclick)

Install: `brew install cliclick`

```bash
cliclick m:x,y      # move cursor
cliclick c:x,y      # click
cliclick dc:x,y     # double click
cliclick rc:x,y     # right click
cliclick dd:x,y     # mouse down (drag start)
cliclick du:x,y     # mouse up (drag end)
```

Multiple actions: `cliclick c:100,200 c:300,400`

### Keyboard Input

Activate target app first, then send keystrokes:
```applescript
tell application "Safari" to activate
tell application "System Events" to keystroke "hello"
tell application "System Events" to key code 36  -- Return
```

Special keys:
```
key code 36   # Return
key code 51   # Delete
key code 53   # Escape
key code 48   # Tab
```

Modifiers:
```
using command down
using {command down, shift down}
```

### Clipboard Paste (Preferred)

**Keystroke sending is unreliable** — the OpenClaw gateway can intercept/buffer keystrokes, and some apps don't accept programmatic keystrokes. Clipboard paste works more consistently:

```applescript
set the clipboard to "text to paste"
tell application "System Events" to keystroke "v" using command down
```

This is the recommended approach for filling web forms, text fields, and anywhere you need to input text reliably.

## File Transfer (VPS ↔ Mac)

### Mac → VPS (SCP from Mac)
```
["/usr/bin/scp", "-o", "StrictHostKeyChecking=no", "/local/file", "user@vps-ip:/remote/path"]
```

### VPS → Mac (SCP from Mac, pulling)
```
["/usr/bin/osascript", "-e", "do shell script \"scp -o StrictHostKeyChecking=no user@vps-ip:/remote/file /local/path\""]
```

### Small files via base64
For small files, base64 through stdout avoids SCP entirely:
```
# Read file on Mac → base64 → agent decodes on VPS
["/usr/bin/base64", "-i", "/path/to/file"]

# Write file: agent creates base64, Mac decodes
["/usr/bin/osascript", "-e", "do shell script \"echo 'base64data' | base64 -d > /tmp/output\""]
```

## Audio Playback (TTS Pipeline)

The TUI doesn't play audio. To get TTS output through the Mac speakers:

1. **Generate TTS on VPS** (Edge TTS or other provider)
2. **SCP the audio file to Mac:**
   ```
   ["/usr/bin/osascript", "-e", "do shell script \"scp user@vps-ip:/tmp/voice.mp3 /tmp/voice.mp3\""]
   ```
3. **Play on Mac:**
   ```
   ["/usr/bin/afplay", "/tmp/voice.mp3"]
   ```

`afplay` blocks until playback finishes. No timeout needed — it's interruptible.

## Persistent Services (Auto-Start)

### VPS: systemd + tmux

Services on the VPS run in tmux sessions, launched by a systemd service on boot.

**Service launcher script** (`tools/startup/vps-services.sh`):
```bash
#!/bin/bash
WORKSPACE="/home/user/.openclaw/workspace"

# Start each service in its own tmux session
if ! tmux has-session -t myservice 2>/dev/null; then
  tmux new-session -d -s myservice "cd $WORKSPACE/path && python3 server.py"
fi
```

**systemd unit** (`/etc/systemd/system/agent-services.service`):
```ini
[Unit]
Description=Agent VPS Services
After=network.target

[Service]
Type=oneshot
RemainAfterExit=yes
User=youruser
ExecStart=/path/to/vps-services.sh

[Install]
WantedBy=multi-user.target
```

Enable: `sudo systemctl enable agent-services`

**Key lesson**: tmux sessions die silently. Always `tmux ls` before assuming a service is running.

### Mac: LaunchAgent + SSH Tunnels

SSH tunnels need to auto-establish on Mac login and reconnect after sleep/network drops.

**Tunnel script** (`~/.openclaw/tunnels.sh`):
```bash
#!/bin/bash
VPS="user@vps-ip"

# Kill stale tunnels
pkill -f "ssh.*-L.*8787.*$VPS" 2>/dev/null

# Establish tunnels with keepalive
ssh -f -N -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
    -L 8787:localhost:8787 $VPS

ssh -f -N -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
    -L 18789:localhost:18789 $VPS

echo "$(date): Tunnels established"
```

**LaunchAgent** (`~/Library/LaunchAgents/ai.openclaw.tunnels.plist`):
```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>ai.openclaw.tunnels</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>/Users/you/.openclaw/tunnels.sh</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <dict>
        <key>NetworkState</key>
        <true/>
    </dict>
    <key>ThrottleInterval</key>
    <integer>30</integer>
    <key>StandardOutPath</key>
    <string>/tmp/tunnels.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/tunnels.log</string>
</dict>
</plist>
```

Load: `launchctl load ~/Library/LaunchAgents/ai.openclaw.tunnels.plist`

- **RunAtLoad**: starts on login
- **KeepAlive + NetworkState**: restarts when network comes back (after sleep/wifi drop)
- **ThrottleInterval**: don't retry faster than every 30s
- **ServerAliveInterval**: SSH keepalive pings every 30s, die after 3 missed

### Gotcha: Local servers block tunnels

If a Python HTTP server is already running on `localhost:8787` on the Mac, the SSH tunnel can't bind to that port. The tunnel fails silently and the browser serves stale cached data from the local server. Always kill local servers before establishing tunnels.

## Terminal Window Management

### Open a new Terminal window with a command
```applescript
tell application "Terminal" to do script "your command here"
```

### Target a specific window
```applescript
tell application "Terminal" to do script "command" in window id 12345
```

⚠️ **Never use `window 1`** — window ordering is unreliable with multiple windows. Always use `window id <id>`.

### List all Terminal windows
```applescript
tell application "Terminal" to get {id, name} of every window
```

### Persistent processes on Mac: use tmux

`nohup ... &` doesn't survive exec session exits. Use tmux:
```bash
/opt/homebrew/bin/tmux new-session -d -s mysession "python3 my_script.py"
```

Check: `/opt/homebrew/bin/tmux ls`
Read output: `/opt/homebrew/bin/tmux capture-pane -t mysession -p`

## Lessons Learned (The Hard Way)

### SSH Tunnels
- **Tunnels die silently on Mac sleep.** LaunchAgent with KeepAlive+NetworkState handles reconnection.
- **Local servers block tunnel ports.** A stale Python HTTP server on :8787 will intercept requests meant for the tunnel. Kill it first.
- **`autossh` > raw `ssh`** for the main gateway tunnel. It monitors and reconnects automatically.

### Command Execution
- **Always use full paths.** `/usr/bin/osascript`, not `osascript`. The allowlist matches exact paths.
- **osascript is the escape hatch.** Any shell command can run via `do shell script "..."`.
- **Clipboard paste > keystrokes.** The gateway can intercept/buffer keystrokes. Clipboard paste is more reliable for text input.
- **Activate the target app first.** Keystrokes go to the frontmost app. If you don't activate it first, you're typing into the wrong window.

### Screenshots & Coordinates
- **Retina = 2x pixels.** A logical 1710×1107 screen produces a 3420×2214 screenshot.
- **Vision model coordinates ≠ screen coordinates.** The model sees a downscaled image. Multiply by ~1.25 to get cliclick coordinates. Calibrate empirically.
- **Always look at your screenshots.** Don't assume the screenshot captured what you expect. Feed it to the vision model and verify.

### macOS Permissions
- **Mic access needs explicit Terminal grant.** The ambient capture script won't work until Terminal has mic permission in System Settings → Privacy.
- **Permission changes sometimes need a process restart.** Toggling a permission in System Settings may not take effect until the app restarts.
- **The gateway runs as its own process.** Permissions go to the node binary, not Terminal.

### General
- **tmux sessions die silently.** Always `tmux ls` before assuming a service is running.
- **`nohup ... &` doesn't survive exec session exits.** Use tmux for anything persistent.
- **Act → Verify → Report.** After doing anything on the Mac, take a screenshot or check output to verify it actually worked. Exit code 0 doesn't mean it worked — it means it didn't crash.
- **NEVER restart the gateway from the agent.** That's your own lifeline. If you kill it, you can't bring it back. Queue gateway restarts for the human to do manually.

## File Structure

```
On VPS:
  ~/.openclaw/
  ├── openclaw.json          # gateway config (token, ports, etc.)
  ├── workspace/
  │   ├── tools/startup/
  │   │   └── vps-services.sh  # tmux service launcher
  │   └── ...
  └── ...
  /etc/systemd/system/
  └── agent-services.service   # auto-start on boot

On Mac:
  ~/.openclaw/
  ├── openclaw.json          # node config (gateway URL, token)
  ├── tunnels.sh             # SSH tunnel script
  └── ...
  ~/Library/LaunchAgents/
  └── ai.openclaw.tunnels.plist  # auto-start tunnels on login
```

## Quick Reference

| Task | How |
|------|-----|
| Run shell command on Mac | `osascript -e 'do shell script "cmd"'` |
| Take screenshot | `screencapture -x -t jpg /tmp/shot.jpg` |
| Get screenshot to agent | `base64 -i /tmp/shot.jpg` → image model |
| Click at coordinates | `cliclick c:x,y` |
| Type text reliably | clipboard + Cmd+V |
| Play audio on Mac | SCP mp3 to Mac → `afplay /tmp/audio.mp3` |
| Transfer file VPS→Mac | `scp user@vps:/path /local/path` (from Mac) |
| Transfer file Mac→VPS | `scp /local/path user@vps:/path` (from Mac) |
| Persistent process on Mac | `tmux new-session -d -s name 'cmd'` |
| Check Mac tmux sessions | `tmux ls` |
| Read tmux output | `tmux capture-pane -t name -p` |

---

*Built on [OpenClaw](https://github.com/openclaw/openclaw). Lessons extracted from real deployment, February 2026.*
