#!/usr/bin/env python3
"""Knowledge graph + agent bridge visualization server.

Single file, no dependencies beyond stdlib. Two tabs:
  - Knowledge Graph: D3 force-directed graph with SSE live updates
  - Agent Bridge: Three.js NGE/Tron command bridge showing agent status

Usage: python3 server.py [--port 8787]
"""

import http.server
import json
import os
import sqlite3
import subprocess
import sys
import time

DIR = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(DIR, "memory-graph.db")
PORT = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8787

# ── Data ──────────────────────────────────────────────────────────────────────

def get_graph_data():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    nodes = [{"id": r["id"], "name": r["name"], "type": r["type"],
              "summary": r["summary"], "mentions": r["mention_count"]}
             for r in conn.execute("SELECT id, name, type, summary, mention_count FROM nodes")]
    id_to_name = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM nodes")}
    edges = [{"source": id_to_name.get(r["source_id"], "?"), "relation": r["relation"],
              "target": id_to_name.get(r["target_id"], "?"), "context": r["context"],
              "weight": r["weight"], "valid": bool(r["valid"])}
             for r in conn.execute("SELECT source_id, target_id, relation, context, weight, valid FROM edges")]
    conn.close()
    return {"nodes": nodes, "edges": edges}


_agent_data_cache = {"data": None, "ts": 0}

def get_agent_data():
    # Cache for 10s — this function calls subprocesses
    now = time.time()
    if _agent_data_cache["data"] and (now - _agent_data_cache["ts"]) < 10:
        return _agent_data_cache["data"]
    result = _get_agent_data_uncached()
    _agent_data_cache["data"] = result
    _agent_data_cache["ts"] = now
    return result

def _get_agent_data_uncached():
    # Get gateway uptime for Clod
    gateway_start = None
    try:
        r = subprocess.run(["systemctl", "show", "openclaw.service", "--property=ActiveEnterTimestampMonotonic"],
                           capture_output=True, text=True, timeout=3)
        # Get wall-clock start instead
        r2 = subprocess.run(["systemctl", "show", "openclaw.service", "--property=ActiveEnterTimestamp"],
                            capture_output=True, text=True, timeout=3)
        if r2.returncode == 0:
            ts_str = r2.stdout.strip().split("=", 1)[1].strip()
            if ts_str:
                from datetime import datetime
                try:
                    dt = datetime.strptime(ts_str, "%a %Y-%m-%d %H:%M:%S %Z")
                    gateway_start = int(dt.timestamp() * 1000)
                except Exception:
                    pass
    except Exception:
        pass

    # Check for active magi sessions
    magi_active = False
    magi_start = None
    try:
        result = subprocess.run(["openclaw", "sessions", "list", "--json"],
                                capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            parsed = json.loads(result.stdout)
            sessions = parsed if isinstance(parsed, list) else parsed.get("sessions", [])
            for s in sessions:
                if s.get("agentId") == "magi" and s.get("active"):
                    magi_active = True
                    magi_start = s.get("startedAtMs")
                    break
    except Exception:
        pass

    agents = [
        {"id": "clod", "name": "Clod", "role": "Commander",
         "desc": "Main agent — always active, handles all direct interaction",
         "status": "active", "position": "command", "color": "#f97316",
         "model": "claude-opus-4-6", "schedule": "always-on",
         "tasks": ["Direct conversation with J", "Knowledge graph queries",
                   "Error recovery loop", "Pre-compaction memory flush"],
         "cronId": None,
         "startedAt": gateway_start},
        {"id": "magi", "name": "Magi", "role": "2nd Command — Programmer",
         "desc": "Trusted programmer agent — code, builds, tests, ships",
         "status": "active" if magi_active else "standby",
         "position": "command-side", "color": "#8b5cf6",
         "model": "claude-sonnet-4-6", "schedule": "on-demand",
         "tasks": ["Code implementation", "Bug fixes", "Testing", "Code review"],
         "cronId": None,
         "startedAt": magi_start},
    ]
    # Parse cron list for Janny status
    try:
        result = subprocess.run(["openclaw", "cron", "list", "--json"],
                                capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            parsed = json.loads(result.stdout)
            crons = parsed.get("jobs", parsed) if isinstance(parsed, dict) else parsed
            for job in crons:
                name = job.get("name", "")
                if "janny" in name.lower():
                    state = job.get("state", {})
                    is_running = state.get("status") == "running"
                    # Also consider active if last run was very recent (within 60s)
                    last_run_ms = state.get("lastRunAtMs", 0)
                    recently_ran = (time.time() * 1000 - last_run_ms) < 60000 if last_run_ms else False
                    status = "active" if (is_running or recently_ran) else "idle"
                    is_daily = "daily" in name
                    run_start = state.get("lastRunAtMs") if status == "active" else None
                    agents.append({
                        "id": f"janny-{job['id'][:8]}",
                        "cronId": job["id"],
                        "name": "Janny",
                        "role": "Memory Maintenance" + (" — Daily" if is_daily else " — Hourly"),
                        "desc": ("Full consolidation: extract, cleanup, prune stale nodes, "
                                 "consolidate daily notes into MEMORY.md, export, git push"
                                 if is_daily else
                                 "Extract changed memory files into knowledge graph, "
                                 "export JSON, git push"),
                        "status": status, "position": "side-room",
                        "color": "#22c55e",
                        "model": job.get("payload", {}).get("model", "claude-sonnet-4-6"),
                        "schedule": job.get("schedule", {}).get("expr", "?"),
                        "scheduleName": name,
                        "nextRun": state.get("nextRunAtMs"),
                        "lastRun": state.get("lastRunAtMs"),
                        "lastDuration": state.get("lastDurationMs"),
                        "lastStatus": state.get("lastStatus"),
                        "consecutiveErrors": state.get("consecutiveErrors", 0),
                        "runStartMs": run_start,
                        "tasks": (["Extract memory files", "Cleanup & dedup", "Prune stale nodes",
                                   "Consolidate → MEMORY.md", "Export & git push"]
                                  if is_daily else
                                  ["Extract changed files", "Export JSON", "Git push"]),
                    })
    except Exception:
        agents.append({"id": "janny", "name": "Janny", "role": "Memory Maintenance",
                        "desc": "Hourly extraction + daily consolidation",
                        "status": "idle", "position": "side-room", "color": "#22c55e",
                        "cronId": None, "tasks": []})
    return {"agents": agents}


def get_agent_logs(job_id=None, limit=10):
    """Fetch cron run history for all or specific jobs."""
    logs = []
    try:
        # Get all janny job IDs if none specified
        job_ids = []
        if job_id:
            job_ids = [job_id]
        else:
            result = subprocess.run(["openclaw", "cron", "list", "--json"],
                                    capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                parsed = json.loads(result.stdout)
                crons = parsed.get("jobs", parsed) if isinstance(parsed, dict) else parsed
                job_ids = [j["id"] for j in crons if "janny" in j.get("name", "").lower()]

        for jid in job_ids:
            result = subprocess.run(["openclaw", "cron", "runs", "--id", jid,
                                     "--limit", str(limit)],
                                    capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                parsed = json.loads(result.stdout)
                entries = parsed.get("entries", [])
                for e in entries:
                    logs.append({
                        "jobId": e.get("jobId", jid)[:8],
                        "action": e.get("action", "?"),
                        "status": e.get("status", "?"),
                        "summary": e.get("summary", ""),
                        "ts": e.get("ts", 0),
                        "duration": e.get("durationMs", 0),
                        "tokens": e.get("usage", {}).get("total_tokens", 0),
                        "model": e.get("model", ""),
                    })
    except Exception:
        pass
    logs.sort(key=lambda x: x["ts"], reverse=True)
    return {"logs": logs[:limit]}


def get_system_stats():
    """Gather live system stats for the dashboard displays."""
    stats = {}
    try:
        # CPU / uptime
        with open("/proc/loadavg") as f:
            parts = f.read().split()
            stats["load"] = [float(parts[0]), float(parts[1]), float(parts[2])]
        with open("/proc/uptime") as f:
            stats["uptimeSec"] = int(float(f.read().split()[0]))
        # Memory
        with open("/proc/meminfo") as f:
            mi = {}
            for line in f:
                k, v = line.split(":")
                mi[k.strip()] = int(v.strip().split()[0])
            stats["memTotalMB"] = mi.get("MemTotal", 0) // 1024
            stats["memUsedMB"] = (mi.get("MemTotal", 0) - mi.get("MemAvailable", 0)) // 1024
            stats["memPct"] = round(stats["memUsedMB"] / max(stats["memTotalMB"], 1) * 100)
        # Disk
        import shutil
        du = shutil.disk_usage("/")
        stats["diskTotalGB"] = round(du.total / 1e9)
        stats["diskUsedGB"] = round(du.used / 1e9)
        stats["diskPct"] = round(du.used / du.total * 100)
    except Exception:
        pass
    # Nodes — read from cached file (updated by main agent)
    nodes_file = os.path.join(DIR, "nodes-cache.json")
    try:
        if os.path.exists(nodes_file) and time.time() - os.path.getmtime(nodes_file) < 300:
            with open(nodes_file) as f:
                stats["nodes"] = json.load(f)
        else:
            stats["nodes"] = []
    except Exception:
        stats["nodes"] = []
    # Graph stats
    try:
        conn = sqlite3.connect(DB)
        stats["graphNodes"] = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        stats["graphEdges"] = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
        stats["graphEpisodes"] = conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
        conn.close()
    except Exception:
        pass
    # Gateway uptime
    try:
        r = subprocess.run(["systemctl", "show", "openclaw.service",
                            "--property=ActiveEnterTimestamp"],
                           capture_output=True, text=True, timeout=3)
        if r.returncode == 0:
            ts = r.stdout.strip().split("=", 1)[1].strip()
            if ts:
                stats["gatewayStart"] = ts
    except Exception:
        pass
    # Git stats
    try:
        ws = os.path.expanduser("~/.openclaw/workspace")
        r = subprocess.run(["git", "log", "--oneline", "-5", "--format=%h|%ar|%s"],
                           capture_output=True, text=True, timeout=5, cwd=ws)
        if r.returncode == 0:
            stats["gitLog"] = [dict(zip(["hash","ago","msg"], l.split("|",2)))
                               for l in r.stdout.strip().split("\n") if l]
        r2 = subprocess.run(["git", "branch", "--show-current"],
                            capture_output=True, text=True, timeout=3, cwd=ws)
        stats["gitBranch"] = r2.stdout.strip() if r2.returncode == 0 else "?"
        r3 = subprocess.run(["git", "status", "--porcelain"],
                            capture_output=True, text=True, timeout=3, cwd=ws)
        stats["gitDirty"] = len([l for l in r3.stdout.strip().split("\n") if l]) if r3.returncode == 0 else 0
    except Exception:
        pass
    # Session info
    try:
        r = subprocess.run(["openclaw", "sessions", "list", "--json"],
                           capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            parsed = json.loads(r.stdout)
            sessions = parsed if isinstance(parsed, list) else parsed.get("sessions", [])
            stats["activeSessions"] = len([s for s in sessions if s.get("active")])
            stats["totalSessions"] = len(sessions)
    except Exception:
        pass
    # Agent thinking state (check if session files are being actively written)
    agents_dir = os.path.expanduser("~/.openclaw/agents")
    thinking = {}
    # Use watcher daemon state (pushed via /agent-state) as primary source
    watcher_states = get_agent_states()
    for aid in ["main", "magi"]:
        ws = watcher_states.get(aid, {})
        if ws.get("state") in ("thinking", "compacting"):
            thinking[aid] = {
                "active": True,
                "state": ws["state"],  # "thinking" or "compacting"
                "sinceMs": ws.get("sinceMs", int(time.time() * 1000)),
            }
        else:
            # Fallback: check JSONL mtime (in case watcher isn't running)
            sessions_file = os.path.join(agents_dir, aid, "sessions", "sessions.json")
            try:
                with open(sessions_file) as f:
                    sdata = json.load(f)
                if isinstance(sdata, dict) and "sessions" not in sdata:
                    sess_list = [(k, v) for k, v in sdata.items()
                                 if isinstance(v, dict) and "sessionId" in v]
                    sess_list.sort(key=lambda x: x[1].get("updatedAt", 0), reverse=True)
                else:
                    sess_list = []
                if sess_list:
                    _, sess = sess_list[0]
                    sid = sess.get("sessionId", "")
                    jsonl = os.path.join(agents_dir, aid, "sessions", sid + ".jsonl")
                    if os.path.exists(jsonl):
                        mtime = os.path.getmtime(jsonl)
                        age_s = time.time() - mtime
                        if age_s < 5:
                            thinking[aid] = {
                                "active": True,
                                "state": "thinking",
                                "sinceMs": int(mtime * 1000),
                            }
            except Exception:
                pass
    stats["thinking"] = thinking
    stats["eva"] = get_eva_state()
    stats["comms"] = get_comms_events()
    stats["agents"] = get_agent_data().get("agents", [])
    stats["ts"] = int(time.time() * 1000)
    return stats


def get_session_history(agent_id=None, limit=30):
    """Read recent prompt/response pairs from session JSONL files."""
    entries = []
    agents_dir = os.path.expanduser("~/.openclaw/agents")
    agent_ids = [agent_id] if agent_id else []
    if not agent_ids:
        try:
            agent_ids = [d for d in os.listdir(agents_dir)
                         if os.path.isdir(os.path.join(agents_dir, d))]
        except Exception:
            return {"history": []}

    for aid in agent_ids:
        sessions_dir = os.path.join(agents_dir, aid, "sessions")
        sessions_file = os.path.join(sessions_dir, "sessions.json")
        if not os.path.exists(sessions_file):
            continue
        try:
            with open(sessions_file) as f:
                sdata = json.load(f)
            # sessions.json can be a dict keyed by session key or a list
            if isinstance(sdata, dict) and "sessions" not in sdata:
                session_list = [{"key": k, **v} for k, v in sdata.items()
                                if isinstance(v, dict) and "sessionId" in v]
            elif isinstance(sdata, dict):
                session_list = sdata.get("sessions", [])
            else:
                session_list = sdata
            session_list.sort(key=lambda s: s.get("updatedAt", 0), reverse=True)
            for sess in session_list[:5]:  # check top 5 most recent sessions
                sid = sess.get("sessionId", "")
                jsonl = os.path.join(sessions_dir, sid + ".jsonl")
                if not os.path.exists(jsonl):
                    continue
                # Read last N lines efficiently
                lines = []
                try:
                    with open(jsonl, "rb") as f:
                        f.seek(0, 2)
                        fsize = f.tell()
                        chunk = min(fsize, 100000)  # last 100KB
                        f.seek(max(0, fsize - chunk))
                        raw = f.read().decode("utf-8", errors="replace")
                        lines = raw.strip().split("\n")
                except Exception:
                    continue
                # Parse into prompt/response pairs
                for line in lines:
                    if not line.strip():
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if d.get("type") != "message":
                        continue
                    msg = d.get("message", {})
                    role = msg.get("role", "")
                    if role not in ("user", "assistant"):
                        continue
                    content = msg.get("content", "")
                    if isinstance(content, list):
                        content = " ".join(
                            c.get("text", "") for c in content
                            if isinstance(c, dict) and c.get("type") == "text"
                        )
                    content = content.strip()
                    if not content or content in ("NO_REPLY", "HEARTBEAT_OK"):
                        continue
                    # Skip system/internal prefixes
                    if content.startswith("[System Message]"):
                        continue
                    ts_str = d.get("timestamp", "")
                    try:
                        from datetime import datetime
                        ts_ms = int(datetime.fromisoformat(
                            ts_str.replace("Z", "+00:00")).timestamp() * 1000)
                    except Exception:
                        ts_ms = 0
                    entries.append({
                        "agent": aid,
                        "session": sess.get("key", sid),
                        "role": role,
                        "content": content[:300],
                        "ts": ts_ms,
                        "time": ts_str,
                    })
        except Exception:
            continue

    entries.sort(key=lambda x: x["ts"], reverse=True)
    return {"history": entries[:limit]}


# ── Comms tracking (for visual beams between agents) ──
_comms_events = []  # [{from, to, ts, msg}, ...]

# ── Agent state (pushed by watcher daemon) ──
_agent_states = {}  # {agentId: {state: "thinking"|"compacting"|"idle", sinceMs: int}}

# ── Swarm state (pushed by tracker) ──
_eva_state = {"deployments": []}

def set_eva_state(data):
    _eva_state.update(data)

def get_eva_state():
    return dict(_eva_state)


def set_agent_states(states):
    _agent_states.update(states)

def get_agent_states():
    return dict(_agent_states)


def post_comms_event(from_agent, to_agent, msg=""):
    _comms_events.append({
        "from": from_agent,
        "to": to_agent,
        "ts": int(time.time() * 1000),
        "msg": msg[:100],
    })
    # Keep only last 30s of events
    cutoff = time.time() * 1000 - 30000
    _comms_events[:] = [e for e in _comms_events if e["ts"] > cutoff]

def get_comms_events():
    cutoff = time.time() * 1000 - 30000
    return [e for e in _comms_events if e["ts"] > cutoff]


def db_mtime():
    try:
        return os.path.getmtime(DB)
    except OSError:
        return 0

# ── HTML ──────────────────────────────────────────────────────────────────────

SHELL_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Clod — Command Bridge</title>
<style>
* { margin:0; padding:0; box-sizing:border-box; }
body { background:#07070d; color:#e0e0e0; font-family:'Inter',-apple-system,system-ui,sans-serif; overflow:hidden; }
#tabs {
  position:fixed; top:0; left:0; right:0; z-index:100;
  background:rgba(7,7,13,0.95); backdrop-filter:blur(12px);
  display:flex; align-items:center; gap:0;
  border-bottom:1px solid rgba(255,255,255,0.06);
}
.tab {
  padding:12px 24px; cursor:pointer; font-size:13px; font-weight:500;
  color:#666; border-bottom:2px solid transparent; transition:all 0.2s;
  user-select:none;
}
.tab:hover { color:#aaa; }
.tab.active { color:#fff; border-bottom-color:#f97316; }
.tab-content { display:none; position:fixed; top:42px; left:0; right:0; bottom:0; }
.tab-content.active { display:block; }
#status-dot { width:8px; height:8px; border-radius:50%; margin-left:auto; margin-right:16px; }
#status-dot.live { background:#22c55e; box-shadow:0 0 8px #22c55e; }
#status-dot.off { background:#ef4444; }
</style>
</head><body>
<div id="tabs">
  <div class="tab active" onclick="switchTab('graph')">🪨 Knowledge Graph</div>
  <div class="tab" onclick="switchTab('bridge')">⚡ Agent Bridge</div>
  <div id="status-dot" class="off"></div>
</div>
<div id="tab-graph" class="tab-content active">GRAPH_HTML_PLACEHOLDER</div>
<div id="tab-bridge" class="tab-content">BRIDGE_HTML_PLACEHOLDER</div>
<script>
function switchTab(id) {
  document.querySelectorAll('.tab').forEach((t,i) => {
    t.classList.toggle('active', i === (id==='graph'?0:1));
  });
  document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
  document.getElementById('tab-'+id).classList.add('active');
  if (id==='bridge' && window._bridgeInit) window._bridgeInit();
}
</script>
</body></html>"""

GRAPH_HTML = """
<div id="controls" style="
  position:absolute; top:0; left:0; right:0; z-index:10;
  background:rgba(7,7,13,0.92); backdrop-filter:blur(12px);
  padding:10px 20px; display:flex; align-items:center; gap:16px;
  border-bottom:1px solid rgba(255,255,255,0.06);
">
  <span class="stats" id="stats" style="font-size:12px;color:#888;white-space:nowrap;"></span>
  <input type="text" id="search" placeholder="Search nodes..." style="
    flex:1; max-width:280px; padding:6px 12px;
    background:rgba(255,255,255,0.06); border:1px solid rgba(255,255,255,0.1);
    border-radius:6px; color:#fff; font-size:13px; outline:none;
  ">
  <div id="filters" style="display:flex;gap:6px;flex-wrap:wrap;"></div>
</div>
<div id="tooltip" style="
  position:fixed; pointer-events:none; z-index:20;
  background:rgba(15,15,25,0.95); backdrop-filter:blur(8px);
  border:1px solid rgba(255,255,255,0.1); border-radius:8px;
  padding:12px 16px; max-width:360px; font-size:13px;
  box-shadow:0 8px 32px rgba(0,0,0,0.5); display:none; line-height:1.5;
"></div>
<div id="detail" style="
  position:fixed; right:0; top:42px; bottom:0; width:340px; z-index:15;
  background:rgba(7,7,13,0.96); backdrop-filter:blur(12px);
  border-left:1px solid rgba(255,255,255,0.06);
  padding:60px 20px 20px; overflow-y:auto; transform:translateX(100%);
  transition:transform 0.2s ease;
"><span style="position:absolute;top:16px;right:16px;cursor:pointer;font-size:18px;color:#666;" onclick="this.parentElement.style.transform='translateX(100%)'">✕</span><div id="detail-content"></div></div>
<svg id="graph" style="position:absolute;top:0;left:0;width:100%;height:100%;"></svg>

<script src="https://d3js.org/d3.v7.min.js"></script>
<script>
const COLORS = {
  agent:'#6366f1',person:'#ec4899',project:'#10b981',contract:'#f59e0b',
  function:'#8b5cf6',vulnerability:'#ef4444',decision:'#06b6d4',tool:'#f97316',
  infrastructure:'#3b82f6',lesson:'#a855f7',pattern:'#14b8a6',concept:'#64748b',
  bug:'#dc2626',service:'#22c55e',config:'#eab308',event:'#e879f9',
  account:'#fb923c',document:'#94a3b8',technique:'#2dd4bf',workaround:'#fbbf24',
  insight:'#c084fc',strategy:'#38bdf8'
};
let gData=null,sim=null,activeTypes=new Set(),searchTerm='',refs={};

function graphInit(){
  const c=document.getElementById('tab-graph'),W=c.offsetWidth,H=c.offsetHeight;
  const svg=d3.select('#graph').attr('width',W).attr('height',H);
  const g=svg.append('g');
  const zoom=d3.zoom().scaleExtent([0.15,5]).on('zoom',e=>g.attr('transform',e.transform));
  svg.call(zoom);
  const defs=svg.append('defs');
  Object.entries(COLORS).forEach(([t,c])=>{
    defs.append('marker').attr('id','a-'+t).attr('viewBox','0 -5 10 10')
      .attr('refX',20).attr('refY',0).attr('markerWidth',6).attr('markerHeight',6)
      .attr('orient','auto').append('path').attr('d','M0,-4L10,0L0,4').attr('fill',c).attr('opacity',0.4);
  });
  refs.svg=svg; refs.g=g; refs.zoom=zoom;
  refs.linkG=g.append('g'); refs.elG=g.append('g'); refs.nodeG=g.append('g'); refs.labelG=g.append('g');
  document.getElementById('search').addEventListener('input',e=>{searchTerm=e.target.value.toLowerCase();applyFilters();});
  document.addEventListener('keydown',e=>{if(e.key==='Escape')document.getElementById('detail').style.transform='translateX(100%)';});
  fetch('/data').then(r=>r.json()).then(d=>renderGraph(d));
}

function renderGraph(d){
  gData=d; const W=refs.svg.node().parentElement.offsetWidth,H=refs.svg.node().parentElement.offsetHeight;
  const nm={}; d.nodes.forEach(n=>{nm[n.name]=n;n.ec=0;});
  const links=[]; d.edges.forEach(e=>{if(!e.valid)return;const s=nm[e.source],t=nm[e.target];if(s&&t){s.ec++;t.ec++;links.push({source:e.source,target:e.target,relation:e.relation,context:e.context,weight:e.weight});}});
  refs.links=links;
  document.getElementById('stats').textContent=d.nodes.length+' nodes · '+links.length+' edges';
  const types=[...new Set(d.nodes.map(n=>n.type))].sort();
  const fDiv=document.getElementById('filters');
  if(!fDiv.children.length) types.forEach(t=>{
    const b=document.createElement('span');
    b.style.cssText='padding:3px 10px;border-radius:12px;font-size:11px;cursor:pointer;border:1px solid rgba(255,255,255,0.12);background:rgba(255,255,255,0.04);color:#aaa;transition:all 0.15s;';
    b.style.setProperty('--c',COLORS[t]||'#888');b.textContent=t+' ('+d.nodes.filter(n=>n.type===t).length+')';
    b.className='on';b.onclick=()=>{if(activeTypes.has(t)){activeTypes.delete(t);b.className='';b.style.borderColor='rgba(255,255,255,0.12)';b.style.color='#aaa';}else{activeTypes.add(t);b.className='on';b.style.borderColor=COLORS[t]||'#888';b.style.color=COLORS[t]||'#888';}applyFilters();};
    activeTypes.add(t); b.style.borderColor=COLORS[t]||'#888'; b.style.color=COLORS[t]||'#888';
    fDiv.appendChild(b);
  });
  const r=d=>Math.max(5,Math.min(20,4+(d.ec||0)*1.5));
  const link=refs.linkG.selectAll('line').data(links,d=>d.source+'→'+d.target+':'+d.relation);
  link.exit().transition().duration(300).attr('stroke-opacity',0).remove();
  const linkE=link.enter().append('line').attr('stroke',d=>{const sn=typeof d.source==='string'?nm[d.source]:d.source;return COLORS[sn?.type]||'#333';}).attr('stroke-opacity',0.15).attr('stroke-width',d=>Math.max(0.5,d.weight*0.8)).attr('marker-end',d=>{const sn=typeof d.source==='string'?nm[d.source]:d.source;return'url(#a-'+(sn?.type||'concept')+')';});
  refs.link=linkE.merge(link);
  const el=refs.elG.selectAll('text').data(links,d=>d.source+'→'+d.target+':'+d.relation);el.exit().remove();
  refs.edgeLabel=el.enter().append('text').text(d=>d.relation).attr('font-size',8).attr('fill','#444').attr('text-anchor','middle').attr('dy',-4).style('pointer-events','none').merge(el);
  const node=refs.nodeG.selectAll('circle').data(d.nodes,d=>d.name);node.exit().transition().duration(300).attr('r',0).remove();
  const nodeE=node.enter().append('circle').attr('r',0).attr('fill',d=>COLORS[d.type]||'#555').attr('stroke','rgba(255,255,255,0.1)').attr('stroke-width',1).attr('cursor','pointer')
    .on('mouseover',(e,d)=>{const tt=document.getElementById('tooltip');const edges=refs.links.filter(l=>{const sn=typeof l.source==='string'?l.source:l.source.name,tn=typeof l.target==='string'?l.target:l.target.name;return sn===d.name||tn===d.name;});tt.innerHTML='<div style="font-weight:600;font-size:15px;color:'+(COLORS[d.type])+'">'+d.name+'</div><div style="font-size:11px;text-transform:uppercase;color:'+(COLORS[d.type])+'">'+d.type+' · '+d.mentions+'x</div>'+(d.summary?'<div style="color:#bbb;margin-top:6px">'+d.summary+'</div>':'')+'<div style="font-size:12px;color:#888;margin-top:4px">'+edges.length+' connections</div>';tt.style.display='block';tt.style.left=(e.pageX+16)+'px';tt.style.top=(e.pageY-10)+'px';})
    .on('mouseout',()=>document.getElementById('tooltip').style.display='none')
    .on('click',(e,d)=>{const p=document.getElementById('detail'),c=document.getElementById('detail-content');const out=gData.edges.filter(e=>e.source===d.name&&e.valid),inc=gData.edges.filter(e=>e.target===d.name&&e.valid);let h='<h2 style="font-size:18px;color:'+COLORS[d.type]+'">'+d.name+'</h2><div style="font-size:12px;text-transform:uppercase;color:'+COLORS[d.type]+';margin-bottom:12px">'+d.type+'</div>'+(d.summary?'<div style="color:#bbb;margin-bottom:16px;line-height:1.5">'+d.summary+'</div>':'');if(out.length){h+='<div style="font-size:12px;font-weight:600;color:#666;margin:16px 0 8px;text-transform:uppercase">Outgoing →</div>';out.forEach(e=>h+='<div style="font-size:13px;margin-bottom:8px;line-height:1.4">→ <span style="color:#888;font-style:italic">'+e.relation+'</span> → <strong>'+e.target+'</strong>'+(e.context?'<span style="display:block;color:#666;font-size:12px;margin-top:2px">'+e.context+'</span>':'')+'</div>');}if(inc.length){h+='<div style="font-size:12px;font-weight:600;color:#666;margin:16px 0 8px;text-transform:uppercase">Incoming ←</div>';inc.forEach(e=>h+='<div style="font-size:13px;margin-bottom:8px;line-height:1.4">← <span style="color:#888;font-style:italic">'+e.relation+'</span> ← <strong>'+e.source+'</strong>'+(e.context?'<span style="display:block;color:#666;font-size:12px;margin-top:2px">'+e.context+'</span>':'')+'</div>');}c.innerHTML=h;p.style.transform='translateX(0)';})
    .call(d3.drag().on('start',(e,d)=>{if(!e.active)sim.alphaTarget(0.3).restart();d.fx=d.x;d.fy=d.y;}).on('drag',(e,d)=>{d.fx=e.x;d.fy=e.y;}).on('end',(e,d)=>{if(!e.active)sim.alphaTarget(0);d.fx=null;d.fy=null;}));
  nodeE.transition().duration(500).attr('r',r);
  refs.node=nodeE.merge(node);
  const label=refs.labelG.selectAll('text').data(d.nodes,d=>d.name);label.exit().remove();
  refs.label=label.enter().append('text').text(d=>d.name.length>20?d.name.slice(0,18)+'…':d.name).attr('font-size',d=>d.ec>5?12:10).attr('fill',d=>d.ec>5?'#ddd':'#888').attr('dx',d=>r(d)+4).attr('dy',3).style('pointer-events','none').attr('font-weight',d=>d.ec>8?600:400).merge(label);
  if(sim)sim.stop();
  sim=d3.forceSimulation(d.nodes).force('link',d3.forceLink(links).id(d=>d.name).distance(90).strength(0.3)).force('charge',d3.forceManyBody().strength(-200)).force('center',d3.forceCenter(W/2,H/2)).force('collision',d3.forceCollide().radius(d=>r(d)+8))
    .on('tick',()=>{refs.link.attr('x1',d=>d.source.x).attr('y1',d=>d.source.y).attr('x2',d=>d.target.x).attr('y2',d=>d.target.y);refs.edgeLabel.attr('x',d=>(d.source.x+d.target.x)/2).attr('y',d=>(d.source.y+d.target.y)/2);refs.node.attr('cx',d=>d.x).attr('cy',d=>d.y);refs.label.attr('x',d=>d.x).attr('y',d=>d.y);});
}

function applyFilters(){
  const vis=new Set();
  gData.nodes.forEach(n=>{if(activeTypes.has(n.type)&&(!searchTerm||n.name.toLowerCase().includes(searchTerm)||(n.summary||'').toLowerCase().includes(searchTerm)))vis.add(n.name);});
  if(searchTerm){const m=new Set(vis);refs.links.forEach(l=>{const sn=typeof l.source==='string'?l.source:l.source.name,tn=typeof l.target==='string'?l.target:l.target.name;if(m.has(sn))vis.add(tn);if(m.has(tn))vis.add(sn);});}
  refs.node.attr('opacity',d=>vis.has(d.name)?1:0.06);refs.label.attr('opacity',d=>vis.has(d.name)?1:0.04);
  refs.link.attr('opacity',d=>{const sn=typeof d.source==='string'?d.source:d.source.name,tn=typeof d.target==='string'?d.target:d.target.name;return vis.has(sn)&&vis.has(tn)?0.3:0.02;});
  refs.edgeLabel.attr('opacity',d=>{const sn=typeof d.source==='string'?d.source:d.source.name,tn=typeof d.target==='string'?d.target:d.target.name;return vis.has(sn)&&vis.has(tn)?0.6:0;});
}
graphInit();
</script>
"""

BRIDGE_HTML = """
<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"}}</script>
<canvas id="bridge-canvas" style="width:100%;height:100%;cursor:pointer;"></canvas>

<!-- Agent detail panel (slide-in) -->
<div id="agent-detail" style="
  position:absolute; right:0; top:0; bottom:0; width:320px;
  background:rgba(7,7,13,0.96); backdrop-filter:blur(16px);
  border-left:1px solid rgba(255,255,255,0.08);
  transform:translateX(100%); transition:transform 0.25s ease;
  display:flex; flex-direction:column; pointer-events:auto; z-index:10;
">
  <div id="agent-detail-header" style="padding:10px 16px;border-bottom:1px solid rgba(255,255,255,0.06);flex-shrink:0;">
    <span id="agent-detail-close" style="position:absolute;top:8px;right:12px;cursor:pointer;font-size:16px;color:#555;">✕</span>
    <div id="agent-detail-title" style="font-size:15px;font-weight:600;"></div>
    <div id="agent-detail-role" style="font-size:10px;text-transform:uppercase;letter-spacing:1px;margin-top:2px;"></div>
  </div>
  <div style="flex:1;overflow-y:auto;min-height:0;">
    <div id="agent-detail-info" style="padding:10px 16px;border-bottom:1px solid rgba(255,255,255,0.06);font-size:11px;"></div>
    <div style="padding:8px 16px 4px;display:flex;justify-content:space-between;align-items:center;">
      <span style="font-size:10px;text-transform:uppercase;letter-spacing:1px;color:#666;">Activity Log</span>
      <button id="agent-log-download" style="
        background:rgba(255,255,255,0.04);border:1px solid rgba(255,255,255,0.1);
        border-radius:4px;color:#888;font-size:9px;padding:2px 8px;cursor:pointer;
      ">⬇ Download</button>
    </div>
    <div id="agent-detail-logs" style="padding:0 16px 12px;"></div>
  </div>
</div>

<!-- Screen zoom overlay -->
<div id="screen-overlay" style="
  display:none; position:absolute; top:0; left:0; right:0; bottom:0; z-index:50;
  background:rgba(0,0,0,0.75); backdrop-filter:blur(6px);
  align-items:center; justify-content:center; cursor:pointer;
" onclick="closeScreenOverlay()">
  <div id="screen-overlay-inner" style="
    position:relative; width:85%; max-width:1200px; aspect-ratio:2/1;
    border:1px solid rgba(48,128,192,0.3); border-radius:8px; overflow:hidden;
    box-shadow:0 0 60px rgba(48,128,192,0.15);
  ">
    <canvas id="screen-overlay-canvas" style="width:100%;height:100%;display:block;"></canvas>
    <div id="screen-overlay-title" style="
      position:absolute; top:0; left:0; right:0; padding:8px 16px;
      background:linear-gradient(rgba(8,12,22,0.8),transparent);
      font-size:11px; letter-spacing:2px; text-transform:uppercase; color:#3080c0;
    "></div>
    <div style="position:absolute;top:8px;right:12px;font-size:14px;color:#555;">✕ ESC</div>
  </div>
</div>

<!-- Mini status bar (always visible, bottom-left) -->
<div id="agent-mini" style="
  position:absolute; left:20px; bottom:20px;
  display:flex; gap:10px; pointer-events:auto;
"></div>

<!-- 3D-projected overlays for agent status -->
<div id="agent-overlays" style="position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none;overflow:hidden;">
</div>
<style>
.agent-hud {
  position:absolute; display:flex; align-items:center; gap:6px;
  transform:translate(-50%,-100%); white-space:nowrap;
  font-family:'Inter',-apple-system,system-ui,sans-serif;
  transition: opacity 0.3s;
}
.agent-hud .hud-text {
  font-size:10px; color:#888; letter-spacing:0.5px;
  text-shadow: 0 0 6px rgba(0,0,0,0.9);
}
.agent-hud .hud-time {
  font-size:10px; font-weight:600; font-family:monospace;
  text-shadow: 0 0 6px rgba(0,0,0,0.9);
}

</style>

<script type="module">
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { OutlineEffect } from 'three/addons/effects/OutlineEffect.js';

let scene, camera, renderer, effect, controls;
let agentMeshes = {};
let agentData = [];
let logData = [];
let clock = new THREE.Clock();
let initialized = false;
let raycaster = null, mouse = null;
let selectedAgent = null;
let clickableObjects = [];
let screenOverlayKey = null;
let screenMeshes = [];
let activeBeams = [];  // [{line, particle, startTime, from, to}, ...]
let evaDeskPositions = []; // [{x,y,z,idx}, ...] filled during scene setup
let evaBlobs = {};   // {deskIdx: {blob, glow, label, line}} active worker meshes
let currentEvaData = null; // latest swarm state from server

window._bridgeInit = () => { if (!initialized) init(); };

function init() {
  initialized = true;
  const container = document.getElementById('tab-bridge');
  const canvas = document.getElementById('bridge-canvas');
  const W = container.offsetWidth, H = container.offsetHeight;

  raycaster = new THREE.Raycaster();
  mouse = new THREE.Vector2();

  // Renderer
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setSize(W, H);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  // Anime outline effect
  effect = new OutlineEffect(renderer, {
    defaultThickness: 0.003,
    defaultColor: [0.15, 0.15, 0.18],
    defaultAlpha: 0.9,
  });

  // Scene — dark void with grid fading out
  scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0a0a12);
  scene.fog = new THREE.FogExp2(0x0a0a12, 0.015);

  // Camera — slightly above, looking down into the bridge pit
  camera = new THREE.PerspectiveCamera(50, W / H, 0.1, 200);
  camera.position.set(0, 18, 30);
  camera.lookAt(0, 2, -2);

  // Controls
  controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.05;
  controls.minDistance = 8;
  controls.maxDistance = 50;
  controls.maxPolarAngle = Math.PI / 2.05;
  controls.target.set(0, 2, -2);
  controls.autoRotate = true;
  controls.autoRotateSpeed = 0.2;

  // Lighting — strong overhead + cool fill for cel shading contrast
  scene.add(new THREE.AmbientLight(0x606878, 0.8));

  const mainLight = new THREE.DirectionalLight(0xfff0e0, 1.8);
  mainLight.position.set(5, 25, 8);
  mainLight.castShadow = true;
  mainLight.shadow.mapSize.set(1024, 1024);
  mainLight.shadow.camera.near = 1;
  mainLight.shadow.camera.far = 50;
  mainLight.shadow.camera.left = -25;
  mainLight.shadow.camera.right = 25;
  mainLight.shadow.camera.top = 25;
  mainLight.shadow.camera.bottom = -25;
  scene.add(mainLight);

  // Cool fill from front (screen bounce light)
  scene.add(new THREE.DirectionalLight(0x90a0c0, 0.5).translateZ(15));

  // Under-light on bridge surfaces
  const underLight = new THREE.PointLight(0x4060a0, 0.6, 30);
  underLight.position.set(0, -2, 2);
  scene.add(underLight);

  buildBridge();
  fetchAgents();
  animate();

  // Click detection
  canvas.addEventListener('click', onCanvasClick);
  document.getElementById('agent-detail-close').addEventListener('click', closeDetail);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { closeDetail(); closeScreenOverlay(); } });

  window.addEventListener('resize', () => {
    const W2 = container.offsetWidth, H2 = container.offsetHeight;
    camera.aspect = W2 / H2;
    camera.updateProjectionMatrix();
    renderer.setSize(W2, H2);
    effect.setSize(W2, H2);
  });
}

function onCanvasClick(e) {
  const rect = e.target.getBoundingClientRect();
  mouse.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  mouse.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(mouse, camera);
  const hits = raycaster.intersectObjects(clickableObjects, true);
  if (hits.length > 0) {
    let obj = hits[0].object;
    // Check if it's a screen
    if (obj.userData.screenKey) {
      openScreenOverlay(obj.userData.screenKey, obj.userData.screenLabel);
      return;
    }
    // Walk up to find agent id
    while (obj && !obj.userData.agentId) obj = obj.parent;
    if (obj?.userData.agentId) {
      openAgentDetail(obj.userData.agentId);
    }
  }
}

function openScreenOverlay(key, label) {
  screenOverlayKey = key;
  const overlay = document.getElementById('screen-overlay');
  const oCanvas = document.getElementById('screen-overlay-canvas');
  const titleEl = document.getElementById('screen-overlay-title');
  titleEl.textContent = label || key.toUpperCase();
  // Copy the dashboard canvas content at full resolution
  const src = dashTextures[key];
  if (src) {
    oCanvas.width = src.canvas.width;
    oCanvas.height = src.canvas.height;
    const ctx = oCanvas.getContext('2d');
    ctx.drawImage(src.canvas, 0, 0);
  }
  overlay.style.display = 'flex';
}

function closeScreenOverlay() {
  document.getElementById('screen-overlay').style.display = 'none';
  screenOverlayKey = null;
}

function closeDetail() {
  document.getElementById('agent-detail').style.transform = 'translateX(100%)';
  selectedAgent = null;
}

function openAgentDetail(agentId) {
  selectedAgent = agentId;
  const panel = document.getElementById('agent-detail');
  panel.style.transform = 'translateX(0)';
  updateDetailPanel();
  // Fetch session history for this agent, show only prompts (user messages)
  const baseId = agentId.split('-')[0];
  const agentMap = {clod:'main', magi:'magi', janny:'main'};
  const fetchAgent = agentMap[baseId] || baseId;
  fetch('/history?agent='+fetchAgent+'&limit=80').then(r=>r.json()).then(d => {
    logData = (d.history || []).filter(e => e.agent === fetchAgent && e.role === 'user');
    updateDetailLogs();
  });
  // Also fetch cron logs for Janny
  const agents = agentData.filter(a => a.id === agentId || a.id.startsWith(agentId));
  const cronIds = agents.map(a => a.cronId).filter(Boolean);
  if (cronIds.length) {
    Promise.all(cronIds.map(id => fetch('/logs?id='+id+'&limit=20').then(r=>r.json())))
      .then(results => {
        const cronLogs = results.flatMap(r => r.logs).sort((a,b) => b.ts - a.ts);
        // Merge cron logs into logData as special entries
        cronLogs.forEach(cl => {
          logData.push({
            agent: 'janny', role: 'cron', ts: cl.ts, time: new Date(cl.ts).toISOString(),
            content: (cl.status==='ok'?'✓':'✗')+' '+cl.action+(cl.summary?' — '+cl.summary:''),
            duration: cl.duration, tokens: cl.tokens,
          });
        });
        logData.sort((a,b) => b.ts - a.ts);
        logData = logData.slice(0, 50);
        updateDetailLogs();
      });
  }
  // Wire download button
  const dlBtn = document.getElementById('agent-log-download');
  dlBtn.onclick = () => {
    window.open('/history?agent='+fetchAgent+'&limit=500', '_blank');
  };
}

function updateDetailPanel() {
  // Find all agent entries matching this id (for Janny, there are hourly + daily)
  const agents = agentData.filter(a => a.id === selectedAgent || a.id.startsWith(selectedAgent));
  const primary = agents[0];
  if (!primary) return;

  const titleEl = document.getElementById('agent-detail-title');
  const roleEl = document.getElementById('agent-detail-role');
  const infoEl = document.getElementById('agent-detail-info');

  titleEl.textContent = primary.name;
  titleEl.style.color = primary.color;
  roleEl.textContent = primary.role;
  roleEl.style.color = primary.color + '99';

  let h = '';
  agents.forEach((a, i) => {
    if (i > 0) h += '<div style="margin-top:8px;padding-top:8px;border-top:1px solid rgba(255,255,255,0.04);"></div>';
    if (agents.length > 1) h += '<div style="font-size:10px;font-weight:600;color:'+a.color+';margin-bottom:4px;">'+a.role+'</div>';

    // Status
    const statusColor = a.status === 'active' ? '#22c55e' : '#555';
    const statusText = a.status === 'active' ? '● ACTIVE' : '○ IDLE';
    h += '<div style="display:flex;justify-content:space-between;margin-bottom:5px;">';
    h += '<span style="color:#888;">Status</span>';
    h += '<span style="color:'+statusColor+';font-weight:600;">'+statusText+'</span></div>';

    // Model
    if (a.model) {
      h += '<div style="display:flex;justify-content:space-between;margin-bottom:5px;">';
      h += '<span style="color:#888;">Model</span>';
      h += '<span style="color:#aaa;font-family:monospace;font-size:10px;">'+a.model+'</span></div>';
    }

    // Schedule
    if (a.schedule) {
      h += '<div style="display:flex;justify-content:space-between;margin-bottom:5px;">';
      h += '<span style="color:#888;">Schedule</span>';
      h += '<span style="color:#aaa;font-family:monospace;font-size:10px;">'+a.schedule+'</span></div>';
    }

    // Next run
    if (a.nextRun) {
      const next = new Date(a.nextRun);
      const mins = Math.max(0, Math.round((next - Date.now()) / 60000));
      const timeStr = mins < 60 ? mins+'m' : Math.floor(mins/60)+'h '+mins%60+'m';
      h += '<div style="display:flex;justify-content:space-between;margin-bottom:5px;">';
      h += '<span style="color:#888;">Next run</span>';
      h += '<span style="color:#06b6d4;">'+timeStr+'</span></div>';
    }

    // Last run
    if (a.lastRun) {
      const ago = Math.round((Date.now() - a.lastRun) / 60000);
      const agoText = ago < 60 ? ago+'m ago' : Math.floor(ago/60)+'h '+ago%60+'m ago';
      const durText = a.lastDuration ? ' ('+((a.lastDuration)/1000).toFixed(1)+'s)' : '';
      const lastColor = a.lastStatus === 'ok' ? '#22c55e' : a.lastStatus === 'error' ? '#ef4444' : '#888';
      h += '<div style="display:flex;justify-content:space-between;margin-bottom:5px;">';
      h += '<span style="color:#888;">Last run</span>';
      h += '<span style="color:'+lastColor+';">'+agoText+durText+'</span></div>';
    }

    // Consecutive errors
    if (a.consecutiveErrors > 0) {
      h += '<div style="display:flex;justify-content:space-between;margin-bottom:5px;">';
      h += '<span style="color:#888;">Errors</span>';
      h += '<span style="color:#ef4444;font-weight:600;">'+a.consecutiveErrors+' consecutive</span></div>';
    }

    // Description
    if (a.desc) {
      h += '<div style="margin-top:6px;color:#777;font-size:10px;line-height:1.4;">'+a.desc+'</div>';
    }

    // Tasks
    if (a.tasks && a.tasks.length) {
      h += '<div style="margin-top:6px;">';
      h += '<div style="font-size:9px;text-transform:uppercase;color:#555;margin-bottom:2px;">Tasks</div>';
      a.tasks.forEach(t => {
        h += '<div style="font-size:10px;color:#888;padding:1px 0;">▸ '+t+'</div>';
      });
      h += '</div>';
    }
  });

  infoEl.innerHTML = h;
}

function updateDetailLogs() {
  const logsEl = document.getElementById('agent-detail-logs');
  if (!logData.length) {
    logsEl.innerHTML = '<div style="color:#444;font-size:12px;padding:12px 0;">No activity yet</div>';
    return;
  }
  let h = '';
  logData.forEach(entry => {
    const time = new Date(entry.ts);
    const ago = Math.round((Date.now() - entry.ts) / 60000);
    const agoText = ago < 60 ? ago+'m ago' : ago < 1440 ? Math.floor(ago/60)+'h ago' : Math.floor(ago/1440)+'d ago';
    const timeStr = time.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});

    const role = entry.role || '?';
    let borderColor, icon, label;
    if (role === 'user') {
      borderColor = '#3b82f6'; icon = '▸'; label = 'PROMPT';
    } else if (role === 'assistant') {
      borderColor = '#f97316'; icon = '◂'; label = 'RESPONSE';
      if (entry.agent === 'magi') { borderColor = '#8b5cf6'; }
    } else if (role === 'cron') {
      borderColor = '#22c55e'; icon = '⟳'; label = 'CRON';
    } else {
      borderColor = '#555'; icon = '·'; label = role.toUpperCase();
    }

    // Escape HTML
    const safe = (entry.content || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');

    h += '<div style="margin-bottom:3px;padding:5px 8px;background:rgba(255,255,255,0.02);border-radius:3px;border-left:2px solid '+borderColor+';">';
    h += '<div style="display:flex;justify-content:space-between;align-items:center;">';
    h += '<span style="font-size:9px;font-weight:600;color:'+borderColor+';letter-spacing:0.5px;">'+icon+' '+label;
    if (entry.agent) h += ' <span style="color:#555;font-weight:400;">'+entry.agent+'</span>';
    h += '</span>';
    h += '<span style="font-size:9px;color:#444;">'+timeStr+' · '+agoText+'</span>';
    h += '</div>';
    h += '<div style="font-size:10px;color:#999;margin-top:3px;line-height:1.4;word-break:break-word;">'+safe+'</div>';
    if (entry.duration || entry.tokens) {
      h += '<div style="font-size:9px;color:#444;margin-top:2px;">';
      if (entry.duration) h += '⏱ '+(entry.duration/1000).toFixed(1)+'s';
      if (entry.duration && entry.tokens) h += ' · ';
      if (entry.tokens) h += entry.tokens.toLocaleString()+' tok';
      h += '</div>';
    }
    h += '</div>';
  });
  logsEl.innerHTML = h;
}

// ── Toon material factory ──
function makeToon(color, opts = {}) {
  // Create a 4-step gradient map for cel shading
  if (!window._gradMap) {
    const c = document.createElement('canvas');
    c.width = 4; c.height = 1;
    const ctx = c.getContext('2d');
    ctx.fillStyle = '#555'; ctx.fillRect(0, 0, 1, 1);
    ctx.fillStyle = '#999'; ctx.fillRect(1, 0, 1, 1);
    ctx.fillStyle = '#ccc'; ctx.fillRect(2, 0, 1, 1);
    ctx.fillStyle = '#fff'; ctx.fillRect(3, 0, 1, 1);
    window._gradMap = new THREE.CanvasTexture(c);
    window._gradMap.minFilter = THREE.NearestFilter;
    window._gradMap.magFilter = THREE.NearestFilter;
  }
  const mat = new THREE.MeshToonMaterial({
    color: new THREE.Color(color),
    gradientMap: window._gradMap,
    ...opts,
  });
  return mat;
}

// ── Dashboard screen textures (canvas-based, updated periodically) ──
let dashTextures = {};
let systemStats = {};

// Dashboard screen updates handled by unified pollAll()

function createDashCanvas(w, h) {
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  const tex = new THREE.CanvasTexture(c);
  tex.minFilter = THREE.LinearFilter;
  return { canvas: c, ctx: c.getContext('2d'), tex };
}

function drawMainScreen() {
  const d = dashTextures.main;
  if (!d) return;
  const { ctx, tex } = d;
  const w = 1024, h = 512;
  ctx.fillStyle = '#080c16'; ctx.fillRect(0, 0, w, h);
  ctx.fillStyle = '#e87020'; ctx.font = 'bold 26px monospace';
  ctx.fillText('NERV COMMAND \u2014 SYSTEM STATUS', 30, 38);
  ctx.fillStyle = '#1a2838'; ctx.fillRect(20, 48, w-40, 2);
  const s = systemStats;
  ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
  ctx.fillText('\u25b8 HETZNER VPS', 30, 75);
  ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
  const uH = s.uptimeSec ? Math.floor(s.uptimeSec/3600) : 0;
  const uM = s.uptimeSec ? Math.floor((s.uptimeSec%3600)/60) : 0;
  ctx.fillText('UPTIME  ' + uH + 'h ' + uM + 'm', 40, 98);
  ctx.fillText('CPU     ' + (s.load ? s.load.map(l=>l.toFixed(2)).join('  ') : '\u2014'), 40, 118);
  ctx.fillText('MEM     ' + (s.memUsedMB||0) + '/' + (s.memTotalMB||0) + 'MB (' + (s.memPct||0) + '%)', 40, 138);
  ctx.fillText('DISK    ' + (s.diskUsedGB||0) + '/' + (s.diskTotalGB||0) + 'GB (' + (s.diskPct||0) + '%)', 40, 158);
  ctx.fillStyle = '#101828'; ctx.fillRect(40, 168, 200, 8);
  ctx.fillStyle = (s.memPct||0)>80?'#c04040':'#3080c0'; ctx.fillRect(40, 168, (s.memPct||0)*2, 8);
  ctx.fillStyle = '#101828'; ctx.fillRect(40, 180, 200, 8);
  ctx.fillStyle = (s.diskPct||0)>80?'#c04040':'#40a060'; ctx.fillRect(40, 180, (s.diskPct||0)*2, 8);
  ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
  ctx.fillText('\u25b8 CONNECTED NODES', 530, 75);
  ctx.font = '14px monospace';
  if (s.nodes && s.nodes.length) {
    s.nodes.forEach((n, i) => {
      const y = 98 + i * 32;
      ctx.fillStyle = n.connected ? '#40c060' : '#c04040';
      ctx.fillText(n.connected ? '\u25cf' : '\u25cb', 540, y);
      ctx.fillStyle = '#8090a0'; ctx.fillText(n.name + ' (' + n.platform + ')', 560, y);
      ctx.fillStyle = '#506070'; ctx.fillText(n.caps.join(', '), 560, y + 15);
    });
  }
  ctx.fillStyle = '#1a2838'; ctx.fillRect(20, 210, w-40, 1);
  ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
  ctx.fillText('\u25b8 KNOWLEDGE GRAPH', 30, 240);
  ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
  ctx.fillText('Nodes: '+(s.graphNodes||0)+'   Edges: '+(s.graphEdges||0)+'   Episodes: '+(s.graphEpisodes||0), 40, 262);
  ctx.fillStyle = '#1a2838'; ctx.fillRect(20, 280, w-40, 1);
  ctx.fillStyle = '#e87020'; ctx.font = 'bold 15px monospace';
  ctx.fillText('\u25b8 AGENTS', 30, 310);
  ctx.font = '14px monospace';
  const agents = agentData || [];
  const seen = new Set(); let ay = 332;
  agents.forEach(a => {
    if (seen.has(a.name)) return; seen.add(a.name);
    const isActive = agents.filter(x=>x.name===a.name).some(x=>x.status==='active');
    ctx.fillStyle = isActive ? '#40c060' : '#404850';
    ctx.fillText(isActive ? '\u25cf' : '\u25cb', 40, ay);
    ctx.fillStyle = a.color || '#888'; ctx.fillText(a.name, 60, ay);
    ctx.fillStyle = '#506070'; ctx.fillText(a.role, 200, ay);
    if (a.nextRun) { const mins = Math.max(0, Math.round((a.nextRun - Date.now()) / 60000)); ctx.fillStyle = '#404850'; ctx.fillText('next: '+mins+'m', 530, ay); }
    ay += 22;
  });
  ctx.fillStyle = '#202838'; ctx.font = '11px monospace';
  ctx.fillText(new Date().toISOString().replace('T',' ').slice(0,19)+' UTC', w-240, h-12);
  ctx.fillText('OpenClaw v2026.2.26', 30, h-12);
  tex.needsUpdate = true;
}

function drawFullScreen(key, title, contentFn) {
  const d = dashTextures[key]; if (!d) return;
  const { ctx, tex, canvas } = d;
  const w = canvas.width, h = canvas.height;
  ctx.fillStyle = '#080c16'; ctx.fillRect(0, 0, w, h);
  // Title bar
  ctx.fillStyle = '#e87020'; ctx.font = 'bold 26px monospace'; ctx.fillText(title, 30, 38);
  ctx.fillStyle = '#1a2838'; ctx.fillRect(20, 48, w-40, 2);
  contentFn(ctx, w, h);
  // Timestamp
  ctx.fillStyle = '#202838'; ctx.font = '11px monospace';
  ctx.fillText(new Date().toISOString().replace('T',' ').slice(0,19)+' UTC', w-240, h-12);
  tex.needsUpdate = true;
}

function drawMemoryScreen() {
  drawFullScreen('sideL', 'MEMORY SYSTEM', (ctx, w, h) => {
    const s = systemStats;
    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 KNOWLEDGE GRAPH', 30, 80);
    ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
    ctx.fillText('Nodes:     ' + (s.graphNodes||0), 40, 108);
    ctx.fillText('Edges:     ' + (s.graphEdges||0), 40, 130);
    ctx.fillText('Episodes:  ' + (s.graphEpisodes||0), 40, 152);
    // Bar for nodes
    ctx.fillStyle = '#101828'; ctx.fillRect(40, 165, 200, 8);
    ctx.fillStyle = '#3080c0'; ctx.fillRect(40, 165, Math.min(200, (s.graphNodes||0)*2), 8);

    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 QMD SEMANTIC SEARCH', 30, 210);
    ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
    ctx.fillText('Backend:    QMD 1.1.0 (GGUF, CPU)', 40, 238);
    ctx.fillText('Mode:       query + MMR re-ranking', 40, 260);
    ctx.fillText('Cache:      50K entries', 40, 282);
    ctx.fillText('Decay:      30-day half-life', 40, 304);

    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 MAINTENANCE PIPELINE', 30, 348);
    ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
    const pipes = [
      ['Hourly extraction',    'Janny cron → extract → export → git push'],
      ['Daily consolidation',  'Extract → cleanup → prune → consolidate → push'],
      ['Pre-compaction flush',  'Agentic turn before context reset'],
      ['Cache-TTL pruning',    '1h TTL, stale tool results pruned'],
      ['Content hash tracking', 'Skips unchanged files'],
    ];
    pipes.forEach((p, i) => {
      const y = 375 + i * 28;
      ctx.fillStyle = '#40a060'; ctx.fillText('\\u25cf', 40, y);
      ctx.fillStyle = '#8090a0'; ctx.fillText(p[0], 58, y);
      ctx.fillStyle = '#506070'; ctx.fillText(p[1], 280, y);
    });
  });
}

function drawNodeScreen() {
  drawFullScreen('sideR', 'CONNECTED NODES', (ctx, w, h) => {
    const nodes = systemStats.nodes || [];
    if (!nodes.length) {
      ctx.fillStyle = '#444'; ctx.font = '16px monospace';
      ctx.fillText('No nodes connected', 40, 100);
      return;
    }
    nodes.forEach((n, i) => {
      const y = 80 + i * 140;
      // Node header
      ctx.fillStyle = n.connected ? '#40c060' : '#c04040'; ctx.font = 'bold 18px monospace';
      ctx.fillText((n.connected ? '\\u25cf' : '\\u25cb') + ' ' + n.name, 30, y);
      ctx.fillStyle = n.connected ? '#22c55e' : '#ef4444'; ctx.font = 'bold 12px monospace';
      ctx.fillText(n.connected ? 'ONLINE' : 'OFFLINE', 350, y);

      ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
      ctx.fillText('Platform:   ' + (n.platform || '?'), 50, y + 30);
      ctx.fillText('OS:         ' + (n.os || 'macOS'), 50, y + 52);

      // Capabilities as badges
      ctx.fillStyle = '#3080c0'; ctx.font = 'bold 13px monospace';
      ctx.fillText('Capabilities:', 50, y + 80);
      ctx.font = '13px monospace';
      (n.caps || []).forEach((cap, ci) => {
        const cx = 200 + ci * 110;
        ctx.fillStyle = '#1a2838'; ctx.fillRect(cx-4, y+66, 100, 20);
        ctx.fillStyle = '#6090c0'; ctx.fillText(cap, cx, y+80);
      });

      // Separator
      if (i < nodes.length - 1) {
        ctx.fillStyle = '#1a2838'; ctx.fillRect(30, y+110, w-60, 1);
      }
    });
  });
}

function drawProjectScreen() {
  drawFullScreen('outerL', 'PROJECT ACTIVITY', (ctx, w, h) => {
    const s = systemStats;
    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 WORKSPACE REPOSITORY', 30, 80);
    ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
    ctx.fillText('Branch:     ' + (s.gitBranch || '?'), 40, 108);
    ctx.fillText('Uncommitted: ' + (s.gitDirty || 0) + ' files', 40, 130);

    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 RECENT COMMITS', 30, 175);
    ctx.font = '14px monospace';
    (s.gitLog || []).forEach((g, i) => {
      const y = 205 + i * 36;
      ctx.fillStyle = '#e87020'; ctx.fillText(g.hash, 40, y);
      ctx.fillStyle = '#506070'; ctx.fillText(g.ago, 120, y);
      ctx.fillStyle = '#8090a0';
      const msg = (g.msg || '').length > 55 ? g.msg.slice(0, 52) + '...' : (g.msg || '');
      ctx.fillText(msg, 280, y);
    });

    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 ACTIVE PROJECTS', 30, 400);
    ctx.font = '14px monospace';
    const projects = [
      ['JamJar', 'DeFi yield vault', 'Solidity + Foundry', '33/33 tests'],
      ['Plank Agents', 'Agent infrastructure', 'Knowledge graphs, memory', 'Active'],
      ['Workspace', 'Clod\\'s home', 'Memory, tools, config', 'Always'],
    ];
    projects.forEach((p, i) => {
      const y = 430 + i * 24;
      ctx.fillStyle = '#f97316'; ctx.fillText('\\u25b8', 40, y);
      ctx.fillStyle = '#8090a0'; ctx.fillText(p[0], 60, y);
      ctx.fillStyle = '#506070'; ctx.fillText(p[1], 220, y);
      ctx.fillStyle = '#506070'; ctx.fillText(p[2], 430, y);
      ctx.fillStyle = '#40a060'; ctx.fillText(p[3], 650, y);
    });
  });
}

function drawCommsScreen() {
  drawFullScreen('outerR', 'COMMS & SESSIONS', (ctx, w, h) => {
    const s = systemStats;
    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 CHANNELS', 30, 80);
    ctx.font = '14px monospace';
    const channels = [
      ['Webchat',  'Active', '#40c060'],
      ['Telegram', 'Connected', '#40c060'],
    ];
    channels.forEach((ch, i) => {
      const y = 108 + i * 28;
      ctx.fillStyle = ch[2]; ctx.fillText('\\u25cf', 40, y);
      ctx.fillStyle = '#8090a0'; ctx.fillText(ch[0], 60, y);
      ctx.fillStyle = ch[2]; ctx.fillText(ch[1], 220, y);
    });

    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 SESSIONS', 30, 195);
    ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
    ctx.fillText('Active:  ' + (s.activeSessions || '?'), 40, 223);
    ctx.fillText('Total:   ' + (s.totalSessions || '?'), 40, 245);

    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 EMAIL', 30, 290);
    ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
    ctx.fillText('Account:  jzclod@icloud.com', 40, 318);
    ctx.fillText('Client:   himalaya (CLI)', 40, 340);
    ctx.fillText('IMAP:     imap.mail.me.com:993', 40, 362);

    ctx.fillStyle = '#3080c0'; ctx.font = 'bold 15px monospace';
    ctx.fillText('\\u25b8 AUTH', 30, 408);
    ctx.font = '14px monospace'; ctx.fillStyle = '#7888a0';
    ctx.fillText('Model:    Claude Max Pro ($200/mo)', 40, 436);
    ctx.fillText('Auth:     Setup/OAuth token', 40, 458);
    ctx.fillStyle = '#40a060'; ctx.fillText('\\u25cf Token valid', 40, 480);
  });
}

function updateDashScreens() {
  drawMainScreen();
  drawMemoryScreen();
  drawNodeScreen();
  drawProjectScreen();
  drawCommsScreen();
  // Refresh overlay if open
  if (screenOverlayKey && dashTextures[screenOverlayKey]) {
    const oCanvas = document.getElementById('screen-overlay-canvas');
    const ctx = oCanvas.getContext('2d');
    ctx.drawImage(dashTextures[screenOverlayKey].canvas, 0, 0);
  }
}

function buildBridge() {
  const C = {
    platLight: 0xc8c8d0, platMid: 0xa0a0a8, platDark: 0x707078,
    floor: 0x888890, floorDark: 0x606068, console: 0x484850,
    screen: 0x121828, screenGlow: 0x3080c0, railing: 0x909098,
    orange: 0xe87020, green: 0x40a060, chair: 0x282830,
    gridDim: 0x1a1a24, gridBright: 0x2a2a38,
    jPink: 0xffb0c8, jLav: 0xc8b0e8, jMint: 0xa0e8c0,
    jYellow: 0xf8e8a0, jCream: 0xfff0e0, jWood: 0x8b6b4a,
  };

  // ── Helpers ──
  function rail(x1,z1,x2,z2,y) {
    const dx=x2-x1,dz=z2-z1,len=Math.sqrt(dx*dx+dz*dz),ang=Math.atan2(dz,dx);
    for (const oy of [0.5,1.0]) {
      const b = new THREE.Mesh(new THREE.BoxGeometry(len,0.05,0.05), makeToon(C.railing));
      b.position.set((x1+x2)/2,y+oy,(z1+z2)/2); b.rotation.y=-ang; scene.add(b);
    }
    for (let i=0,n=Math.max(2,Math.floor(len/3)); i<=n; i++) {
      const p = new THREE.Mesh(new THREE.BoxGeometry(0.05,1.05,0.05), makeToon(C.railing));
      p.position.set(x1+dx*i/n,y+0.52,z1+dz*i/n); scene.add(p);
    }
  }

  function makeConsole(g, opts={}) {
    const w = opts.w || 3.8, d = opts.d || 1.8, screens = opts.screens || 3;
    const dsk = new THREE.Mesh(new THREE.BoxGeometry(w,0.6,d), makeToon(C.console));
    dsk.position.y = 0.6; dsk.castShadow = true; g.add(dsk);
    g.add(new THREE.Mesh(new THREE.BoxGeometry(w-0.4,0.06,d-0.4), makeToon(C.screen)).translateY(0.94));
    g.add(new THREE.Mesh(new THREE.BoxGeometry(w*0.5,0.04,0.5), makeToon(0x303038)).translateY(0.94).translateZ(d*0.25));
    const sw = (w-0.6)/screens;
    for (let m = 0; m < screens; m++) {
      const x = (m - (screens-1)/2) * sw;
      const scr = new THREE.Mesh(new THREE.BoxGeometry(sw-0.1, sw*0.75, 0.04), makeToon(C.screen));
      scr.position.set(x, 1.5, -d*0.35); scr.rotation.x = -0.1; g.add(scr);
      const bz = new THREE.Mesh(new THREE.BoxGeometry(sw, sw*0.75+0.1, 0.03), makeToon(C.console));
      bz.position.set(x, 1.5, -d*0.32); bz.rotation.x = -0.1; g.add(bz);
    }
    g.add(new THREE.Mesh(new THREE.BoxGeometry(0.15,0.55,0.15), makeToon(C.console)).translateY(1.1).translateZ(-d*0.35));
    // Chair
    g.add(new THREE.Mesh(new THREE.BoxGeometry(1.0,0.12,1.0), makeToon(C.chair)).translateY(0.06).translateZ(d*0.6));
    g.add(new THREE.Mesh(new THREE.BoxGeometry(1.0,1.2,0.1), makeToon(C.chair)).translateY(0.66).translateZ(d*0.6+0.45));
  }

  // ── Grid ──
  const grid = new THREE.GridHelper(300, 150, C.gridBright, C.gridDim);
  grid.position.y = -0.01; grid.material.transparent = true; grid.material.opacity = 0.45;
  scene.add(grid);

  // ── Main upper platform (with hole for pit) ──
  // Pit spans x=-13..13, z=-8..14. Platform spans x=-22..22, z=-20..20.
  const platY = 0.3, platH = 0.6;
  // Back section: full width, z=-20 to z=-8
  const pBack = new THREE.Mesh(new THREE.BoxGeometry(44, platH, 12), makeToon(C.platLight));
  pBack.position.set(0, platY, -14); pBack.receiveShadow = true; scene.add(pBack);
  // Front section: full width, z=14 to z=20
  const pFront = new THREE.Mesh(new THREE.BoxGeometry(44, platH, 6), makeToon(C.platLight));
  pFront.position.set(0, platY, 17); pFront.receiveShadow = true; scene.add(pFront);
  // Left strip: x=-22 to x=-13, z=-8 to z=14
  const pLeft = new THREE.Mesh(new THREE.BoxGeometry(9, platH, 22), makeToon(C.platLight));
  pLeft.position.set(-17.5, platY, 3); pLeft.receiveShadow = true; scene.add(pLeft);
  // Right strip: x=13 to x=22, z=-8 to z=14
  const pRight = new THREE.Mesh(new THREE.BoxGeometry(9, platH, 22), makeToon(C.platLight));
  pRight.position.set(17.5, platY, 3); pRight.receiveShadow = true; scene.add(pRight);
  // Orange edge trim (outer edges)
  [[44.2,0.1,0.12, 0,0.62,20],[44.2,0.1,0.12, 0,0.62,-20],
   [0.12,0.1,40.2, -22,0.62,0],[0.12,0.1,40.2, 22,0.62,0]].forEach(p => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(p[0],p[1],p[2]), makeToon(C.orange));
    m.position.set(p[3],p[4],p[5]); scene.add(m);
  });

  // ── Central operator pit (9-desk swarm pit) ──
  const pitW = 26, pitD = 22;
  const pitCenterZ = 3; // pit center z position
  const pitDepth = 3.5;
  const pitFloorY = 0.6 - pitDepth; // = -2.9
  const pitF = new THREE.Mesh(new THREE.BoxGeometry(pitW, 0.5, pitD), makeToon(C.floorDark));
  pitF.position.set(0, pitFloorY, pitCenterZ); pitF.receiveShadow = true; scene.add(pitF);
  const wallH = pitDepth + 0.3;
  const wallCy = 0.6 - wallH/2;
  [[pitW,wallH,0.3, 0,wallCy,pitCenterZ+pitD/2+0.15],
   [pitW,wallH,0.3, 0,wallCy,pitCenterZ-pitD/2-0.15],
   [0.3,wallH,pitD+0.3, -pitW/2-0.15,wallCy,pitCenterZ],
   [0.3,wallH,pitD+0.3, pitW/2+0.15,wallCy,pitCenterZ]].forEach(p => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(p[0],p[1],p[2]), makeToon(C.platMid));
    m.position.set(p[3],p[4],p[5]); scene.add(m);
  });
  // Stairs (both sides)
  for (const side of [-1,1]) for (let s=0; s<5; s++) {
    const step = new THREE.Mesh(new THREE.BoxGeometry(2.5,0.55,1.0), makeToon(C.platMid));
    step.position.set(side*(pitW/2+1.5), 0.35-s*0.7, -3+s*1.1); scene.add(step);
  }
  // Pit railings
  rail(-pitW/2, pitCenterZ+pitD/2+0.3, pitW/2, pitCenterZ+pitD/2+0.3, 0.6);
  rail(-pitW/2, pitCenterZ-pitD/2-0.3, -pitW/2, pitCenterZ+pitD/2+0.3, 0.6);
  rail(pitW/2, pitCenterZ-pitD/2-0.3, pitW/2, pitCenterZ+pitD/2+0.3, 0.6);

  // ── Swarm desks: 3x3 grid in pit ──
  const evaDesks = []; // store positions for worker blob placement
  for (let row = 0; row < 3; row++) for (let col = 0; col < 3; col++) {
    const x = (col - 1) * 8;  // -8, 0, 8
    const z = pitCenterZ - 7 + row * 7; // -4, 3, 10
    const cg = new THREE.Group();
    cg.position.set(x, pitFloorY + 0.25, z);
    makeConsole(cg, { w: 3.5, screens: 3 });
    scene.add(cg);
    evaDesks.push({ x, y: pitFloorY + 1.5, z, idx: row * 3 + col });
    evaDeskPositions.push({ x, y: pitFloorY + 1.5, z, idx: row * 3 + col });
  }

  // ── Mid-level platform (wraps behind/around commander, above floor) ──
  // Left wing
  const midL = new THREE.Mesh(new THREE.BoxGeometry(10, 0.5, 20), makeToon(C.platMid));
  midL.position.set(-22, 1.8, -8); scene.add(midL);
  // Right wing
  const midR = new THREE.Mesh(new THREE.BoxGeometry(10, 0.5, 20), makeToon(C.platMid));
  midR.position.set(22, 1.8, -8); scene.add(midR);
  // Back section connecting the wings
  const midBack = new THREE.Mesh(new THREE.BoxGeometry(54, 0.5, 8), makeToon(C.platMid));
  midBack.position.set(0, 1.8, -20); scene.add(midBack);

  // Mid-level edge accents
  [[10.1,0.08,0.08, -22,2.08,-8+10],[10.1,0.08,0.08, 22,2.08,-8+10],
   [54.1,0.08,0.08, 0,2.08,-16]].forEach(p => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(p[0],p[1],p[2]), makeToon(C.orange));
    m.position.set(p[3],p[4],p[5]); scene.add(m);
  });

  // ── Mid-level desk rows (inward-facing on wings) ──
  for (const side of [-1, 1]) {
    for (let i = 0; i < 3; i++) {
      const z = -14 + i * 6;
      const cg = new THREE.Group();
      cg.position.set(side * 24, 2.1, z);
      cg.rotation.y = side * Math.PI / 2;
      makeConsole(cg, { w: 3.5, screens: 3 });
      scene.add(cg);
    }
  }

  // Back row desks (facing forward, on the back platform)
  for (let i = 0; i < 4; i++) {
    const x = (i - 1.5) * 7;
    const cg = new THREE.Group();
    cg.position.set(x, 2.1, -22);
    cg.rotation.y = Math.PI;
    makeConsole(cg, { w: 3.5, screens: 3 });
    scene.add(cg);
  }

  // ── Commander platform (elevated rear) ──
  const cmdG = new THREE.Group(); cmdG.position.set(0, 0, -12);
  // Multi-tier base
  cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(12, 4, 8), makeToon(C.platDark)).translateY(2.6));
  cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(11.5, 0.8, 7.5), makeToon(C.platMid)).translateY(4.8));
  cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(11.8, 0.2, 7.8), makeToon(C.platLight)).translateY(5.3));
  // Orange stripe
  cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(12.1, 0.18, 0.08), makeToon(C.orange)).translateY(5.4).translateZ(4.0));
  // Support struts
  for (const x of [-4.5, -1.5, 1.5, 4.5])
    cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(0.3, 4.8, 0.3), makeToon(C.platDark)).translateX(x).translateY(2.8).translateZ(4.2));

  // Commander desk (wide, with detailed controls)
  const deskG = new THREE.Group(); deskG.position.set(0, 5.5, 1.5);
  const deskTop = new THREE.Mesh(new THREE.BoxGeometry(7, 0.55, 2.8), makeToon(C.console));
  deskTop.castShadow = true; deskG.add(deskTop);
  deskG.add(new THREE.Mesh(new THREE.BoxGeometry(6.4, 0.06, 2.2), makeToon(C.screen)).translateY(0.31));
  deskG.add(new THREE.Mesh(new THREE.BoxGeometry(2.5, 0.04, 0.6), makeToon(0x303038)).translateY(0.31).translateZ(0.8));
  cmdG.add(deskG);

  // Commander monitors (dual wide)
  for (const x of [-1.6, 1.6]) {
    const mon = new THREE.Mesh(new THREE.BoxGeometry(2.6, 1.6, 0.05), makeToon(C.screen));
    mon.position.set(x, 7.0, -10+0.5); mon.rotation.x = -0.2; cmdG.add(mon);
    const bz = new THREE.Mesh(new THREE.BoxGeometry(2.75, 1.75, 0.04), makeToon(C.console));
    bz.position.set(x, 7.0, -10+0.53); bz.rotation.x = -0.2; cmdG.add(bz);
  }

  // Commander chair (high-back executive)
  cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.2, 1.5), makeToon(C.chair)).translateY(5.5).translateZ(-0.8));
  cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(1.6, 2.8, 0.22), makeToon(C.chair)).translateY(6.9).translateZ(-1.5));
  cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(1.3, 0.5, 0.18), makeToon(C.chair)).translateY(8.5).translateZ(-1.5));
  for (const x of [-0.8, 0.8]) {
    cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 1.3), makeToon(C.chair)).translateX(x).translateY(5.8).translateZ(-0.8));
    cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.55, 0.1), makeToon(C.chair)).translateX(x).translateY(5.65).translateZ(-0.1));
  }

  // Side seats (2 per side)
  for (const x of [-4.5, -3, 3, 4.5]) {
    cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.15, 1.1), makeToon(C.chair)).translateX(x).translateY(5.45).translateZ(-0.5));
    cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(1.1, 1.4, 0.12), makeToon(C.chair)).translateX(x).translateY(6.15).translateZ(-1.0));
  }
  // Side desks
  for (const x of [-3.75, 3.75]) {
    const sd = new THREE.Mesh(new THREE.BoxGeometry(3.0, 0.4, 1.5), makeToon(C.console));
    sd.position.set(x, 5.65, 1.5); sd.castShadow = true; cmdG.add(sd);
    const ss = new THREE.Mesh(new THREE.BoxGeometry(2.4, 1.2, 0.04), makeToon(C.screen));
    ss.position.set(x, 6.5, 0.7); ss.rotation.x = -0.15; cmdG.add(ss);
  }

  // Platform railing
  for (let x = -5.5; x <= 5.5; x += 1.2)
    cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(0.05, 1.0, 0.05), makeToon(C.railing)).translateX(x).translateY(5.8).translateZ(4.05));
  cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(11.5, 0.05, 0.05), makeToon(C.railing)).translateY(6.3).translateZ(4.05));
  cmdG.add(new THREE.Mesh(new THREE.BoxGeometry(11.5, 0.05, 0.05), makeToon(C.railing)).translateY(5.85).translateZ(4.05));

  cmdG.userData.agentId = 'clod';
  agentMeshes.clod = { group: cmdG };
  scene.add(cmdG);

  // ── Magi blob (blue-violet, at commander side console) ──
  const magiBlob = new THREE.Mesh(
    new THREE.SphereGeometry(0.5, 16, 12),
    new THREE.MeshBasicMaterial({ color: 0x8b5cf6, transparent: true, opacity: 0.9 })
  );
  magiBlob.position.set(-3.75, 7.0, -12.5); // left side console on commander platform
  scene.add(magiBlob);
  const magiGlow = new THREE.Mesh(
    new THREE.SphereGeometry(0.8, 16, 12),
    new THREE.MeshBasicMaterial({ color: 0x8b5cf6, transparent: true, opacity: 0.12 })
  );
  magiGlow.position.copy(magiBlob.position);
  scene.add(magiGlow);
  magiBlob.userData.agentId = 'magi';
  clickableObjects.push(magiBlob);
  agentMeshes.magi = { blob: magiBlob, glow: magiGlow };
  createLabel('MAGI', -3.75, 8.2, -12.5, '#8b5cf6');
  createLabel('2ND COMMAND', -3.75, 7.6, -12.5, '#8b5cf680');

  // ── Clod blob (orange, hovers at commander chair) ──
  const clodBlob = new THREE.Mesh(
    new THREE.SphereGeometry(0.6, 16, 12),
    new THREE.MeshBasicMaterial({ color: 0xf97316, transparent: true, opacity: 0.9 })
  );
  clodBlob.position.set(0, 7.2, -12.8); // above commander chair
  scene.add(clodBlob);
  // Glow halo
  const clodGlow = new THREE.Mesh(
    new THREE.SphereGeometry(0.9, 16, 12),
    new THREE.MeshBasicMaterial({ color: 0xf97316, transparent: true, opacity: 0.15 })
  );
  clodGlow.position.copy(clodBlob.position);
  scene.add(clodGlow);
  clodBlob.userData.agentId = 'clod';
  clickableObjects.push(clodBlob);
  agentMeshes.clod.blob = clodBlob;
  agentMeshes.clod.glow = clodGlow;

  // ── Semicircle of holographic displays ──
  // All screens same size (16x8 plane, 1024x512 canvas), arc R=30 from (0,10,-4)
  const arcR = 30, arcCx = 0, arcCy = 10, arcCz = -4;
  const arcScreens = [
    { key: 'main',   angle: 0,             label: 'SYSTEM STATUS' },
    { key: 'sideL',  angle: -38 * Math.PI/180, label: 'MEMORY SYSTEM' },
    { key: 'sideR',  angle:  38 * Math.PI/180, label: 'NODE DETAIL' },
    { key: 'outerL', angle: -72 * Math.PI/180, label: 'PROJECTS' },
    { key: 'outerR', angle:  72 * Math.PI/180, label: 'COMMS & SESSIONS' },
  ];
  arcScreens.forEach(s => {
    dashTextures[s.key] = createDashCanvas(1024, 512);
    const sx = arcCx + arcR * Math.sin(s.angle);
    const sz = arcCz + arcR * Math.cos(s.angle);
    const scr = new THREE.Mesh(
      new THREE.PlaneGeometry(16, 8),
      new THREE.MeshBasicMaterial({ map: dashTextures[s.key].tex, transparent: true, opacity: 0.88, side: THREE.DoubleSide })
    );
    scr.position.set(sx, arcCy, sz);
    scr.rotation.y = Math.PI + s.angle;
    scr.userData.screenKey = s.key;
    scr.userData.screenLabel = s.label;
    scene.add(scr);
    screenMeshes.push(scr);
    clickableObjects.push(scr);
    // Holographic border
    const border = new THREE.Mesh(new THREE.BoxGeometry(16.3, 8.3, 0.02), makeToon(C.screenGlow));
    border.material.transparent = true; border.material.opacity = 0.12;
    border.position.copy(scr.position);
    border.position.z -= 0.15 * Math.cos(s.angle);
    border.position.x -= 0.15 * Math.sin(s.angle);
    border.rotation.y = scr.rotation.y;
    scene.add(border);
  });

  // ── Cable runs ──
  for (let i = 0; i < 6; i++)
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.06, 30), makeToon(C.platDark)).translateX(-10+i*4).translateY(-0.25).translateZ(3));

  // ── Janny's cozy alcove (far back-right corner) ──
  const jG = new THREE.Group(); jG.position.set(23, 2.1, -22);

  jG.add(new THREE.Mesh(new THREE.CylinderGeometry(3.5, 3.8, 0.5, 12), makeToon(C.jCream)).translateY(0.25));
  jG.add(new THREE.Mesh(new THREE.CylinderGeometry(3.6, 3.6, 4.5, 12, 1, true, Math.PI*0.25, Math.PI*1.5), makeToon(C.jPink)).translateY(2.75));

  // Desk + laptop
  const jDesk = new THREE.Mesh(new THREE.CylinderGeometry(1.2, 1.0, 0.4, 8), makeToon(C.jWood));
  jDesk.position.set(0, 1.0, -1.0); jDesk.castShadow = true; jG.add(jDesk);
  jG.add(new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.05, 0.6), makeToon(0x606068)).translateY(1.25).translateZ(-1.0));
  const jLap = new THREE.Mesh(new THREE.BoxGeometry(0.85, 0.55, 0.03), makeToon(C.screen));
  jLap.position.set(0, 1.55, -1.25); jLap.rotation.x = -0.3; jG.add(jLap);

  // Stool
  jG.add(new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.35, 0.3, 8), makeToon(C.jLav)).translateY(0.65).translateZ(0.2));
  jG.add(new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 0.4, 6), makeToon(C.jWood)).translateY(0.3).translateZ(0.2));

  // Bookshelf + books
  jG.add(new THREE.Mesh(new THREE.BoxGeometry(2.0, 2.0, 0.3), makeToon(C.jWood)).translateX(-1.5).translateY(2.5).translateZ(-2.8));
  const bk = [C.jPink, C.jMint, C.jYellow, C.jLav, C.jPink, C.jMint];
  for (let i = 0; i < 6; i++)
    jG.add(new THREE.Mesh(new THREE.BoxGeometry(0.12+Math.random()*0.1, 0.5+Math.random()*0.3, 0.25), makeToon(bk[i])).translateX(-2.1+i*0.25).translateY(2.2).translateZ(-2.7));
  for (let i = 0; i < 5; i++)
    jG.add(new THREE.Mesh(new THREE.BoxGeometry(0.15, 0.45, 0.2), makeToon(bk[(i+2)%6])).translateX(-2.0+i*0.28).translateY(3.0).translateZ(-2.7));

  // Plant + pot
  jG.add(new THREE.Mesh(new THREE.SphereGeometry(0.4, 8, 6), makeToon(C.jMint)).translateX(1.8).translateY(1.2).translateZ(-1.8));
  jG.add(new THREE.Mesh(new THREE.CylinderGeometry(0.25, 0.2, 0.35, 6), makeToon(0xc89070)).translateX(1.8).translateY(0.7).translateZ(-1.8));

  // Decorations
  jG.add(new THREE.Mesh(new THREE.SphereGeometry(0.15, 6, 4), makeToon(C.jYellow)).translateX(1.5).translateY(3.8).translateZ(-2.5));
  jG.add(new THREE.Mesh(new THREE.SphereGeometry(0.2, 8, 6), makeToon(C.jYellow)).translateX(-0.5).translateY(4.0).translateZ(-3.0));

  // Status light
  const statusLight = new THREE.Mesh(new THREE.SphereGeometry(0.18, 8, 8),
    new THREE.MeshBasicMaterial({ color: C.green, transparent: true, opacity: 0.5 }));
  statusLight.position.set(0, 1.8, -1.0); jG.add(statusLight);
  jG.add(new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.3, 0.05), makeToon(C.green)).translateY(4.5).translateZ(-2.0));

  jG.userData.agentId = 'janny';
  scene.add(jG);

  // ── Janny blob (green, sits in corner when idle, zips around when active) ──
  const jannyBlob = new THREE.Mesh(
    new THREE.SphereGeometry(0.45, 16, 12),
    new THREE.MeshBasicMaterial({ color: 0x22c55e, transparent: true, opacity: 0.9 })
  );
  const jannyHome = new THREE.Vector3(23, 3.8, -22); // above stool in corner
  jannyBlob.position.copy(jannyHome);
  jannyBlob.userData.agentId = 'janny';
  clickableObjects.push(jannyBlob);
  scene.add(jannyBlob);
  const jannyGlow = new THREE.Mesh(
    new THREE.SphereGeometry(0.7, 16, 12),
    new THREE.MeshBasicMaterial({ color: 0x22c55e, transparent: true, opacity: 0.12 })
  );
  jannyGlow.position.copy(jannyHome);
  scene.add(jannyGlow);
  // Trail particles
  const jannyTrail = [];
  for (let i = 0; i < 8; i++) {
    const dot = new THREE.Mesh(
      new THREE.SphereGeometry(0.12 - i*0.012, 8, 6),
      new THREE.MeshBasicMaterial({ color: 0x22c55e, transparent: true, opacity: 0.4 - i*0.045 })
    );
    dot.visible = false;
    scene.add(dot);
    jannyTrail.push(dot);
  }
  // Waypoints: janitor patrol circuit around the entire platform perimeter
  const jannyWaypoints = [
    // Start from home corner (back-right), patrol clockwise
    new THREE.Vector3(20, 3.5, -20),   // back-right edge
    new THREE.Vector3(10, 3.5, -24),   // back center-right
    new THREE.Vector3(0, 3.5, -24),    // back center
    new THREE.Vector3(-10, 3.5, -24),  // back center-left
    new THREE.Vector3(-20, 3.5, -20),  // back-left corner
    new THREE.Vector3(-20, 3.5, -10),  // left edge back
    new THREE.Vector3(-20, 3.5, 0),    // left edge mid
    new THREE.Vector3(-20, 3.5, 10),   // left edge front
    // Cross the front, dip into the pit
    new THREE.Vector3(-10, 3.5, 16),   // front-left
    new THREE.Vector3(-8, 0, 10),      // down into pit left-back
    new THREE.Vector3(0, pitFloorY+1, 3),  // pit floor center
    new THREE.Vector3(8, 0, -2),       // pit right-front
    new THREE.Vector3(10, 3.5, 16),    // back up front-right
    new THREE.Vector3(20, 3.5, 10),    // right edge front
    new THREE.Vector3(20, 3.5, 0),     // right edge mid
    new THREE.Vector3(20, 3.5, -10),   // right edge back
    // Swing past the screens on the way back
    new THREE.Vector3(17, 8, 12),      // up to right screen
    new THREE.Vector3(0, 10, 18),      // center screen (high)
    new THREE.Vector3(-17, 8, 12),     // left screen
    // Pass by the commander area
    new THREE.Vector3(-4, 7.5, -12),   // near Magi
    new THREE.Vector3(0, 7.5, -12),    // near Clod
    new THREE.Vector3(4, 7.5, -12),    // past commander
    // Return home
    new THREE.Vector3(15, 3.5, -18),   // approach home
  ];
  let jannyWpIdx = 0, jannyActive = false, jannyLerpT = 0;
  let jannyFrom = jannyHome.clone(), jannyTo = jannyWaypoints[0].clone();
  let jannyTrailPositions = [];

  agentMeshes.janny = { group: jG, statusLight, blob: jannyBlob, glow: jannyGlow,
    trail: jannyTrail, waypoints: jannyWaypoints, home: jannyHome,
    get wpIdx() { return jannyWpIdx; }, set wpIdx(v) { jannyWpIdx = v; },
    get active() { return jannyActive; }, set active(v) { jannyActive = v; },
    get lerpT() { return jannyLerpT; }, set lerpT(v) { jannyLerpT = v; },
    get from() { return jannyFrom; }, set from(v) { jannyFrom = v; },
    get to() { return jannyTo; }, set to(v) { jannyTo = v; },
    trailPositions: jannyTrailPositions,
  };

  clickableObjects.push(cmdG, jG);

  // Labels
  createLabel('CLOD', 0, 10.5, -12, '#e87020');
  createLabel('COMMANDER', 0, 9.8, -12, '#e8702080');
  createLabel('JANNY', 23, 7.5, -22, '#40a060');
  createLabel('MEMORY', 23, 6.8, -22, '#40a06080');

  // Dashboard refresh
  // Dashboard screens updated by unified pollAll()
}
function createLabel(text, x, y, z, color) {
  const canvas = document.createElement('canvas');
  canvas.width = 256; canvas.height = 64;
  const ctx = canvas.getContext('2d');
  ctx.font = text.length > 10 ? '16px Inter, sans-serif' : 'bold 24px Inter, sans-serif';
  ctx.fillStyle = color;
  ctx.textAlign = 'center';
  ctx.fillText(text, 128, 40);
  const tex = new THREE.CanvasTexture(canvas);
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true });
  const sprite = new THREE.Sprite(mat);
  sprite.position.set(x, y, z);
  sprite.scale.set(4, 1, 1);
  scene.add(sprite);
}

function fetchAgents() {
  // Single unified poll — /stats includes agents, eva, comms, thinking
  function pollAll() {
    fetch('/stats').then(r => r.json()).then(d => {
      systemStats = d;
      agentData = d.agents || agentData;
      updateDashScreens();
      updateAgentVisuals();
      updateEvaViz();
      updateMiniStatus();
      if (selectedAgent) updateDetailPanel();
      // Process comms events
      (d.comms || []).forEach(evt => {
        const id = evt.from + '>' + evt.to + '@' + evt.ts;
        if (_seenCommsIds.has(id)) return;
        _seenCommsIds.add(id);
        spawnBeam(evt.from, evt.to, evt.msg);
      });
    });
  }
  pollAll();
  setInterval(pollAll, 3000);
}

// ── Comms beams (visual connections between agents) ──
let _seenCommsIds = new Set();

// Comms polling handled by unified pollAll()

function getAgentBlobPos(agentKey) {
  const map = {main:'clod', clod:'clod', magi:'magi', janny:'janny'};
  const key = map[agentKey] || agentKey;
  // Check eva units
  if (key === 'eva' || key === 'worker') {
    const running = Object.values(evaBlobs).filter(w => w.status === 'running');
    if (running.length) return running[0].blob.position.clone();
    return new THREE.Vector3(0, -1, 3);
  }
  const mesh = agentMeshes[key];
  if (mesh?.blob) return mesh.blob.position.clone();
  const fallback = {clod: [0,7.2,-12.8], magi: [-3.75,7,-12.5], janny: [23,3.8,-22]};
  const fb = fallback[key];
  return fb ? new THREE.Vector3(fb[0],fb[1],fb[2]) : new THREE.Vector3(0,5,0);
}

function spawnBeam(fromAgent, toAgent, msg) {
  const fromPos = getAgentBlobPos(fromAgent);
  const toPos = getAgentBlobPos(toAgent);

  // Color based on sender
  const colors = {main: 0xf97316, clod: 0xf97316, magi: 0x8b5cf6, janny: 0x22c55e};
  const color = colors[fromAgent] || 0x3b82f6;

  // Line beam
  const geom = new THREE.BufferGeometry().setFromPoints([fromPos, toPos]);
  const mat = new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.8, linewidth: 2 });
  const line = new THREE.Line(geom, mat);
  scene.add(line);

  // Traveling particle
  const particle = new THREE.Mesh(
    new THREE.SphereGeometry(0.25, 8, 6),
    new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 1.0 })
  );
  particle.position.copy(fromPos);
  scene.add(particle);

  // Glow around particle
  const particleGlow = new THREE.Mesh(
    new THREE.SphereGeometry(0.5, 8, 6),
    new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.3 })
  );
  particleGlow.position.copy(fromPos);
  scene.add(particleGlow);

  activeBeams.push({
    line, particle, particleGlow, fromPos, toPos,
    startTime: clock.getElapsedTime(),
    duration: 1.5, // seconds for particle to travel
    fadeDuration: 0.8, // seconds to fade after arrival
  });
}

function updateBeams(t) {
  for (let i = activeBeams.length - 1; i >= 0; i--) {
    const b = activeBeams[i];
    const elapsed = t - b.startTime;
    const travelT = Math.min(1, elapsed / b.duration);

    // Ease-in-out for particle travel
    const ease = travelT < 0.5
      ? 2 * travelT * travelT
      : 1 - Math.pow(-2 * travelT + 2, 2) / 2;

    // Move particle along path with slight arc
    b.particle.position.lerpVectors(b.fromPos, b.toPos, ease);
    b.particle.position.y += Math.sin(ease * Math.PI) * 2;
    b.particleGlow.position.copy(b.particle.position);

    // Pulse particle
    b.particle.scale.setScalar(1 + Math.sin(elapsed * 8) * 0.3);

    // After arrival, start fading
    if (elapsed > b.duration) {
      const fadeT = (elapsed - b.duration) / b.fadeDuration;
      const opacity = Math.max(0, 1 - fadeT);
      b.line.material.opacity = opacity * 0.5;
      b.particle.material.opacity = opacity;
      b.particleGlow.material.opacity = opacity * 0.3;

      // Remove when fully faded
      if (fadeT >= 1) {
        scene.remove(b.line); scene.remove(b.particle); scene.remove(b.particleGlow);
        b.line.geometry.dispose(); b.line.material.dispose();
        b.particle.geometry.dispose(); b.particle.material.dispose();
        b.particleGlow.geometry.dispose(); b.particleGlow.material.dispose();
        activeBeams.splice(i, 1);
      }
    } else {
      // Beam line pulses while particle travels
      b.line.material.opacity = 0.3 + Math.sin(elapsed * 6) * 0.2;
    }
  }
}

// ── Swarm worker blobs ──
function updateEvaViz() {
  const evaData = systemStats.eva || systemStats.swarm || {};
  const deployments = evaData.deployments || [];
  const activeDep = deployments[0];
  currentEvaData = activeDep || null;

  // Build desk→evas map from deployment
  const deskEvas = {}; // {deskIdx: [{evaIdx, status, label, runId}, ...]}
  const allEvaKeys = new Set();
  const orchestrator = activeDep?.orchestrator || 'clod';

  if (activeDep) {
    (activeDep.evas || []).forEach(e => {
      deskEvas[e.deskIdx] = deskEvas[e.deskIdx] || [];
      deskEvas[e.deskIdx].push(e);
      allEvaKeys.add(e.evaIdx);
    });
  }

  // Create/update blobs per eva (keyed by evaIdx)
  if (activeDep) {
    (activeDep.evas || []).forEach(e => {
      const key = e.evaIdx;
      const desk = evaDeskPositions[e.deskIdx];
      if (!desk) return;

      const statusColor = {running: 0x3b82f6, completed: 0x22c55e, failed: 0xef4444, timeout: 0xeab308};
      const color = statusColor[e.status] || 0x3b82f6;

      // Stack position: spread evas at same desk in a cluster
      const groupAtDesk = deskEvas[e.deskIdx] || [];
      const localIdx = groupAtDesk.indexOf(e);
      const count = groupAtDesk.length;

      if (!evaBlobs[key]) {
        // Size scales down with more evas per desk
        const radius = count <= 3 ? 0.3 : count <= 6 ? 0.22 : 0.16;

        const blob = new THREE.Mesh(
          new THREE.SphereGeometry(radius, 10, 6),
          new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.85 })
        );
        scene.add(blob);

        const glow = new THREE.Mesh(
          new THREE.SphereGeometry(radius * 1.6, 10, 6),
          new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.12 })
        );
        scene.add(glow);

        // Connection line to orchestrator (Clod or Magi)
        const orchKey = orchestrator === 'magi' ? 'magi' : 'clod';
        const orchPos = agentMeshes[orchKey]?.blob?.position || new THREE.Vector3(0, 7.2, -12.8);
        const lineGeom = new THREE.BufferGeometry().setFromPoints([desk, orchPos.clone()]);
        const lineMat = new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.25 });
        const line = new THREE.Line(lineGeom, lineMat);
        scene.add(line);

        evaBlobs[key] = { blob, glow, line, status: e.status, label: e.label,
                          deskIdx: e.deskIdx, orchestrator: orchKey };
      }

      // Update color on status change
      const eb = evaBlobs[key];
      if (eb.status !== e.status) {
        eb.blob.material.color.setHex(color);
        eb.glow.material.color.setHex(color);
        eb.line.material.color.setHex(color);
        eb.status = e.status;
        if (e.status === 'completed') {
          spawnBeam('eva', eb.orchestrator, e.label);
        }
      }
    });
  }

  // Remove blobs for evas no longer present
  for (const key of Object.keys(evaBlobs)) {
    if (!allEvaKeys.has(parseInt(key))) {
      const eb = evaBlobs[key];
      scene.remove(eb.blob); scene.remove(eb.glow); scene.remove(eb.line);
      eb.blob.geometry.dispose(); eb.blob.material.dispose();
      eb.glow.geometry.dispose(); eb.glow.material.dispose();
      eb.line.geometry.dispose(); eb.line.material.dispose();
      delete evaBlobs[key];
    }
  }
}

function animateEvaBlobs(t) {
  // Group evas by desk for cluster positioning
  const deskGroups = {};
  for (const [key, eb] of Object.entries(evaBlobs)) {
    deskGroups[eb.deskIdx] = deskGroups[eb.deskIdx] || [];
    deskGroups[eb.deskIdx].push({ key: parseInt(key), eb });
  }

  for (const [deskIdx, group] of Object.entries(deskGroups)) {
    const desk = evaDeskPositions[parseInt(deskIdx)];
    if (!desk) continue;
    const count = group.length;

    group.forEach(({ key, eb }, localIdx) => {
      // Arrange in circle around desk, stacked if many
      const layer = Math.floor(localIdx / 8);
      const posInLayer = localIdx % 8;
      const layerCount = Math.min(8, count - layer * 8);
      const angle = (posInLayer / layerCount) * Math.PI * 2 + layer * 0.3;
      const spread = count <= 1 ? 0 : count <= 4 ? 0.8 : count <= 8 ? 1.2 : 1.5;
      const ox = Math.cos(angle) * spread;
      const oz = Math.sin(angle) * spread;
      const oy = layer * 0.8;

      if (eb.status === 'running') {
        const bob = Math.sin(t * 2.5 + key * 0.7) * 0.12;
        eb.blob.position.set(desk.x + ox, desk.y + 0.5 + oy + bob, desk.z + oz);
        eb.glow.position.copy(eb.blob.position);
        eb.blob.scale.setScalar(1 + Math.sin(t * 3 + key) * 0.06);
        eb.glow.material.opacity = 0.1 + Math.sin(t * 2 + key * 0.5) * 0.05;
        eb.line.material.opacity = 0.15 + Math.sin(t * 1.5) * 0.08;
      } else {
        eb.blob.position.set(desk.x + ox, desk.y + 0.5 + oy, desk.z + oz);
        eb.glow.position.copy(eb.blob.position);
        eb.blob.scale.setScalar(1);
        eb.glow.material.opacity = eb.status === 'completed' ? 0.15 : 0.08;
        eb.line.material.opacity = eb.status === 'completed' ? 0.2 : 0.08;
      }

      // Update connection line to track orchestrator position
      const orchPos = agentMeshes[eb.orchestrator]?.blob?.position;
      if (orchPos) {
        const positions = eb.line.geometry.attributes.position.array;
        positions[0] = eb.blob.position.x; positions[1] = eb.blob.position.y; positions[2] = eb.blob.position.z;
        positions[3] = orchPos.x; positions[4] = orchPos.y; positions[5] = orchPos.z;
        eb.line.geometry.attributes.position.needsUpdate = true;
      }
    });
  }
}

function updateMiniStatus() {
  const mini = document.getElementById('agent-mini');
  // Deduplicate by base name
  const seen = new Set();
  let h = '';
  agentData.forEach(a => {
    const base = a.name;
    if (seen.has(base)) return;
    seen.add(base);
    const anyActive = agentData.filter(x => x.name === base).some(x => x.status === 'active');
    const statusColor = anyActive ? '#22c55e' : '#333';
    const dotGlow = anyActive ? 'box-shadow:0 0 6px '+a.color+';' : '';
    h += '<div onclick="openAgentDetail(\\''+a.id.split('-')[0]+'\\');" style="';
    h += 'padding:6px 14px;background:rgba(7,7,13,0.85);backdrop-filter:blur(8px);';
    h += 'border:1px solid rgba(255,255,255,0.06);border-radius:6px;cursor:pointer;';
    h += 'display:flex;align-items:center;gap:8px;transition:border-color 0.2s;';
    h += '" onmouseover="this.style.borderColor=\\''+a.color+'40\\'" onmouseout="this.style.borderColor=\\'rgba(255,255,255,0.06)\\'">';
    h += '<div style="width:6px;height:6px;border-radius:50%;background:'+statusColor+';'+dotGlow+'"></div>';
    h += '<span style="font-size:12px;color:'+a.color+';font-weight:500;">'+base+'</span>';
    h += '</div>';
  });
  mini.innerHTML = h;
}

function updateAgentVisuals() {
  const janny = agentData.find(a => a.name === 'Janny');
  const jm = agentMeshes.janny;
  if (janny && jm) {
    const isActive = agentData.filter(a => a.name === 'Janny').some(a => a.status === 'active');
    // Transition: became active
    if (isActive && !jm.active) {
      jm.active = true;
      jm._activeStarted = Date.now();
      jm.wpIdx = 0;
      jm.lerpT = 0;
      jm.from = jm.blob.position.clone();
      jm.to = jm.waypoints[0].clone();
      jm.trail.forEach(d => d.visible = true);
    }
    // Transition: became idle — but keep animating for at least 30s
    const minAnimMs = 30000;
    const animElapsed = jm._activeStarted ? Date.now() - jm._activeStarted : Infinity;
    if (!isActive && jm.active && animElapsed > minAnimMs) {
      jm.active = false;
      jm._activeStarted = null;
      jm.from = jm.blob.position.clone();
      jm.to = jm.home.clone();
      jm.lerpT = 0;
    }
    if (jm.statusLight) {
      const showActive = isActive || jm.active;
      jm.statusLight.material.opacity = showActive ? 1.0 : 0.3;
      jm.statusLight.material.color.setHex(showActive ? 0x22c55e : 0x40a060);
    }
  }
  buildHudOverlays();
}

// Agent world positions for HUD projection
const agentWorldPos = {
  clod: { x: 0, y: 12, z: -12 },
  magi: { x: -3.75, y: 9, z: -12.5 },
  janny: { x: 23, y: 8.5, z: -22 },
};
let hudElements = {};

function buildHudOverlays() {
  const container = document.getElementById('agent-overlays');
  // Only rebuild if agent count changed
  const seen = new Set();
  agentData.forEach(a => seen.add(a.name));
  const names = [...seen];

  names.forEach(name => {
    const key = name.toLowerCase();
    if (!hudElements[key]) {
      const div = document.createElement('div');
      div.className = 'agent-hud';
      div.innerHTML = `
        <span class="hud-time"></span>
        <span class="hud-text"></span>
      `;
      container.appendChild(div);
      hudElements[key] = div;
    }
  });
}

function formatDuration(ms) {
  const s = Math.floor(ms / 1000);
  if (s < 60) return s + 's';
  const m = Math.floor(s / 60);
  if (m < 60) return m + 'm ' + (s % 60) + 's';
  const h = Math.floor(m / 60);
  return h + 'h ' + (m % 60) + 'm';
}

function updateHudOverlays() {
  const now = Date.now();

  const thinking = systemStats.thinking || {};

  // Clod HUD — thinking timer or uptime
  if (hudElements.clod) {
    const clod = agentData.find(a => a.id === 'clod');
    const el = hudElements.clod;
    const timeEl = el.querySelector('.hud-time');
    const textEl = el.querySelector('.hud-text');

    if (thinking.main?.active) {
      timeEl.textContent = formatDuration(now - thinking.main.sinceMs);
      const isCompacting = thinking.main.state === 'compacting';
      timeEl.style.color = isCompacting ? '#ef4444' : '#f59e0b';
      textEl.textContent = isCompacting ? 'COMPACTING' : 'THINKING';
      textEl.style.color = isCompacting ? '#ef4444' : '#f59e0b';
    } else if (clod?.startedAt) {
      timeEl.textContent = formatDuration(now - clod.startedAt);
      timeEl.style.color = '#f97316';
      textEl.textContent = 'UPTIME';
      textEl.style.color = '#f9731688';
    }
  }

  // Magi HUD — thinking timer or standby
  if (hudElements.magi) {
    const el = hudElements.magi;
    const timeEl = el.querySelector('.hud-time');
    const textEl = el.querySelector('.hud-text');

    if (thinking.magi?.active) {
      timeEl.textContent = formatDuration(now - thinking.magi.sinceMs);
      const isCompacting = thinking.magi.state === 'compacting';
      timeEl.style.color = isCompacting ? '#ef4444' : '#c084fc';
      textEl.textContent = isCompacting ? 'COMPACTING' : 'THINKING';
      textEl.style.color = isCompacting ? '#ef4444' : '#c084fc';
    } else {
      timeEl.textContent = '';
      textEl.textContent = 'STANDBY';
      textEl.style.color = '#444';
    }
  }

  // Janny HUD
  if (hudElements.janny) {
    const jannys = agentData.filter(a => a.name === 'Janny');
    const active = jannys.find(a => a.status === 'active');
    const el = hudElements.janny;
    const timeEl = el.querySelector('.hud-time');
    const textEl = el.querySelector('.hud-text');

    if (active) {
      const elapsed = active.runStartMs ? now - active.runStartMs : 0;
      timeEl.textContent = formatDuration(elapsed);
      timeEl.style.color = '#22c55e';
      textEl.textContent = 'RUNNING';
      textEl.style.color = '#22c55e88';
    } else {
      const nextRuns = jannys.map(j => j.nextRun).filter(Boolean).sort();
      if (nextRuns.length && nextRuns[0] > now) {
        timeEl.textContent = formatDuration(nextRuns[0] - now);
        timeEl.style.color = '#555';
        textEl.textContent = 'NEXT';
        textEl.style.color = '#444';
      } else {
        timeEl.textContent = '';
        textEl.textContent = 'IDLE';
        textEl.style.color = '#333';
      }
    }
  }
}

function projectHuds() {
  if (!camera || !renderer) return;
  const canvas = renderer.domElement;
  const rect = canvas.getBoundingClientRect();

  for (const [key, div] of Object.entries(hudElements)) {
    const wp = agentWorldPos[key];
    if (!wp) continue;
    const v = new THREE.Vector3(wp.x, wp.y, wp.z);
    v.project(camera);

    // Check if behind camera
    if (v.z > 1) { div.style.opacity = '0'; continue; }
    div.style.opacity = '1';

    const x = (v.x * 0.5 + 0.5) * rect.width;
    const y = (-v.y * 0.5 + 0.5) * rect.height;
    div.style.left = x + 'px';
    div.style.top = y + 'px';
  }
}

function animate() {
  requestAnimationFrame(animate);
  const dt = clock.getDelta();
  const t = clock.elapsedTime;

  const thinkState = systemStats.thinking || {};

  // ── Clod blob: gentle hover bob, faster pulse when thinking ──
  const cb = agentMeshes.clod;
  if (cb?.blob) {
    const cThink = !!thinkState.main?.active;
    const cCompact = cThink && thinkState.main?.state === 'compacting';
    const cSpeed = cThink ? (cCompact ? 4.0 : 3.0) : 1.2;
    const cAmp = cThink ? 0.3 : 0.15;
    cb.blob.position.y = 7.2 + Math.sin(t * cSpeed) * cAmp;
    cb.glow.position.y = cb.blob.position.y;
    cb.glow.material.opacity = cThink ? 0.25 + Math.sin(t * 4) * 0.1 : 0.12 + Math.sin(t * 2) * 0.04;
    cb.blob.scale.setScalar(1 + Math.sin(t * (cThink ? 4 : 1.8)) * (cThink ? 0.12 : 0.05));
    const cColor = cCompact ? 0xef4444 : (cThink ? 0xfbbf24 : 0xf97316);
    cb.blob.material.color.setHex(cColor);
    cb.glow.material.color.setHex(cColor);
  }

  // ── Magi blob: hover bob, faster pulse when thinking ──
  const mb = agentMeshes.magi;
  if (mb?.blob) {
    const mThink = !!thinkState.magi?.active;
    const mCompact = mThink && thinkState.magi?.state === 'compacting';
    const mSpeed = mThink ? (mCompact ? 4.2 : 3.2) : 1.4;
    const mAmp = mThink ? 0.3 : 0.15;
    mb.blob.position.y = 7.0 + Math.sin(t * mSpeed + 1.5) * mAmp;
    mb.glow.position.y = mb.blob.position.y;
    mb.glow.material.opacity = mThink ? 0.25 + Math.sin(t * 4.5) * 0.1 : 0.12 + Math.sin(t * 2.2 + 1) * 0.04;
    mb.blob.scale.setScalar(1 + Math.sin(t * (mThink ? 4.5 : 2.0) + 0.8) * (mThink ? 0.12 : 0.05));
    const mColor = mCompact ? 0xef4444 : (mThink ? 0xc084fc : 0x8b5cf6);
    mb.blob.material.color.setHex(mColor);
    mb.glow.material.color.setHex(mColor);
  }

  // ── Janny blob: zip between waypoints when active, drift home when idle ──
  const jm = agentMeshes.janny;
  if (jm?.blob) {
    const speed = jm.active ? 0.8 : 0.4; // lerp speed — zippy janitor patrol
    jm.lerpT = Math.min(1, jm.lerpT + speed * Math.min(dt, 0.05));

    // Smooth ease-in-out
    const ease = jm.lerpT < 0.5
      ? 2 * jm.lerpT * jm.lerpT
      : 1 - Math.pow(-2 * jm.lerpT + 2, 2) / 2;

    jm.blob.position.lerpVectors(jm.from, jm.to, ease);
    // Add a slight arc (bouncy zip between waypoints)
    jm.blob.position.y += Math.sin(ease * Math.PI) * 1.2;
    jm.glow.position.copy(jm.blob.position);

    // Pulse when active
    if (jm.active) {
      jm.blob.material.opacity = 0.85 + Math.sin(t * 4) * 0.15;
      jm.glow.material.opacity = 0.15 + Math.sin(t * 3) * 0.08;
      jm.blob.scale.setScalar(1 + Math.sin(t * 3) * 0.1);
    } else {
      jm.blob.material.opacity = 0.7;
      jm.glow.material.opacity = 0.08;
      jm.blob.scale.setScalar(1);
    }

    // Reached destination — pick next waypoint
    if (jm.lerpT >= 1) {
      if (jm.active) {
        jm.from = jm.to.clone();
        jm.wpIdx = (jm.wpIdx + 1) % jm.waypoints.length;
        jm.to = jm.waypoints[jm.wpIdx].clone();
        jm.lerpT = 0;
      } else {
        // Arrived home, hide trail
        jm.trail.forEach(d => d.visible = false);
      }
    }

    // Update trail (store history, position trail dots along path)
    if (!jm._trailHistory) jm._trailHistory = [];
    jm._trailHistory.unshift(jm.blob.position.clone());
    if (jm._trailHistory.length > 40) jm._trailHistory.length = 40;
    jm.trail.forEach((dot, i) => {
      const hi = (i + 1) * 4; // sample every 4 frames back
      if (hi < jm._trailHistory.length) {
        dot.position.copy(jm._trailHistory[hi]);
        dot.visible = jm.active;
      }
    });

    // Status light pulse
    if (jm.statusLight && jm.active) {
      jm.statusLight.material.opacity = 0.7 + Math.sin(t * 3) * 0.3;
    }
  }

  // ── Message beams ──
  updateBeams(t);

  // ── Swarm worker blobs ──
  animateEvaBlobs(t);

  // ── HUD overlays ──
  projectHuds();
  if (!window._lastHudUpdate || t - window._lastHudUpdate > 2) {
    window._lastHudUpdate = t;
    updateHudOverlays();
  }

  // Update Janny HUD position to follow blob
  if (jm?.blob && agentWorldPos.janny) {
    agentWorldPos.janny.x = jm.blob.position.x;
    agentWorldPos.janny.y = jm.blob.position.y + 1.5;
    agentWorldPos.janny.z = jm.blob.position.z;
  }

  controls.update();
  effect.render(scene, camera);
}
</script>
"""

# ── Assemble final HTML ──
HTML = SHELL_HTML.replace("GRAPH_HTML_PLACEHOLDER", GRAPH_HTML).replace("BRIDGE_HTML_PLACEHOLDER", BRIDGE_HTML)

# ── Server ────────────────────────────────────────────────────────────────────

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self._respond(200, "text/html", HTML.encode())
        elif self.path == "/data":
            self._respond(200, "application/json", json.dumps(get_graph_data()).encode())
        elif self.path == "/agents":
            self._respond(200, "application/json", json.dumps(get_agent_data()).encode())
        elif self.path == "/stats":
            self._respond(200, "application/json", json.dumps(get_system_stats()).encode())
        elif self.path.startswith("/history"):
            params = {}
            if "?" in self.path:
                for p in self.path.split("?")[1].split("&"):
                    k, _, v = p.partition("=")
                    params[k] = v
            data = get_session_history(params.get("agent"), int(params.get("limit", "40")))
            self._respond(200, "application/json", json.dumps(data).encode())
        elif self.path.startswith("/logs"):
            params = {}
            if "?" in self.path:
                for p in self.path.split("?")[1].split("&"):
                    k, _, v = p.partition("=")
                    params[k] = v
            if params.get("download"):
                data = get_agent_logs(params.get("id"), int(params.get("limit", "500")))
                body = json.dumps(data, indent=2).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Disposition",
                                 f'attachment; filename="agent-logs-{int(time.time())}.json"')
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)
            else:
                data = get_agent_logs(params.get("id"), int(params.get("limit", "20")))
                self._respond(200, "application/json", json.dumps(data).encode())
        elif self.path == "/agent-state":
            self._respond(200, "application/json", json.dumps({"agents": get_agent_states()}).encode())
        elif self.path == "/eva-state":
            self._respond(200, "application/json", json.dumps(get_eva_state()).encode())
        elif self.path == "/comms":
            self._respond(200, "application/json", json.dumps({"events": get_comms_events()}).encode())
        elif self.path == "/stream":
            self._stream_sse()
        else:
            self._respond(404, "text/plain", b"not found")

    def do_POST(self):
        if self.path == "/agent-state":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length)) if length else {}
            set_agent_states(body.get("agents", {}))
            self._respond(200, "application/json", b'{"ok":true}')
        elif self.path == "/eva-state":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length)) if length else {}
            set_eva_state(body)
            self._respond(200, "application/json", b'{"ok":true}')
        elif self.path == "/comms":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length)) if length else {}
            post_comms_event(body.get("from", "?"), body.get("to", "?"), body.get("msg", ""))
            self._respond(200, "application/json", b'{"ok":true}')
        else:
            self._respond(404, "text/plain", b"not found")

    def _respond(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _stream_sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        last = db_mtime()
        try:
            while True:
                time.sleep(2)
                cur = db_mtime()
                if cur != last:
                    last = cur
                    payload = json.dumps(get_graph_data())
                    self.wfile.write(f"event: update\ndata: {payload}\n\n".encode())
                    self.wfile.flush()
                else:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    import socketserver
    class ThreadedServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
    server = ThreadedServer(("127.0.0.1", PORT), Handler)
    print(f"Command bridge: http://localhost:{PORT}")
    server.serve_forever()
