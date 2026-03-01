# Command Bridge Spec: 3D Agent Visualization

A real-time 3D visualization dashboard for monitoring AI agent status, system health, and knowledge graph state. Single-file Python server, no build step, Three.js + D3.js via CDN.

## What It Looks Like

A Neon Genesis Evangelion / Tron-inspired command bridge:
- Dark void with neon grid floor
- Multi-level platform with operator consoles and railings
- Elevated commander station (back, raised)
- Sunken operator pit (center, 6 consoles)
- Mid-level wings and back platform with more consoles
- Semicircle of holographic floating data screens
- Colored blobs representing each agent, with real-time state

## Architecture

```
┌─────────────────────────────────────────┐
│   server.py (port 8787, systemd)        │
│                                         │
│   Endpoints:                            │
│   GET /        → Full HTML (embedded)   │
│   GET /data    → Knowledge graph JSON   │
│   GET /agents  → Agent status JSON      │
│   GET /stats   → System stats JSON      │
│   GET /history → Session message history│
│   GET /logs    → Cron run history       │
│   GET /stream  → SSE for graph updates  │
│                                         │
│   Data sources:                         │
│   - SQLite knowledge graph              │
│   - openclaw cron list --json           │
│   - openclaw sessions list --json       │
│   - /proc (CPU, memory, disk)           │
│   - Session JSONL files                 │
│   - Git log                             │
└─────────────────────────────────────────┘
         │
         │ SSH tunnel (port 8787)
         ▼
    Mac browser (localhost:8787)
```

## Two Tabs

### Tab 1: Knowledge Graph
- D3.js force-directed graph
- Nodes colored by entity type (22 type colors)
- Edge labels showing relationships
- Type filter toggles
- Search with neighbor expansion
- Click-to-detail side panel (entity info + edges)
- SSE live updates when DB changes

### Tab 2: Agent Bridge (Three.js 3D)
- Cel-shaded toon materials with OutlineEffect
- OrbitControls with auto-rotate
- Fog for depth

#### 3D Elements
- **Grid floor**: 300-unit GridHelper, low opacity
- **Main platform**: Split into 4 pieces (hole for pit)
- **Operator pit**: Sunken center, 3.5 units deep, 6 consoles, stairs, railings
- **Mid-level wings**: Left/right elevated platforms with inward-facing consoles
- **Back platform**: Connects wings, 4 consoles
- **Commander station**: Multi-tier elevated platform with wide desk, dual monitors, executive chair, side consoles
- **Agent alcove**: Cozy room for maintenance agent (bookshelf, plant, stool, laptop)

#### Agent Blobs
Each agent is a colored sphere with a glow halo:

| Agent | Color | Position | Behavior |
|-------|-------|----------|----------|
| Clod | Orange (#f97316) | Above commander chair | Gentle bob, faster pulse when thinking |
| Magi | Purple (#8b5cf6) | Commander side console | Gentle bob (offset phase), pulse when thinking |
| Janny | Green (#22c55e) | Back corner alcove | Idle: sits in corner. Active: zips between waypoints with trail |

#### Thinking Detection
- Server checks session JSONL file modification time
- If modified within last 8 seconds → agent is "thinking"
- HUD shows "THINKING" + elapsed timer
- Blob pulses faster, color shifts warmer/brighter
- Returns to normal on idle

#### Janny Animation
When Janny's cron job fires:
1. Blob leaves corner, flies to first waypoint
2. Visits consoles, screens, commander station (10 waypoints)
3. Smooth ease-in-out interpolation with arc trajectory
4. Green trail of 8 fading particles follows
5. After job ends (+ 30s minimum animation), flies home
6. Trail disappears

Waypoints:
```javascript
[pit center, pit console L, pit console R, left wing,
 right wing, back row, main screen, left screen,
 right screen, commander]
```

#### Holographic Screens (Semicircle of 5)
All same size (16×8 plane, 1024×512 canvas), arranged on arc R=30:

| Screen | Angle | Content |
|--------|-------|---------|
| Center | 0° | System Status: CPU, mem, disk, uptime, nodes, agents |
| Inner Left | -38° | Memory System: graph stats, QMD config, maintenance pipeline |
| Inner Right | +38° | Connected Nodes: platform, capabilities, online status |
| Outer Left | -72° | Project Activity: git branch, recent commits, active projects |
| Outer Right | +72° | Comms & Sessions: channels, session count, email, auth |

Click any screen → full-size overlay (85% viewport, dark backdrop blur, ESC to close).

All screens auto-refresh every 15 seconds.

#### Detail Panel
Click any agent blob → slide-in panel showing:
- Agent info (status, model, schedule, next run, last run, tasks)
- Activity log: recent prompts sent to that agent (user messages only, per-agent filtered)
- Download button for full history

#### HUD Overlays
Projected 2D labels above each blob (follows 3D position):
- Idle: "UPTIME 2h 30m" (Clod), "STANDBY" (Magi), "NEXT 45m" (Janny)
- Active: "THINKING 3s" with live timer
- Janny HUD follows blob as it zips around

## Tech Stack
- **Three.js 0.170.0** via ES module importmap (CDN)
- **MeshToonMaterial** with 4-step gradient map for cel shading
- **OutlineEffect** for anime-style outlines
- **OrbitControls** with damping + auto-rotate
- **D3.js v7** for knowledge graph
- **Canvas2D textures** for dashboard screens (no HTML-in-3D)
- **SSE** for live knowledge graph updates

## Server Setup

```bash
# Install as systemd service
sudo tee /etc/systemd/system/graph-viz.service << EOF
[Unit]
Description=Command Bridge Visualization
After=network.target

[Service]
ExecStart=/usr/bin/python3 /path/to/server.py
User=clod
Restart=always

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl enable --now graph-viz.service
```

Mac access via SSH tunnel + alias:
```bash
# In tunnel config: forward port 8787
# Alias: alias graph="open http://localhost:8787"
```

## Adding New Agents to the Bridge

1. Add blob mesh + glow in `buildBridge()`
2. Set `userData.agentId` and push to `clickableObjects`
3. Add world position to `agentWorldPos` for HUD projection
4. Add animation in `animate()` loop
5. Add status label via `createLabel()`
6. Update `/agents` endpoint data source
7. Add HUD update logic in `updateHudOverlays()`

## Lessons Learned

1. **Single-file server**: No build step, no npm, no webpack. Python stdlib HTTP + inline HTML/JS. Deploy = copy one file.
2. **Platform with pit**: Can't just place a box with a hole — need to split the platform into 4 pieces around the pit opening.
3. **Screen spacing**: 24-unit screens on a tight arc overlap. Either use smaller screens (16×8) or huge radius. Check chord distance between adjacent screen centers > screen width.
4. **Thinking detection via mtime**: No gateway API for "is agent running." Session JSONL mtime within 8s is a reliable proxy.
5. **Cron animations need minimum duration**: Cron jobs can finish in <10s, faster than the poll interval (10s). Keep animation active for 30s minimum, and mark agent as "active" for 60s server-side.
6. **Canvas2D for screen content**: HTML-in-3D is painful. Canvas2D textures rendered server-side data are simple and performant.
