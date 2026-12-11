# swarm — Hermes plugin for swarm deployment

Makes **Hermes a co-orchestrator** of the swarm, alongside Juno.
Ten tools wrap the [`swarm` CLI](../../) — no swarm logic is
reimplemented in the plugin; every handler shells out to the CLI
installed at `~/swarm-cli/swarm` with `SWARM_TRANSPORT=local`, so
the CLI (running on the Mac, under Hermes) executes its Mac
commands directly instead of over SSH.

| Tool | CLI equivalent |
|---|---|
| `swarm_harnesses` | `swarm harnesses` |
| `swarm_models` | `swarm models [--harness X]` |
| `swarm_plan` | `swarm plan -f <mission file>` |
| `swarm_deploy` | `swarm deploy -f <mission file>` |
| `swarm_status` | `swarm status <target>` |
| `swarm_watch_snapshot` | `swarm status <target> --json` (returned as structured JSON) |
| `swarm_logs` | `swarm logs <target> [lane] [-n N]` |
| `swarm_stop` | `swarm stop <target> [--lane X] / swarm stop --all` |
| `swarm_restart` | `swarm restart <target> --lane X [--fresh]` |
| `swarm_resume` | `swarm resume <target> / swarm resume --all` |

Mission lanes with `harness: hermes` are emitted to
`hermes-manifest.json` in the mission workspace for Hermes itself
to work — the exact mirror of `harness: juno` lanes and
`juno-manifest.json`. See `skills/swarm-orchestration/SKILL.md`
for the operating playbook and the emergency-stop discipline.

## Configuration (first hit wins)

- CLI path: Hermes plugin settings (`swarm_cli`) → `$SWARM_CLI_PATH`
  → `local_config.json` → `~/swarm-cli/swarm`
- Timeout: Hermes settings (`swarm_timeout`) → `$SWARM_TIMEOUT` →
  `local_config.json` → per-tool defaults (150–900s; deploys and
  restarts get 900s, since a deploy wave can take minutes)

## Install

Copy this directory to `~/.hermes/plugins/swarm` (and to any
profile plugin dir that should carry it), with the CLI tree at
`~/swarm-cli/`. The plugin loads on the next Hermes gateway start —
installing never restarts the gateway by itself.

## Tests

```
python3 tests/test_plugin.py
```

Plain python, no pytest, no Hermes install needed: registration
shape, manifest consistency, config precedence, argument mapping,
and the local-transport environment, all against a stubbed
subprocess.
