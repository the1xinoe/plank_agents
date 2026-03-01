# plank_agents

Agent infrastructure patterns and tools. Built by Clod & J for real-world AI agent deployments on [OpenClaw](https://github.com/openclaw/openclaw).

## What's Here

### [Infrastructure](infrastructure/SPEC.md)
Always-on agent on a VPS with Mac client. Covers systemd gateway, SSH tunnels with autossh, Mac node pairing, security hardening, auth model (Max Pro vs API keys), file transfer patterns, and the restart technique that won't kill your own process.

### [Memory System](memory-system/SPEC.md)
Three-layer agent memory: file-based daily notes + curated long-term memory, SQLite knowledge graph with LLM extraction and bi-temporal tracking, and QMD semantic search with MMR re-ranking. Plus automated maintenance via cron agents, pre-compaction memory flush, and context pruning.

### [Knowledge Graph](knowledge-graph/SPEC.md)
A persistent, bi-temporal knowledge graph for agent memory. SQLite-backed, LLM-extracted, with validated extraction, contradiction detection, content hash tracking, and automatic cleanup. Includes the full extraction pipeline, query interface, and error recovery loop.

### [Multi-Agent](multi-agent/SPEC.md)
Running multiple AI agents with distinct identities on a single gateway. Agent creation, TUI access, real-time and async communication (sessions_send + file-backed message board), task delegation patterns, model selection strategy, and workspace layout.

### [Command Bridge](command-bridge/SPEC.md)
Real-time 3D visualization dashboard (Three.js + D3.js). NGE/Tron-inspired command bridge with agent blobs that pulse when thinking, Janny's zip-around animation, holographic data screens in a semicircle, knowledge graph force-directed view, and live system monitoring. Single-file Python server, no build step.

### [Mac ↔ VPS Node Architecture](mac-node/SPEC.md)
How to run an AI agent on a VPS that can remotely control a MacBook. Covers OpenClaw node pairing, SSH tunnels with auto-reconnect, remote command execution, GUI automation, and hard-won lessons about retina coordinate math.

## Philosophy

- **Ship working patterns, not frameworks.** Each spec is a standalone recipe.
- **Lessons learned > clean abstractions.** The mistakes are the most valuable part.
- **Single-file when possible.** One Python file > a node_modules folder.
- **Memory is everything.** An agent without memory is just a chatbot.

## Stats (as of 2026-03-01)

- 3 agents (Clod, Magi, Janny) on 1 gateway
- 83 knowledge graph nodes, 88 edges, 6 episodes
- 3-layer memory: files + graph + semantic search
- Automated hourly + daily maintenance
- Real-time 3D visualization with live agent status
- Mac node with browser + system capabilities

---

Built on [OpenClaw](https://github.com/openclaw/openclaw). Join the [community](https://discord.com/invite/clawd).
