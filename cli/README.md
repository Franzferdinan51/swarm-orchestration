# swarm — general-purpose swarm deployment CLI

Deploy a **mission** — a set of lanes — across Duckets' harnesses, with
per-lane model selection, for any kind of work: screening, research, code
review, content passes, audits. Not tied to any one job.

```
Juno (orchestrator — spawns juno lanes, adjudicates, final verification)
├── codex   — ChatGPT Plus on the Mac (codex exec)
├── Muse  — Muse CLI on the Mac (LaunchAgent, gui/501)
├── qwen    — grok-local on the Mac against LM Studio (local, free)
└── acp     — mcode-local driven over the Agent Client Protocol
```

**Control plane** (this VM): `~/workspace/swarm-missions/<mission>/` holds
`mission.yaml`, `state.json`, `events.jsonl`, `manifest.json`,
`juno-manifest.json`, `STOPPED`.
**Execution plane** (the Mac): `~/swarm-missions/<mission>/` holds `briefs/`,
`runners/`, `logs/`, `outputs/` — reached via `~/bin/mac-ssh`.

## Quick start

```bash
swarm init my-mission                 # scaffold a workspace + template
$EDITOR ~/workspace/swarm-missions/my-mission/mission.yaml
swarm plan    -f ~/workspace/swarm-missions/my-mission/mission.yaml
swarm deploy  -f ~/workspace/swarm-missions/my-mission/mission.yaml --dry-run
swarm deploy  -f ~/workspace/swarm-missions/my-mission/mission.yaml
swarm status  my-mission              # tree; re-run deploy to launch later waves
swarm watch   my-mission              # live event/alert stream
swarm stop    my-mission              # emergency stop
swarm resume  my-mission              # explicit resume (nothing auto-clears)
```

## Commands

| Command | What it does |
|---|---|
| `swarm init <name>` | Scaffold workspace: `mission.yaml` template, `lanes/`, `outputs/`, `state.json`, `events.jsonl` |
| `swarm plan -f <file>` | Validate (harnesses, models, dep graph acyclic, task sources exist), print the tree + waves, write `manifest.json` |
| `swarm deploy -f <file> [--only a,b] [--dry-run] [--force]` | Launch lanes whose deps' outputs exist; later waves launch on re-run. Records pid/label, log, output per lane in `state.json` |
| `swarm status <mission> [--json] [--watch N]` | Live per-lane status with completion detection; `--json` adds a Swarm-Watch-shaped `members[]` + `alerts[]`; `--watch N` re-renders every N s with line deltas |
| `swarm watch <mission> [--interval 5]` | Stream events + log growth + anomaly alerts as they happen |
| `swarm lanes <mission>` | Lane control surface: pid/label, session id, status |
| `swarm logs <mission> [lane] [-f] [-n N]` | Print (or follow) lane logs; all lanes get lane prefixes |
| `swarm stop <mission> [--lane X]` | Mission stop (flags + recorded kills); `--lane` stops one lane only |
| `swarm stop --all` | Stop **every** mission, set the global Mac flag `~/swarm-watch/STOPPED`, **and** run the Mac kill list (`stop_swarm.sh`) — the harness families themselves die, not just lane processes |
| `swarm resume <mission> \| --all` | Clear stop flags — explicit only; `--all` also clears the global flag |
| `swarm restart <mission> --lane X [--fresh]` | Relaunch one lane from its mission definition; `--fresh` archives the old output first. Refuses while any STOPPED is set |
| `swarm models [--harness X]` | Selectable models per harness (LM Studio list is live) |
| `swarm harnesses` | Connection status per harness |

Mission arguments accept a mission **name**, a **workspace dir**, or a
**mission file** path.

## Mission schema

```yaml
mission: my-mission-name
workspace: ~/workspace/swarm-missions/my-mission-name   # default if omitted
defaults: { model: null }                               # inherited by lanes
on_doom_loop: stop_lane        # or alert; see Doom loops
lanes:
  - name: screen-a
    harness: qwen              # qwen | codex | Muse | acp | juno
    model: qwen4-35b-a3b-mlx-ad        # optional; harness default otherwise
    task: "inline brief text"          # OR task_file: path/to/brief.md
    output: outputs/screen-a.jsonl     # relative to the workspace
    parallel: 4                        # qwen only: batch processes over inputs_file
    inputs_file: lanes/items.txt       # optional; lines split across `parallel`
    depends_on: [other-lane]           # deploy waves
    max_runtime_min: 720               # runaway budget (default 720)
    max_output_mb: 100                 # runaway budget (default 100)
```

Mission files may be `.yaml`, `.toml`, or `.json` (chosen by extension).

### How each harness runs

- **qwen** — `grok-local --prompt-file <brief> --output-format json
  --thinking low --reasoning-effort low [-m <model>]` on the Mac, stdout →
  the lane output. With `parallel` + `inputs_file`, a supervisor runner
  fans the items across that many batch processes and concatenates the
  parts into the output.
- **codex** — brief written to the Mac mission dir; launched with
  `codex exec --dangerously-bypass-approvals-and-sandbox
  --skip-git-repo-check [--model <model>] -o <output> "$(cat brief)"`,
  stdin **closed** (`< /dev/null` — a codex exec with open stdin hangs
  forever), nohup background, stdout/stderr → the lane log.
- **Muse** — a per-lane LaunchAgent `com.duckets.swarm.<mission>.<lane>`
  (gui/501) running a runner script that invokes
  `~/.local/bin/muse exec --prompt-file <brief> [--model <model>]`.
  Plain SSH can't run Muse — it dies on the locked macOS Keychain; the
  LaunchAgent inside Duckets' login session is the proven route.
- **acp** — `drivers/acp_driver.mjs` (copied to the Mac mission dir) drives
  mcode-local over ACP: one session, model chosen by substring match
  against the session's model list, final text → the lane output.
- **juno** — a CLI cannot launch Juno. Juno lanes are written to
  `juno-manifest.json` in the workspace and printed at deploy time for
  Juno to spawn herself.
- **hermes** — the mirror image: a CLI cannot launch Hermes either.
  Hermes lanes are written to `hermes-manifest.json` for Hermes to
  work itself (see *Hermes as orchestrator* below).

## Monitoring (Juno sees everything)

- **Session evidence.** After launch, `swarm` extracts each lane's session
  id(s) from its log/output — Codex's log header, grok-local's JSON,
  `SESSION_ID=` from the ACP driver, Muse's output when present — and
  records them in `state.json`. A harness lane with no checkable session
  artifact shows as ⚠ **UNVERIFIED** in status. Delegating an instruction
  is not using a member; the session id is the proof.
- **Events.** `<workspace>/events.jsonl` is append-only: every launch,
  completion, failure, stop, resume, restart, refusal, alert, and
  doom-loop action, each `{ts, mission, lane, event, detail}`.
- **Completion detection** runs on every `status`/`watch` census:
  process gone + output present = **done**; process gone + no output =
  **failed** (and an UNEXPECTED_DEATH alert when no exit record exists).
- **state.json** per lane carries: harness, model, session_ids, pid/label,
  log + output paths, bytes/lines, started_at, last_change_at, status,
  budgets, and the spawn-tree baseline.

## Anti-rogue model (anomaly engine)

Runs on every `status` and continuously under `watch`:

| Check | Meaning |
|---|---|
| **ORPHAN** | A headless harness process on the Mac (`codex exec`, `grok-local --prompt-file`, `muse exec`, `acp_driver`) recorded by **no** mission's state.json → ALERT "unaccounted swarm process" with pid + command line |
| **UNEXPECTED_DEATH** | A running lane's process vanished with no completion recorded → ALERT (the 2026-12-10 lesson: one lane's broad `pkill` killed sibling drivers) |
| **STALL** | Lane alive but no log/output growth for >15 min → ALERT |
| **SPAWN_GROWTH** | A lane's descendant-process count exceeds its launch baseline + `parallel` allowance → ALERT |
| **STOP_VIOLATION** | Any lane process alive while a mission or global STOPPED is set → **CRITICAL**; under `watch`, the mission stop re-runs **once** |
| **DOOM_LOOP / RUNAWAY** | See below |

The engine **never kills anything on its own** except the two sanctioned
auto-kills below. Everything else is report-only — Juno/Duckets decide.
Alerts land in the watch stream (red), in `events.jsonl`
(`{event:"alert", …}`), and in `status --json`'s `alerts` array
(deduped to at most one per kind/lane/detail per 15 min).

### Doom loops

Per lane, over its log + output streams:

- **EXACT REPEAT** (high confidence): ≥8 identical consecutive lines, or
  the same block repeating ≥4× consecutively → `DOOM_LOOP`.
- **RESTART LOOP** (suspected): ≥4 successive near-identical reasoning
  blocks (word 3-gram overlap >90%) — the "wait, let me reconsider"
  pattern.
- **RUNAWAY**: runtime > `max_runtime_min` or output > `max_output_mb`.

Policy: mission field `on_doom_loop: stop_lane | alert`. **Default:**
exact-repeat loops **stop the lane** (a looping Codex lane burns the
finite ChatGPT Plus quota — stopping the one lane by its recorded pids is
protective); suspected loops and runaways are alert-only. Setting
`on_doom_loop: alert` disables all doom auto-stops; `stop_lane` extends
stopping to every kind. Every detection + action is recorded in
`events.jsonl` with the evidence (repeated block's sha256, count, excerpt).

**The two sanctioned auto-kills — the only things swarm ever kills
unattended:** (1) stop-violation re-stop under `watch`, (2) exact-repeat
doom-loop stop under the default/`stop_lane` policy. Both kill **only
recorded pids/labels**.

## Emergency stop (first-class, at parity with Swarm Watch)

- `swarm stop <mission>` writes `STOPPED` (VM workspace **and** Mac mission
  dir, with timestamp) and kills **only** the pids/labels recorded in that
  mission's `state.json` — never pattern-kills, never touches anything not
  recorded.
- `swarm stop --all` stops every mission under
  `~/workspace/swarm-missions/`, writes the global flag
  `~/swarm-watch/STOPPED` on the Mac — the same flag the Swarm Watch
  button writes and the dataset lanes check — **and then runs the Mac's
  single kill list, `~/swarm-watch/stop_swarm.sh`** (the exact script the
  Swarm Watch button runs). That script kills the **harness families
  themselves**, whether or not a swarm mission spawned them: every codex
  process, the Muse CLI, grok + grok-local, mcode-local / minimax-code
  (incl. ACP mode), ACP drivers, lane/build drivers, and the **Hermes
  gateway** (Hermes is a co-orchestrator — a stop that leaves it alive is
  not a stop). Matching is done on a `ps` snapshot with tree-kill (TERM,
  second pass, KILL survivors) under hard guards: **LM Studio and its
  loaded models, Muse.app, the Hermes desktop app and its :9119 dashboard,
  sshd, Tailscale, Terminal, and the Swarm Watch server are never
  touched.** `stop_swarm.sh --dry-run` prints the full match list and
  kills nothing. Mission- and lane-scoped stops do **not** do this —
  they stay recorded-pids-only.
- `swarm stop <mission> --lane X` stops one lane; other lanes untouched.
- **Gates everywhere:** `deploy` and `restart` refuse if the mission
  STOPPED (either side) or the global flag is set. Every Mac runner
  re-checks both flags before starting work. The ACP driver takes
  `--stop-flag <path>` and re-checks it immediately before the prompt is
  sent — if present, it aborts and logs `STOPPED`.
- **Resume is explicit-only:** `swarm resume <mission>` clears that
  mission's flags; `swarm resume --all` also removes the Mac global flag.
  Nothing auto-clears a stop, ever.
- `swarm status` shows a prominent ⛔ STOPPED banner whenever any relevant
  flag is set.

## Safety rails

- stdin is closed on every codex launch (`< /dev/null`).
- Mission/lane stops kill by recorded pid/label only — no `pkill -f`, no
  patterns. The **global** stop is the one exception: it runs
  `stop_swarm.sh`, which pattern-matches the harness families on a `ps`
  snapshot (never `pgrep -f` — on this Mac that matches invisible
  exec-time argv and produced phantom hits) with the hard guards above.
- `deploy` never overwrites an existing non-empty output without `--force`,
  and never relaunches a running lane (use `restart`).
- Every launch records pid/label, log, output, model, and timestamps in
  `state.json` *before* the lane is considered running; every state
  transition lands in `events.jsonl`.
- Model strings are validated against a safe charset before they are
  interpolated into any remote shell command.
- Briefs and runners are written to the Mac as base64 payloads — no shell
  quoting surprises from brief content.

## Hermes as orchestrator

Juno is not the only orchestrator. **Hermes runs the same CLI from
the Mac side** and can plan, deploy, monitor, stop and restart
missions itself — the two orchestrators share one state on disk
(`state.json`, `events.jsonl`, the STOPPED flags), so a mission
either one starts is fully visible and controllable by the other.

**Local transport.** With `SWARM_TRANSPORT=local`, every `mac()`
script executes via `/bin/bash -c` on the machine the CLI is running
on instead of through `~/bin/mac-ssh`, and Mac paths
(`/Users/duckets/swarm-missions/<mission>`) are used as-is. Default
(unset) is `ssh` — the VM control plane is unchanged. A mission
Hermes deploys keeps its control plane in the Mac's
`~/workspace/swarm-missions/<mission>/` and its execution dir in
`~/swarm-missions/<mission>/`, same split as always.

**The plugin** (`hermes-plugin/`, built to the same pattern as the
Hermes Unsloth plugin: `plugin.yaml` manifest v2 + `__init__.py`
registry + `tools.py` handlers returning JSON strings) registers ten
tools, each a thin wrapper over one CLI call with
`SWARM_TRANSPORT=local` forced — no swarm logic is reimplemented:

| Tool | Does |
|---|---|
| `swarm_harnesses` | harness connection status + active transport |
| `swarm_models` | selectable models per harness (LM Studio list is live) |
| `swarm_plan` | validate a mission file, print the wave tree |
| `swarm_deploy` | launch lanes wave by wave |
| `swarm_status` | live per-lane status tree with session evidence + alerts |
| `swarm_watch_snapshot` | one `status --json` pass, returned as structured JSON |
| `swarm_logs` | lane logs, per lane or all |
| `swarm_stop` | one lane, one mission, or `--all` (+ the global Swarm Watch flag) |
| `swarm_restart` | stop + relaunch one lane (`fresh` archives its old output) |
| `swarm_resume` | explicitly clear stop flags — the only way back from a stop |

Timeouts are generous (deploys/restarts 900s by default) and
configurable: Hermes settings (`swarm_cli`, `swarm_timeout`) →
`$SWARM_CLI_PATH` / `$SWARM_TIMEOUT` → the plugin's
`local_config.json` → `~/swarm-cli/swarm`. The plugin also ships a
`swarm-orchestration` skill with the operating playbook.

**Hermes lanes.** A lane with `harness: hermes` is never launched
by the CLI: deploy writes it to `hermes-manifest.json` in the
mission workspace, and Hermes works it itself and writes the lane's
output file — status then marks it done, exactly like a `juno`
lane and `juno-manifest.json`.

**Install locations** (same as the Unsloth plugin occupies): the
CLI tree at `~/swarm-cli/` on the Mac (`swarm` executable), and the
plugin at `~/.hermes/plugins/swarm` plus
`~/.hermes/profiles/unsloth-manager/plugins/swarm`. **The plugin
loads on the next Hermes gateway start** — installing it does not
restart the gateway; that's Duckets' call, as always.

## Files

```
swarm-cli/
├── swarm                    # the CLI (single-file Python 3, stdlib + PyYAML)
├── drivers/
│   └── acp_driver.mjs       # generic ACP driver for mcode-local lanes
├── examples/
│   ├── mission.example.yaml # mixed-harness example mission
│   └── lanes/items.txt      # sample inputs_file so the example plans as-is
├── hermes-plugin/           # Hermes plugin: swarm as a Hermes toolset
│   ├── plugin.yaml          # manifest (v2), mirrors the Unsloth plugin
│   ├── __init__.py          # tool registry (register(ctx), preflight-checked)
│   ├── tools.py             # schemas + handlers — thin wrappers over the CLI
│   ├── skills/swarm-orchestration/SKILL.md
│   └── tests/test_plugin.py # plain-python tests (stubbed subprocess)
└── README.md
```
