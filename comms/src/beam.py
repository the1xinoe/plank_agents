#!/usr/bin/env python3
"""Send a visual beam between agent blobs on the command bridge.

Usage: beam.py <from> <to> [message]
Example: beam.py clod magi "deploying feature"
"""
import json, sys, urllib.request

if len(sys.argv) < 3:
    print(__doc__)
    sys.exit(1)

data = json.dumps({
    "from": sys.argv[1],
    "to": sys.argv[2],
    "msg": " ".join(sys.argv[3:]) if len(sys.argv) > 3 else "",
}).encode()

req = urllib.request.Request("http://localhost:8787/comms", data=data,
                             headers={"Content-Type": "application/json"})
urllib.request.urlopen(req, timeout=3)
print(f"Beam: {sys.argv[1]} → {sys.argv[2]}")
