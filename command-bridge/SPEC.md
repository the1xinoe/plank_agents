# Command Bridge Spec: 3D Agent Visualization

A real-time 3D visualization dashboard for monitoring AI agent status, system health, and knowledge graph state. Single-file Python server (~2450 lines), no build step, Three.js + D3.js via CDN.

## What It Looks Like

A Neon Genesis Evangelion / Tron-inspired command bridge:
- Dark void with neon grid floor extending to infinity
- Multi-level platform with operator consoles and railings
- Elevated commander station (back, raised) with Clod's orange blob
- Side console for Magi's purple blob
- Central pit (26×22 units) with 9 desks in a 3×3 grid for eva workers
- 5 holographic data screens in a semicircle arc (R=30)
- Janny's green blob in the back-right corner, patrols when active

## Architecture

### Single Server (`server.py`)

One Python file serves everything: HTML/JS/CSS (inline), REST API, and SSE stream.

```
server.py (port 8787)
├── GET /           → Full HTML page (Three.js + D3.js, two tabs)
├── GET /stats      → Unified endpoint: system stats + agents + thinking + eva + comms
├── GET /data       → Knowledge graph nodes/edges (SQLite)
├── GET /agents     → Agent roster + status
├── GET /history    → Session JSONL activity logs per agent
├── GET /logs       → Cron job logs
├── POST /comms     → Fire a visual beam between agents
├── POST /agent-state → Pushed by agent-watcher daemon (thinking/compacting)
├── POST /eva-state → Pushed by eva tracker (deployment status)
└── GET /stream     → SSE for graph updates (node/edge changes)
```

### Supporting Daemons

**agent-watcher.py** (systemd: `agent-watcher.service`)
- Monitors session JSONL file mtime every 1 second
- Finds the most recently modified session file per agent (not just main)
- Pushes thinking/compacting state to `/agent-state`
- Detects compaction by checking for "summary" type entries in recent JSONL lines
- States: `idle`, `thinking` (file written in last 5s), `compacting` (summary entries detected)

### Client Polling

Single unified poll loop — one `fetch('/stats')` every 3 seconds handles everything:
- Dashboard screen content (system stats, memory, nodes, projects, comms)
- Agent blob status (thinking/idle/compacting)
- Eva deployment visualization
- Comms beam events

Agent data is cached server-side for 10s (subprocess calls to `systemctl` and `openclaw sessions list` are expensive).

Server uses `ThreadingMixIn` so POST endpoints don't block on slow GET requests.

## Tab 1: Knowledge Graph (D3.js)

Force-directed graph visualization of the knowledge graph.

- Nodes colored by entity type (person=blue, agent=orange, project=green, etc.)
- Edges show relationship labels on hover
- Search/filter box, entity type filter buttons
- Click node → detail panel with attributes and connections
- SSE live updates when graph changes (extraction runs)

## Tab 2: Agent Bridge (Three.js)

### Platform Geometry

```
Platform: 44×40 units, split into 4 pieces around the central pit
  Back:  44×12  at z=-14
  Front: 44×6   at z=17
  Left:  9×22   at x=-17.5
  Right: 9×22   at x=17.5

Pit: 26×22 units, center z=3, depth 3.5 units below platform
  Floor at y=-2.9
  Walls on all 4 sides
  Stairs on left and right sides (5 steps each)
  Railings on front and sides

Mid-level platforms:
  Left wing:  10×20 at (x=-22, y=1.8)
  Right wing: 10×20 at (x=22, y=1.8)
  Back connecting: 54×8 at (y=1.8, z=-20)

Commander area: raised platform (8×4) at y=3.8, z=-12.8
  Chair mesh (seat + back)
  Side consoles (left and right)
```

### Agent Blobs

Three persistent agent blobs with distinct behaviors:

**Clod** 🪨 (orange, `0xf97316`)
- Position: commander chair (0, 7.2, -12.8)
- Sphere radius 0.5 + glow sphere 0.9
- Gentle bob animation (speed 1.2, amplitude 0.15)
- Thinking: faster pulse (3.0), brighter glow, amber shift (`0xfbbf24`)
- Compacting: fastest pulse (4.0), red shift (`0xef4444`)
- Labels: "CLOD" + "COMMANDER"

**Magi** 🔮 (purple, `0x8b5cf6`)
- Position: left side console (-3.75, 7.0, -12.5)
- Same sphere/glow setup
- Offset phase in animations (+1.5)
- Thinking: light purple shift (`0xc084fc`)
- Compacting: red shift
- Labels: "MAGI" + "2ND COMMAND"

**Janny** 🌿 (green, `0x22c55e`)
- Home position: back-right corner (23, 3.8, -22)
- When active (cron running): leaves home and patrols a 23-waypoint circuit
- Patrol route: perimeter clockwise → dip into pit → float up past screens → pass commander → return home
- Speed: 0.8 (zippy), arc height: 1.2 (bouncy)
- Green trail effect while moving
- Active detection: server checks cron `lastRunAtMs` within 60s window; client animates for minimum 30s
- Labels: "JANNY" + "MAINTENANCE"

### Agent HUD Overlays

HTML overlays projected to screen space above each blob via `camera.project()`:

- **Idle Clod**: shows uptime since gateway start
- **Idle Magi**: shows "STANDBY"
- **Thinking**: amber/purple "THINKING" with live timer (updates every frame)
- **Compacting**: red "COMPACTING" with timer

### Holographic Screens

5 data screens in a semicircle arc (radius 30, center z=24):
- Angles: 0°, ±38°, ±72°
- Size: 16×8 plane geometry per screen
- Content: Canvas2D textures (1024×512 resolution)
- Refresh: every 3s from `/stats` data

Screens (left to right):
1. **Comms & Sessions** — active sessions, last activity
2. **Connected Nodes** — Mac node status, capabilities
3. **System Status** (center) — CPU, memory, disk, uptime, gateway version
4. **Project Activity** — git branch, recent commits, dirty state
5. **Memory System** — graph stats, QMD status, cache hits

Click any screen → full-viewport overlay (85% size, ESC to close, auto-refreshes).

### Comms Beams

Visual particle effect when agents message each other.

- POST to `/comms` with `{from, to, msg}` → event stored for 30s
- Client polls via `/stats` every 3s, deduplicates by event ID
- Beam: line + traveling sphere + glow sphere
- Particle follows ease-in-out curve with sine arc (2 units height)
- Particle pulses (scale oscillation), line opacity pulses
- After arrival (1.5s), fades out over 0.8s
- Colors match sender: orange (Clod), purple (Magi), green (Janny), blue (eva)

Helper: `comms/beam.py <from> <to> [msg]`

### Eva Worker Blobs

When an eva deployment is active, worker blobs appear at the 9 pit desks.

- Up to 100 evas distributed round-robin across 9 desks (11-12 per desk)
- Blob size scales with density: 0.3 radius (≤3), 0.22 (≤6), 0.16 (>6)
- Arrangement: circle pattern around desk center, layers for 8+ (0.8 unit vertical spacing)
- Each blob has a faint connection line to the orchestrator (Clod or Magi)
- Status colors: blue (running `0x3b82f6`), green (completed `0x22c55e`), red (failed `0xef4444`), yellow (timeout `0xeab308`)
- Running blobs: gentle bob + scale pulse, animated line opacity
- Completed blobs: static position, brighter glow
- Completion triggers a beam from worker to orchestrator

### Detail Panel

Click any agent blob → side panel with:
- Agent name, status, model
- Activity log (user prompts only, color-coded by source)
- Fetched from `/history?agent=<id>&limit=80`

### Camera

- Perspective camera, FOV 60
- Start position: (0, 25, 40) looking at (0, 2, -5)
- OrbitControls with damping (factor 0.08)
- Min distance 5, max distance 120

### Lighting

- Ambient light: `0x334455` intensity 0.4
- Directional: warm `0xffccaa` from (20, 40, 30), intensity 0.6, casts shadows
- Point lights: orange at commander, purple at Magi's position

### Color Palette

```javascript
const C = {
  bg: 0x0a0a12,       // dark void
  grid: 0x1a3a5a,     // floor grid
  platLight: 0x1a1a2e, // main platform
  platMid: 0x12122a,   // mid-level
  floorDark: 0x0e0e1a, // pit floor
  console: 0x222244,   // console bodies
  screen: 0x0044aa,    // console screens
  orange: 0xf97316,    // accent/Clod
  rail: 0x444466,      // railings
  chair: 0x333355,     // commander chair
};
```

## Systemd Services

### graph-viz.service
```ini
[Unit]
Description=Knowledge Graph + Command Bridge Visualization
After=network.target

[Service]
Type=simple
User=clod
WorkingDirectory=/home/clod/.openclaw/workspace/tools/knowledge-graph
ExecStart=/usr/bin/python3 server.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

### agent-watcher.service
```ini
[Unit]
Description=Agent State Watcher
After=graph-viz.service
Wants=graph-viz.service

[Service]
Type=simple
User=clod
WorkingDirectory=/home/clod/.openclaw/workspace/tools/knowledge-graph
ExecStart=/usr/bin/python3 agent-watcher.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

## Access

- Server binds to `127.0.0.1:8787` (loopback only)
- Mac accesses via SSH tunnel (`-L 8787:127.0.0.1:8787`)
- No authentication (relies on SSH tunnel for access control)

## Lessons Learned

1. **`clock.getElapsedTime()` resets `getDelta()`** — Three.js Clock internally calls getDelta when you call getElapsedTime, so a subsequent getDelta returns ~0. Always call `getDelta()` first, then use `clock.elapsedTime`.

2. **Single poll loop > multiple endpoints** — Started with 4 separate polls (agents/10s, stats/15s, eva/2s, comms/2s). Consolidated to one `/stats` every 3s. 75% fewer requests, simpler code.

3. **Cache subprocess calls** — `get_agent_data()` calls `systemctl` and `openclaw sessions list`. Without caching, every 3s poll spawned subprocesses. 10s cache eliminated the overhead.

4. **ThreadingMixIn is essential** — Python's HTTPServer is single-threaded. POST endpoints (from watcher/tracker) blocked on slow GET requests until we added ThreadingMixIn.

5. **Canvas2D for screen content** — HTML on 3D planes doesn't work in Three.js. Use Canvas2D to draw text/charts, then apply as texture. 1024×512 gives good resolution on 16×8 planes.

6. **16×8 screens, not 24×12** — Larger screens intersect in any reasonable semicircle radius. 16×8 fits cleanly at R=30 with 5 screens.

7. **Agent detection windows** — Janny's cron runs finish in <10s, faster than any reasonable poll interval. Use a 60s server-side window so the client has multiple chances to catch the "active" state. Client animates for minimum 30s regardless.

8. **Blob click targets need `userData.agentId`** — Push each blob mesh to a `clickableObjects` array and set `userData.agentId`. Raycaster checks this array on click.

## File Manifest

```
command-bridge/
├── SPEC.md              (this file)
└── src/
    ├── server.py        (2449 lines — full viz server)
    └── agent-watcher.py (116 lines — thinking/compacting detection daemon)
```
