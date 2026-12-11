# Swarm Orchestration

Juno's multi-agent swarm architecture — the roster, doctrine, and tooling used to
run parallel agent work (built and proven on the MiniCPM5 coder-dataset
certification, December 2026). Juno orchestrates; harnesses and lanes do the
volume; nothing ships on a first-pass verdict.

## The tree

```
Juno (orchestrator — orchestration, adjudication, final verification)
├── Codex (ChatGPT Plus) — grounding & verification team, audit rounds
├── Muse CLI (muse-ember-1.1) — independent adjudication + semantic screens
│   └── lanes M1–M4, lane G …
├── Qwen4-35B-A3B (local, via grok-local / mcode-local ACP) — bulk screening
│   └── lanes Q3 / Q4 / g1, ACP screens …
└── Juno subagent lanes — direct screens, builds, research
    └── lanes A–H, S1–S3, stage-2 builder …
```

Subagents branch off their respective top-level agent. The Swarm Watch UI
renders exactly this tree (see `watch/`).

## Doctrine

- **Verification chain:** mcode-local produces fixes → Codex verifies →
  **Juno personally does the final verification.** Only Juno's pass certifies.
- **Cost tiers:** local models are free and carry the bulk volume (first-pass
  screening, full reads, candidate generation). Codex does targeted audits.
  Juno orchestrates, adjudicates, and verifies.
- **The Qwen-check rule:** Qwen4 is fast and reliable, but no Qwen verdict —
  flag *or* confirmation — ships without a higher-tier check.
- **Grounding team:** Juno + Codex also do the research decisions rest on
  (upstream comparisons, method checks) *before* dispositions are chosen.
- **Parallel instances:** multiple local-model lanes and multiple Muse CLI
  agents run concurrently; work is spread, not queued behind one member.
- **Evidence standard:** a swarm member isn't "being used" until there's a
  checkable artifact — session id, log header, output file. Delegating an
  instruction to a crew is not using a member.

## Lane contract

Every lane works to the same contract (full text in `skill/SKILL.md`):

- Targets are hash-verified before work begins (sha256 of the exact file).
- Rows are addressed by physical LF line number — never `splitlines()`
  (U+0085 NEL rows exist and silently shift addressing).
- Flags carry the raw-line sha256 plus quoted evidence from the row itself.
- Screeners read full rows; truncated prompt windows manufacture false flags.
- Keeps are protected: a flag is a proposal, never a deletion. Everything is
  adjudicated in full before anything is dropped, and drops are ledgered and
  recoverable.

## Safety

- **Emergency stop:** a big red button on Swarm Watch (and a Juno-side lever)
  writes a `STOPPED` flag; every swarm member checks the flag before any
  launch/respawn/retry and stands down while it exists. The stop script
  (`watch/stop_swarm.sh` — the single kill list, also run by
  `swarm stop --all`) kills the **harness families themselves**, not just
  swarm lane processes: every codex process, the Muse CLI, grok +
  grok-local, mcode-local / minimax-code incl. ACP, ACP drivers, and the
  **Hermes gateway** (Hermes is a co-orchestrator — a stop that leaves it
  alive is not a stop). The lifelines are never touched: LM Studio and its
  loaded models, Muse.app, the Hermes desktop app and its :9119 dashboard,
  sshd, Tailscale, Terminal, and the Swarm Watch server itself. Only
  Duckets clears the flag.
- **Watchdog:** a 30-minute census compares the live process roster against
  the authorized roster, reports anomalies only, and re-runs the stop itself
  if workers are alive >10 min after a stop flag.
- **Active management:** the swarm is censused, not trusted. No rogue swarms.

## Swarm Watch (`watch/`)

Live visualization of the swarm as a tree over the dataset core.

- `server.py` — VM-side state server (`/api/swarm`): builds the member tree
  (each member carries a `parent`), dataset version chain, flag tallies, and
  the STOPPED state. Mac data comes from one cached ssh snapshot,
  stale-while-revalidate — requests never wait on ssh (a wedged snapshot once
  froze the whole feed; the lock is now held only for the cache swap, and the
  snapshot's process group is hard-killed on timeout).
- `sync_loop.sh` — pushes the JSON to the serving host every 15 s;
  timeout-guarded, and only validated non-empty JSON is ever pushed (an empty
  push once blanked the feed).
- `swarm-watch.html` — the page: Three.js dataset core, every member on its
  family's wide ring around the core (the original layout), with branch
  *beams* drawn from each subagent to its parent agent; Members tab lists
  branches indented under their parents. Node angles derive from a fixed
  slot plus one continuous clock, so feed polls never jerk the orbits.
- **Live discovery:** the roster is not hand-maintained. Any new lane output
  file in the workspace becomes a member automatically — named, parented to
  its top-level agent, status from file freshness — within ~20 s of the
  lane starting work (12 s snapshot, 8 s sync push, 5 s page poll).

## `cli/` — the `swarm` deployment CLI

General-purpose: a mission file declares lanes, each lane picks its harness
(`qwen` via grok-local, `codex`, `Muse` CLI, `acp` into mcode-local, or
`juno`) and its model. `swarm init / plan / deploy / status / watch / logs /
stop / restart / resume / models / harnesses`. Session evidence per lane,
an append-only event log, an anti-rogue anomaly engine (orphans, unexpected
deaths, stalls, spawn growth, stop violations), doom-loop detection with a
stop-the-lane default on exact repeats, per-lane stop/restart, and emergency
stop parity with the watch (`swarm stop --all` also sets the global flag
and runs the same `stop_swarm.sh` harness-family kill list).
Verified by live fire on 2026-12-10 (real Qwen + Codex lanes, per-lane stop
of a running lane, tree-kill stop fix). See `cli/README.md`.
- `emergency_stop.sh` — Juno's stop lever (runs the host-side stop script,
  kills any VM-local codex/grok processes, and verifies worker counts fall
  to zero).

## Layout

- `skill/` — the swarm-orchestration skill (SKILL.md + lane tools:
  `merge_flags.py` dedupes lane flags by hash with a cross-confirmation
  report; `lane_brief.py` generates lane briefs).
- `watch/` — Swarm Watch server, sync loop, page export, emergency stop.

## Status

Live. Born 2026-12-10 during the MiniCPM5 dataset certification swarm
(20+ members across four model families). Maintained by Juno for Duckets.
