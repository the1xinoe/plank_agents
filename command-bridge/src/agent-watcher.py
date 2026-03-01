#!/usr/bin/env python3
"""Watch agent session JSONL files for writes, push state to viz server.

Monitors mtime of session files every 1s. When a file is being actively written
(mtime changed in last 3s), marks the agent as "thinking". Also detects compaction
by looking for compaction summary entries in recent writes.

Pushes state to http://localhost:8787/agent-state via POST.
"""
import json, os, time, urllib.request, glob, sys

AGENTS_DIR = os.path.expanduser("~/.openclaw/agents")
VIZ_URL = "http://localhost:8787/agent-state"
POLL_INTERVAL = 1.0  # seconds
THINKING_WINDOW = 5  # seconds since last write = thinking
COMPACTING_WINDOW = 10  # if we see compaction marker within this window

def get_session_files():
    """Find the most recently modified session JSONL for each agent."""
    files = {}
    for agent_dir in glob.glob(f"{AGENTS_DIR}/*/"):
        agent_id = os.path.basename(agent_dir.rstrip("/"))
        sessions_dir = os.path.join(agent_dir, "sessions")
        if not os.path.isdir(sessions_dir):
            continue
        # Find the most recently modified JSONL file
        best_file = None
        best_mtime = 0
        for jsonl in glob.glob(os.path.join(sessions_dir, "*.jsonl")):
            try:
                mt = os.path.getmtime(jsonl)
                if mt > best_mtime:
                    best_mtime = mt
                    best_file = jsonl
            except FileNotFoundError:
                continue
        if best_file:
            files[agent_id] = best_file
    return files

def check_compaction(filepath, since_ts):
    """Check if recent lines contain compaction markers."""
    try:
        # Read last 4KB for efficiency
        with open(filepath, "rb") as f:
            f.seek(max(0, f.tell() - 4096), 2)
            tail = f.read().decode("utf-8", errors="ignore")
        for line in tail.strip().split("\n")[-5:]:
            try:
                entry = json.loads(line)
                ts = entry.get("timestamp", "")
                if "compact" in json.dumps(entry).lower():
                    return True
                # Check for summary type entries
                if entry.get("type") == "summary":
                    return True
            except json.JSONDecodeError:
                continue
    except FileNotFoundError:
        pass
    return False

def push_state(states):
    """POST agent states to viz server."""
    try:
        data = json.dumps({"agents": states}).encode()
        req = urllib.request.Request(VIZ_URL, data=data,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2)
    except Exception:
        pass  # viz server might be down, that's ok

def main():
    print(f"Agent watcher started, monitoring {AGENTS_DIR}")
    last_mtimes = {}
    last_states = {}

    while True:
        files = get_session_files()
        now = time.time()
        states = {}

        for agent_id, filepath in files.items():
            try:
                mtime = os.path.getmtime(filepath)
            except FileNotFoundError:
                continue

            age = now - mtime
            prev_mtime = last_mtimes.get(agent_id, 0)
            file_changed = mtime != prev_mtime
            last_mtimes[agent_id] = mtime

            if age < THINKING_WINDOW:
                # Check for compaction
                if check_compaction(filepath, now - COMPACTING_WINDOW):
                    states[agent_id] = {"state": "compacting", "sinceMs": int(mtime * 1000)}
                else:
                    states[agent_id] = {"state": "thinking", "sinceMs": int(mtime * 1000)}
            else:
                states[agent_id] = {"state": "idle"}

        # Only push if state changed
        if states != last_states:
            push_state(states)
            for aid, s in states.items():
                prev = last_states.get(aid, {}).get("state", "idle")
                curr = s["state"]
                if prev != curr:
                    print(f"  {aid}: {prev} → {curr}")
            last_states = dict(states)

        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main()
