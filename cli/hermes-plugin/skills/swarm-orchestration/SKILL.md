---
name: swarm-orchestration
description: Field guide for running swarm missions via the swarm Hermes plugin — the deploy/monitor playbook, harness and model selection, the session-evidence standard, and the emergency-stop discipline shared with Swarm Watch. Use whenever planning, deploying, watching, stopping, or restarting a swarm mission.
---

# Swarm orchestration — field guide

Everything here is written for the `swarm` plugin tools
(`swarm_plan`, `swarm_deploy`, `swarm_status`, …), which drive the
swarm CLI on this Mac (`~/swarm-cli/swarm`, local transport). Juno
orchestrates the same CLI from her side; the state on disk
(`state.json`, `events.jsonl`, STOPPED flags) is the shared truth —
never work from memory of a mission when a status call can read it.

## The playbook

1. **Plan before you deploy.** `swarm_plan` validates the mission
   file and shows the lane tree in dependency waves. Read the
   warnings: a qwen/acp model that LM Studio isn't serving will
   fail at launch, not at plan time.
2. **Deploy launches one wave deep.** A lane launches only when its
   dependencies' outputs already exist. Re-run `swarm_deploy` to
   launch later waves — it skips what's already running or done.
3. **Orchestrator lanes are yours.** Lanes with `harness: hermes`
   are never launched by the CLI. Deploy writes them to
   `hermes-manifest.json` in the mission workspace (full briefs,
   output paths, dependencies). Work them yourself, write each
   lane's output file, and `swarm_status` will mark the lane done
   when its output appears. (`harness: juno` lanes are Juno's, same
   mechanism, `juno-manifest.json`. Leave them alone.)
4. **Verify with session evidence.** A lane is real when
   `swarm_status` shows a session id for it. `UNVERIFIED` means no
   session artifact was found yet — treat the lane as unproven,
   check `swarm_logs`, and don't report it as working.
5. **Watch the alerts.** Status surfaces orphans (swarm-shaped
   processes no mission recorded), stalls, spawn growth, doom
   loops, and stop violations. An alert is a finding, not noise:
   surface it to the human with the lane, pid, and detail.

## Choosing harnesses and models

- **qwen** (grok-local + LM Studio): free and fast — bulk volume,
  first-pass screening. Its verdicts always get a higher-tier check.
- **codex** (ChatGPT Plus, finite quota): targeted audits. Default
  model is the configured one (`swarm_models` shows it); spend it
  where it counts.
- **Muse** (Muse CLI): independent adjudication and second
  opinions, muse-ember-1.1 by default.
- **acp** (mcode-local): lanes driven over ACP into the local fork.
- **hermes / juno**: work only the orchestrator itself can do —
  judgment calls, final verification.

## The emergency stop (shared with Swarm Watch)

- `swarm_stop` with a lane stops only that lane's recorded process
  tree. With a mission it stops the mission and writes its STOPPED
  flags. `all=true` stops everything and sets the global flag
  (`~/swarm-watch/STOPPED`) that Swarm Watch's button also writes.
- While any STOPPED flag is set, deploys and restarts refuse.
  Nothing auto-clears a stop: `swarm_resume` is explicit-only, and
  only on the human's word.
- If status shows a STOP VIOLATION (a lane alive under a set flag),
  report it immediately — don't quietly fix it yourself.
