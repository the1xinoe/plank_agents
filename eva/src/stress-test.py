#!/usr/bin/env python3
"""Stress test: 100 evas, all in-process (no subprocess overhead).
Deploy over 10s, hold 5s, complete over 10s, hold 3s, cleanup."""
import json, os, time, random, urllib.request

STATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state")
VIZ_URL = "http://localhost:8787/eva-state"
DEP = "viz-test"

def push_viz(data):
    try:
        payload = json.dumps({"deployments": [data] if data["status"] in ("active","synthesis") else []}).encode()
        req = urllib.request.Request(VIZ_URL, data=payload, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        pass  # non-fatal

def save_and_push(data):
    with open(os.path.join(STATE_DIR, f"{DEP}.json"), "w") as f:
        json.dump(data, f)
    push_viz(data)

# Create deployment
data = {
    "deploymentId": DEP, "task": "100 eva stress test", "status": "active",
    "startedAt": int(time.time() * 1000), "completedAt": None,
    "orchestrator": "clod", "evas": [], "synthesis": None,
}

# Phase 1: Deploy 100 evas over 10s (10 per second)
print("Phase 1: Deploying 100 evas over 10s...")
for batch in range(10):
    for i in range(10):
        idx = batch * 10 + i
        data["evas"].append({
            "runId": f"e{idx}", "sessionKey": None, "label": f"eva-{idx:03d}",
            "task": f"Ack task {idx}", "agentId": "main", "model": "claude-sonnet-4-6",
            "deskIdx": idx % 9, "evaIdx": idx, "status": "running",
            "startedAt": int(time.time() * 1000), "completedAt": None, "result": None,
        })
    save_and_push(data)
    print(f"  Deployed {(batch+1)*10}/100")
    time.sleep(1)

# Phase 2: Hold
print("Phase 2: All deployed. Holding 5s...")
time.sleep(5)

# Phase 3: Complete in random order over 10s
print("Phase 3: Completing evas over 10s...")
order = list(range(100))
random.shuffle(order)
for j, idx in enumerate(order):
    e = data["evas"][idx]
    e["status"] = "completed" if random.random() > 0.05 else "failed"
    e["completedAt"] = int(time.time() * 1000)
    e["result"] = f"Ack from eva-{idx:03d}"
    # Push every 5 completions for smooth viz updates
    if (j + 1) % 5 == 0:
        save_and_push(data)
    if (j + 1) % 25 == 0:
        print(f"  Completed {j+1}/100")
    time.sleep(0.1)

data["status"] = "synthesis"
save_and_push(data)
print("\nAll done! Holding 5s for viewing...")
time.sleep(5)

# Cleanup
data["status"] = "archived"
data["completedAt"] = int(time.time() * 1000)
with open(os.path.join(STATE_DIR, f"{DEP}.json"), "w") as f:
    json.dump(data, f)
# Move to archive
archive = os.path.join(STATE_DIR, "archive")
os.makedirs(archive, exist_ok=True)
os.rename(os.path.join(STATE_DIR, f"{DEP}.json"), os.path.join(archive, f"{DEP}.json"))
push_viz(data)
print("Cleaned up.")
