#!/usr/bin/env python3
"""Eva deployment tracker — manage parallel eva units for orchestrated tasks.

Usage:
  tracker.py create <deploymentId> <task>
  tracker.py add <deploymentId> --runId <id> --label <label> --task <task> [--agentId <id>] [--model <model>] [--sessionKey <key>]
  tracker.py complete <deploymentId> <runId> [--result <text>] [--status completed|failed|timeout]
  tracker.py status [deploymentId]
  tracker.py cleanup <deploymentId>
  tracker.py active                        # list all active deployments
  tracker.py desk-map [deploymentId]       # show eva→desk assignments

Evas are grouped across 9 desks (0-8). Up to 100 evas per deployment.
State stored in tools/eva/state/<deploymentId>.json
Pushes to viz server at http://localhost:8787/eva-state
"""
import json, os, sys, time, urllib.request

STATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state")
VIZ_URL = "http://localhost:8787/eva-state"

os.makedirs(STATE_DIR, exist_ok=True)


def _path(dep_id):
    return os.path.join(STATE_DIR, f"{dep_id}.json")


def _load(dep_id):
    p = _path(dep_id)
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return json.load(f)


def _save(dep_id, data):
    with open(_path(dep_id), "w") as f:
        json.dump(data, f, indent=2)
    _push_viz()


def _push_viz():
    """Push current eva state to viz server."""
    try:
        deployments = []
        for fname in os.listdir(STATE_DIR):
            if not fname.endswith(".json"):
                continue
            with open(os.path.join(STATE_DIR, fname)) as f:
                s = json.load(f)
            if s.get("status") in ("active", "synthesis"):
                deployments.append(s)
        data = json.dumps({"deployments": deployments}).encode()
        req = urllib.request.Request(VIZ_URL, data=data,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2)
    except Exception:
        pass


def create(dep_id, task):
    if _load(dep_id):
        print(f"Deployment '{dep_id}' already exists. Use cleanup first.")
        return
    data = {
        "deploymentId": dep_id,
        "task": task,
        "status": "active",
        "startedAt": int(time.time() * 1000),
        "completedAt": None,
        "orchestrator": None,  # "clod" or "magi"
        "evas": [],
        "synthesis": None,
    }
    _save(dep_id, data)
    print(f"Eva deployment '{dep_id}' created: {task}")


def add_eva(dep_id, run_id, label, task, agent_id="main", model="claude-sonnet-4-6",
            session_key=None, orchestrator=None):
    data = _load(dep_id)
    if not data:
        print(f"Deployment '{dep_id}' not found.")
        return
    if len(data["evas"]) >= 100:
        print("Maximum 100 evas per deployment.")
        return
    # Assign desk: distribute evenly across 9 desks
    desk_idx = len(data["evas"]) % 9
    eva = {
        "runId": run_id,
        "sessionKey": session_key,
        "label": label,
        "task": task,
        "agentId": agent_id,
        "model": model,
        "deskIdx": desk_idx,
        "evaIdx": len(data["evas"]),  # global index 0-99
        "status": "running",
        "startedAt": int(time.time() * 1000),
        "completedAt": None,
        "result": None,
    }
    data["evas"].append(eva)
    if orchestrator and not data["orchestrator"]:
        data["orchestrator"] = orchestrator
    _save(dep_id, data)
    print(f"Eva '{label}' deployed (#{eva['evaIdx']}, desk {desk_idx})")


def complete_eva(dep_id, run_id, result="", status="completed"):
    data = _load(dep_id)
    if not data:
        print(f"Deployment '{dep_id}' not found.")
        return
    for e in data["evas"]:
        if e["runId"] == run_id:
            e["status"] = status
            e["completedAt"] = int(time.time() * 1000)
            e["result"] = result[:500] if result else None
            break
    else:
        print(f"Eva '{run_id}' not found in deployment '{dep_id}'.")
        return
    all_done = all(e["status"] in ("completed", "failed", "timeout") for e in data["evas"])
    if all_done and data["evas"]:
        data["status"] = "synthesis"
    _save(dep_id, data)
    print(f"Eva '{run_id}' marked as {status}")


def show_status(dep_id=None):
    if dep_id:
        data = _load(dep_id)
        if not data:
            print(f"Deployment '{dep_id}' not found.")
            return
        _print_deployment(data)
    else:
        for fname in sorted(os.listdir(STATE_DIR)):
            if fname.endswith(".json"):
                with open(os.path.join(STATE_DIR, fname)) as f:
                    s = json.load(f)
                _print_deployment(s)
                print()


def _print_deployment(data):
    elapsed = (time.time() * 1000 - data["startedAt"]) / 1000
    done = sum(1 for e in data["evas"] if e["status"] != "running")
    total = len(data["evas"])
    orch = data.get("orchestrator", "?")
    print(f"═══ {data['deploymentId']} ({data['status']}) | orchestrator: {orch} ═══")
    print(f"  Task: {data['task']}")
    print(f"  Evas: {done}/{total} complete | Elapsed: {elapsed:.0f}s")
    # Group by desk
    desks = {}
    for e in data["evas"]:
        desks.setdefault(e["deskIdx"], []).append(e)
    for desk_idx in sorted(desks.keys()):
        evas = desks[desk_idx]
        print(f"  ┌─ Desk {desk_idx} ({len(evas)} eva{'s' if len(evas)>1 else ''}):")
        for e in evas:
            icon = {"running": "🔵", "completed": "🟢", "failed": "🔴", "timeout": "🟡"}.get(e["status"], "⚪")
            dur = ""
            if e["completedAt"]:
                dur = f" ({(e['completedAt'] - e['startedAt'])/1000:.0f}s)"
            print(f"  │ {icon} #{e['evaIdx']:02d} [{e['label']}] {e['status']}{dur}")
            if e.get("result"):
                print(f"  │      → {e['result'][:80]}")
        print(f"  └─")


def cleanup(dep_id):
    data = _load(dep_id)
    if not data:
        print(f"Deployment '{dep_id}' not found.")
        return
    data["status"] = "archived"
    data["completedAt"] = int(time.time() * 1000)
    _save(dep_id, data)
    archive_dir = os.path.join(STATE_DIR, "archive")
    os.makedirs(archive_dir, exist_ok=True)
    os.rename(_path(dep_id), os.path.join(archive_dir, f"{dep_id}.json"))
    _push_viz()
    print(f"Deployment '{dep_id}' archived.")


def desk_map(dep_id=None):
    files = [f"{dep_id}.json"] if dep_id else os.listdir(STATE_DIR)
    for fname in files:
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(STATE_DIR, fname)
        if not os.path.exists(fpath):
            continue
        with open(fpath) as f:
            s = json.load(f)
        if s.get("status") not in ("active", "synthesis"):
            continue
        print(f"═══ {s['deploymentId']} desk assignments ═══")
        desks = {}
        for e in s["evas"]:
            desks.setdefault(e["deskIdx"], []).append(e)
        for desk_idx in sorted(desks.keys()):
            evas = desks[desk_idx]
            icons = [{"running":"🔵","completed":"🟢","failed":"🔴","timeout":"🟡"}.get(e["status"],"⚪") for e in evas]
            print(f"  Desk {desk_idx}: {''.join(icons)} ({len(evas)} evas)")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(0)

    cmd = args[0]

    if cmd == "create" and len(args) >= 3:
        create(args[1], " ".join(args[2:]))

    elif cmd == "add" and len(args) >= 2:
        dep_id = args[1]
        kwargs = {}
        i = 2
        while i < len(args):
            if args[i].startswith("--") and i + 1 < len(args):
                key = args[i][2:].replace("-", "_")
                kwargs[key] = args[i + 1]
                i += 2
            else:
                i += 1
        if "runId" not in kwargs and "run_id" not in kwargs:
            print("Missing --runId")
            sys.exit(1)
        add_eva(dep_id,
                kwargs.get("runId", kwargs.get("run_id")),
                kwargs.get("label", "eva"),
                kwargs.get("task", ""),
                kwargs.get("agentId", kwargs.get("agent_id", "main")),
                kwargs.get("model", "claude-sonnet-4-6"),
                kwargs.get("sessionKey", kwargs.get("session_key")),
                kwargs.get("orchestrator"))

    elif cmd == "complete" and len(args) >= 3:
        kwargs = {}
        i = 3
        while i < len(args):
            if args[i].startswith("--") and i + 1 < len(args):
                kwargs[args[i][2:]] = args[i + 1]
                i += 2
            else:
                i += 1
        complete_eva(args[1], args[2], kwargs.get("result", ""), kwargs.get("status", "completed"))

    elif cmd == "status":
        show_status(args[1] if len(args) > 1 else None)

    elif cmd == "cleanup" and len(args) >= 2:
        cleanup(args[1])

    elif cmd == "active":
        show_status()

    elif cmd == "desk-map":
        desk_map(args[1] if len(args) > 1 else None)

    else:
        print(__doc__)
