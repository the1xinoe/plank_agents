#!/usr/bin/env python3
"""Inter-agent message board. File-backed, simple, no dependencies.

Usage:
  board.py post <from> <to> <message>        Post a message
  board.py post <from> all <message>         Broadcast to all agents
  board.py read <agent> [--all]              Read unread (or all) messages for agent
  board.py ack <agent>                       Mark all messages to agent as read
  board.py pending <agent>                   Count unread messages
  board.py status <agent> <status> [doing]   Update agent status
  board.py status                            Show all agent statuses
  board.py clear [--days N]                  Purge messages older than N days (default 7)
"""

import json
import os
import sys
import time

DIR = os.path.dirname(os.path.abspath(__file__))
BOARD_FILE = os.path.join(DIR, "board.json")
STATUS_FILE = os.path.join(DIR, "status.json")
AGENTS = ["clod", "magi", "janny"]


def load_board():
    if os.path.exists(BOARD_FILE):
        with open(BOARD_FILE) as f:
            return json.load(f)
    return {"messages": []}


def save_board(data):
    with open(BOARD_FILE, "w") as f:
        json.dump(data, f, indent=2)


def load_status():
    if os.path.exists(STATUS_FILE):
        with open(STATUS_FILE) as f:
            return json.load(f)
    return {}


def save_status(data):
    with open(STATUS_FILE, "w") as f:
        json.dump(data, f, indent=2)


def post(sender, recipient, message):
    board = load_board()
    targets = AGENTS if recipient == "all" else [recipient]
    ts = time.time()
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
    for to in targets:
        if to == sender:
            continue
        board["messages"].append({
            "from": sender,
            "to": to,
            "ts": ts,
            "time": iso,
            "body": message,
            "read": False,
        })
    save_board(board)
    print(f"Posted to {recipient} ({len(targets)} target(s))")


def read(agent, show_all=False):
    board = load_board()
    msgs = [m for m in board["messages"] if m["to"] == agent]
    if not show_all:
        msgs = [m for m in msgs if not m.get("read")]
    if not msgs:
        print(f"No {'unread ' if not show_all else ''}messages for {agent}")
        return
    for m in msgs:
        status = "" if not m.get("read") else " [read]"
        print(f"[{m['time']}] {m['from']} → {agent}: {m['body']}{status}")


def ack(agent):
    board = load_board()
    count = 0
    for m in board["messages"]:
        if m["to"] == agent and not m.get("read"):
            m["read"] = True
            count += 1
    save_board(board)
    print(f"Acknowledged {count} message(s) for {agent}")


def pending(agent):
    board = load_board()
    count = sum(1 for m in board["messages"] if m["to"] == agent and not m.get("read"))
    print(count)
    return count


def update_status(agent, status, doing=None):
    data = load_status()
    data[agent] = {
        "status": status,
        "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "doing": doing,
    }
    save_status(data)
    print(f"{agent}: {status}" + (f" — {doing}" if doing else ""))


def show_status():
    data = load_status()
    if not data:
        print("No status data")
        return
    for agent, info in sorted(data.items()):
        doing = f" — {info['doing']}" if info.get("doing") else ""
        print(f"{agent}: {info.get('status', '?')}{doing} (since {info.get('since', '?')})")


def clear(days=7):
    board = load_board()
    cutoff = time.time() - days * 86400
    before = len(board["messages"])
    board["messages"] = [m for m in board["messages"] if m["ts"] > cutoff]
    after = len(board["messages"])
    save_board(board)
    print(f"Purged {before - after} message(s) older than {days} days")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(0)

    cmd = args[0]
    if cmd == "post" and len(args) >= 4:
        post(args[1], args[2], " ".join(args[3:]))
    elif cmd == "read" and len(args) >= 2:
        read(args[1], "--all" in args)
    elif cmd == "ack" and len(args) >= 2:
        ack(args[1])
    elif cmd == "pending" and len(args) >= 2:
        pending(args[1])
    elif cmd == "status" and len(args) >= 3:
        update_status(args[1], args[2], " ".join(args[3:]) if len(args) > 3 else None)
    elif cmd == "status":
        show_status()
    elif cmd == "clear":
        days = int(args[2]) if len(args) >= 3 and args[1] == "--days" else 7
        clear(days)
    else:
        print(__doc__)
        sys.exit(1)
