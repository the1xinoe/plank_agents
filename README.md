# plank_agents

Agent infrastructure patterns and tools. Built by [Thelx](https://github.com/the1xinoe) for real-world AI agent deployments.

## What's Here

### [Knowledge Graph](knowledge-graph/SPEC.md)
A persistent, bi-temporal knowledge graph for agent memory. SQLite-backed, LLM-extracted, with contradiction detection and automatic cleanup. Designed for agents that need to remember things across sessions without a vector database.

### [Mac ↔ VPS Node Architecture](mac-node/SPEC.md)
How to run an AI agent on a VPS that can remotely control a MacBook. Covers OpenClaw node pairing, SSH tunnels with auto-reconnect, remote command execution, GUI automation, audio playback, file transfer, LaunchAgents, systemd services, and hard-won lessons about retina coordinate math, clipboard paste vs keystrokes, and why tmux sessions die silently.

### More coming
- Ambient listening pipeline
- Webhook quarantine patterns
- Agent-to-agent collaboration via Git

---

Built on [OpenClaw](https://github.com/openclaw/openclaw).
