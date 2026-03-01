# Eva System Spec: Parallel Task Deployment

Ephemeral worker agents ("evas") for parallelizing tasks across a swarm. Not a framework — a thin orchestration harness built on OpenClaw's native `sessions_spawn`.

## Philosophy

Anthropic's research on multi-agent systems says it best: "The most successful implementations weren't using complex frameworks." The eva system follows this:

- **No custom framework** — OpenClaw's `sessions_spawn` + `subagents` tool is the framework
- **No persistent worker pools** — evas are ephemeral, spun up per-task, die when done
- **No inter-worker communication** — workers are independent; orchestrator coordinates
- **No automatic retry** — if an eva fails, the orchestrator assesses and re-spawns
- **File-based state** — JSON files, not databases

## Architecture

```
Orchestrator (Clod or Magi) receives complex task
    ↓
Decompose into independent subtasks
    ↓
Create deployment via tracker
    ↓
Spawn N evas via sessions_spawn
    ├── Eva 0 (desk 0) — subtask A
    ├── Eva 1 (desk 1) — subtask B
    ├── ...
    └── Eva N (desk N%9) — subtask N
    ↓
Evas auto-announce results back to orchestrator
    ↓
Orchestrator synthesizes, reports to user
```

## Gateway Configuration

```json5
{
  agents: {
    defaults: {
      subagents: {
        maxSpawnDepth: 2,         // orchestrator pattern: main → orchestrator → workers
        maxChildrenPerAgent: 20,  // max active evas per session
        maxConcurrent: 20,        // global concurrency cap
        runTimeoutSeconds: 600,   // 10 min default
        archiveAfterMinutes: 30,  // cleanup after completion
      }
    }
  }
}
```

`maxSpawnDepth: 2` enables the orchestrator pattern: a main agent spawns an orchestrator subagent, which spawns worker sub-sub-agents. Workers at depth 2 cannot spawn further children.

## Tracker (`tracker.py`)

Lightweight Python CLI for managing eva deployment state.

### Commands

```bash
# Create a deployment
tracker.py create <deploymentId> <task description>

# Add an eva to a deployment
tracker.py add <deploymentId> --runId <id> --label <label> --task <task> \
  [--agentId <id>] [--model <model>] [--orchestrator <clod|magi>]

# Mark an eva as complete
tracker.py complete <deploymentId> <runId> \
  [--result <text>] [--status completed|failed|timeout]

# Show deployment status
tracker.py status [deploymentId]

# Show all active deployments
tracker.py active

# Show eva→desk assignments
tracker.py desk-map [deploymentId]

# Archive a completed deployment
tracker.py cleanup <deploymentId>
```

### State File Format

State stored in `tools/eva/state/<deploymentId>.json`:

```json
{
  "deploymentId": "jamjar-audit",
  "task": "Full security audit of JamJar contracts",
  "status": "active",
  "startedAt": 1772353000000,
  "completedAt": null,
  "orchestrator": "clod",
  "evas": [
    {
      "runId": "uuid-from-sessions-spawn",
      "sessionKey": "agent:main:subagent:uuid",
      "label": "audit-reentrancy",
      "task": "Check all external calls for reentrancy",
      "agentId": "main",
      "model": "claude-sonnet-4-6",
      "deskIdx": 0,
      "evaIdx": 0,
      "status": "running",
      "startedAt": 1772353001000,
      "completedAt": null,
      "result": null
    }
  ],
  "synthesis": null
}
```

### Desk Assignment

Evas are distributed round-robin across 9 desks (matching the 3×3 pit grid):
- Eva 0 → desk 0, Eva 1 → desk 1, ..., Eva 9 → desk 0, Eva 10 → desk 1, etc.
- Up to 100 evas per deployment
- Status auto-transitions to "synthesis" when all evas complete

### Visualization Integration

Every state change pushes to the viz server at `http://localhost:8787/eva-state`:

```python
# POST body
{
  "deployments": [
    { ...deployment state with all evas... }
  ]
}
```

The viz server renders:
- Worker blobs at pit desks (blue=running, green=done, red=failed)
- Connection lines from each eva to the orchestrator blob
- Completion beams (particle effect) firing to orchestrator on success
- Blob clustering for multiple evas at the same desk

## Orchestration Protocol

Not code — a pattern the orchestrator follows:

1. **Assess**: Is this parallelizable? If ≤2 subtasks, just do them serially.
2. **Decompose**: Break into independent, self-contained, verifiable subtasks.
3. **Create**: `tracker.py create <id> <task>`
4. **Spawn**: For each subtask:
   ```python
   result = sessions_spawn(task=subtask, label=label, model="sonnet", agentId="main")
   tracker.py add <id> --runId result.runId --label label --task subtask
   ```
5. **Collect**: Evas auto-announce results. On each announce, update tracker.
6. **Synthesize**: Once all complete, compile results and report.
7. **Cleanup**: `tracker.py cleanup <id>`

## Stress Test

`stress-test.py` validates the full pipeline:
- Deploys 100 evas over 10 seconds (10 per second, batched)
- Holds for 5 seconds (full pit visualization)
- Completes in random order over 10 seconds (5% simulated failure rate)
- Holds for 5 seconds then archives

All done in-process (no subprocess overhead per eva) — completes in ~30s.

## Lessons Learned

1. **Subprocess overhead kills at scale** — First version called `tracker.py` via subprocess for each of 100 evas. At 100 Python startups, it took forever and timed out. In-process version (direct file manipulation + HTTP push) runs in seconds.

2. **Push to viz, don't poll state files** — Tracker pushes to viz server on every state change. Client polls `/stats` every 3s. Much more responsive than having the viz server poll state files.

3. **Round-robin desk assignment is fine** — Considered smarter assignment (by agent type, priority, etc.) but round-robin distributes evenly and the viz looks good. Don't over-engineer.

4. **Orchestrator pattern needs depth 2** — `maxSpawnDepth: 1` (default) means subagents can't spawn children. Set to 2 for the orchestrator → workers pattern.

5. **100 HTTP POSTs in 10s requires ThreadingMixIn** — Python's default HTTPServer is single-threaded. Without threading, POSTs queue behind slow GETs and the tracker hangs.

## File Manifest

```
eva/
├── SPEC.md           (this file)
└── src/
    ├── tracker.py    (270 lines — deployment state management)
    └── stress-test.py (80 lines — 100-eva visualization test)
```
