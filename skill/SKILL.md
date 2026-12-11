# Swarm Orchestration — Juno + lanes + Codex + mcode-local/Qwen4 + Muse CLI

Built 2026-12-10 from the MiniCPM5 dataset-certification swarm (Duckets' order). Use whenever a job is big, parallelizable, and needs more than one kind of mind on it — dataset audits, large code reviews, multi-source verification, bulk adjudication.

## The roster (Duckets' naming, 2026-12-10)

- **Juno — orchestrator.** Owns the board, the merge, and the FINAL verification. Juno never credits a member with work without an artifact (a log header, a session id, an output file). If a member stalls, Juno sees it and re-routes.
- **Juno + Codex — the grounding and verification team** (Duckets, 2026-12-10). Beyond checking work: they do the RESEARCH that grounds the swarm's decisions — verifying methods against sources, comparing against upstream originals and prior art, answering "is this defect ours or inherited?" before a disposition is chosen. A big drop/fix decision without a grounding pass is an ungrounded decision.
- **Subagent lanes** — parallel workers, one slice each, one output file each.
- **Codex** (Mac install, ChatGPT Plus) — independent auditor/verifier. Rounds, not vibes: each round is a fresh `codex exec` with a written prompt and a verdict file.
- **mcode-local + Qwen4** — local screening via ACP (see Routes). Sanctioned fallback: grok-local.
- **Muse CLI** (Muse Ember) — an independent lane with its own slice (see Routes for the LaunchAgent requirement).

## Cost tiers (Duckets, 2026-12-10 — standing rule)

**Local models are free; use them frequently and first.** Bulk volume — first-pass screening, full reads, candidate generation — goes to local models (Qwen4 via grok-local / mcode-local ACP, other LM Studio locals) by default. **Codex and Juno are higher-level models**: Codex does targeted audit rounds, Juno orchestrates, adjudicates flags, and personally verifies the final artifact. If a plan has a higher-tier model doing bulk reading that a local model could do, re-cut the plan before launching.

**Qwen specifically (Duckets, 2026-12-10): insanely fast and smart for its size, a reliable good worker — but bigger models should ALWAYS check its work.** No Qwen verdict ships unchecked: its flags and its confirmations alike get adjudicated at a higher tier before anything acts on them.

**Run local models in parallel instances** (Duckets, 2026-12-10): don't serialize local-model work through one session — split the volume across multiple concurrent grok-local/mcode-local instances on disjoint slices. The Qwen4 Splash serve takes concurrent requests (engine showed max-concurrent-requests 4); a timeout gets one retry before a row is marked unscreened.

## Lane design

1. **Slice so lanes never overlap**: by source, by file range, by defect class — whatever the domain's natural seam is. Overlap is only allowed as deliberate cross-confirmation of another member's flags.
2. **Every lane gets the same contract** (generate briefs with `tools/lane_brief.py`):
   - target identified by path + row count + sha256 — the lane verifies the hash BEFORE working
   - physical addressing only (LF line numbers for JSONL; never `splitlines()` semantics — U+0085 NEL rows exist and drift counts)
   - the defect/task taxonomy, written out in full
   - **keep rules** stated as loudly as flag rules (e.g. failures a later retry resolves, examples the trace itself labels as examples)
   - output: one JSON object per flag — `{line, sha256 (of the raw line bytes), source, class, evidence}` — flags carry the raw-line hash so they survive renumbering between versions; map flags onto new builds BY HASH, never by line alone
   - "do not modify the target; do not message the user"
3. **Adjudication standard**: a flag is a candidate, not a verdict. Nothing is dropped/changed on one screener's say-so — each flag gets a full read of the underlying item before it acts. Cross-confirmations (two members flagging the same item independently) are the strongest signal and get reported as such.
4. **Unblock in parallel**: the build/fix step starts when the core lanes land; late lanes fold in as a delta build. Verifiers are staged to fire the moment a build lands. Nothing waits idle on anything else.

## The verification chain

Producer → independent verifier → Juno personally. For datasets: mcode-local fixes → Codex audits → Juno certifies. Juno's final pass is a fresh gate run (parse, structure, duplicates, multiplicity, isolation, true-template render/length), not a re-read of everyone else's reports.

## Routes (the hard-won specifics)

### Codex (Mac, default install)
- PATH: `~/.npm-global/bin:/opt/homebrew/bin` must be set in non-interactive shells; binary is `~/.npm-global/bin/codex` (0.174).
- Launch: `codex exec --dangerously-bypass-approvals-and-sandbox --skip-git-repo-check "<prompt>" < /dev/null` — stdin MUST be closed or it hangs forever at "Reading additional input from stdin..."; without the bypass flag the sandbox is read-only and it can review but never write.
- Evidence a round really ran: the log header — `OpenAI Codex v…`, `model:`, `session id:` — plus the verdict file it wrote. Quote the session id when reporting.
- Cheapest adequate model, low reasoning by default (Plus quota is finite, ~to 2027-01-07); medium only when the task warrants.
- Big audits can be split into parallel per-slice `codex exec` processes with merged verdicts — same checks, fraction of the wall-clock.

### mcode-local / Qwen4 (Mac)
- Repo: `~/Projects/minimax-code`, branch `local/offline-first`; CLI: `node dist/cli.js` (alias minimax-local).
- **ACP is the sanctioned route**: the CLI has an `acp` subcommand (`packages/tui/src/cli/program.ts`, `run-acp-command.js`); `@agentclientprotocol/sdk` is in node_modules. Drive it with a JSON-RPC/ACP client over stdio; select the local Qwen4 model per the fork's BYOK/local config (read the fork's code — do not guess the model id).
- Fallback (Duckets, 2026-12-10): if mcode-cli genuinely isn't working after a real attempt, use **grok-local** with `qwen4-35b-a3b-splash` (his pick; tolerate ONE loop, fall back to the MLX/GGUF Qwen4 build only on repeated loops).
- Whichever route ran, the output file header states it: route, session id, exact model id, rows covered, timestamp. No silent substitutions — a fallback is reported as a fallback, with the one-line reason.

### Muse CLI (Mac)
- **Run multiple Muse agents in parallel too** (Duckets, 2026-12-10), **preferably on muse-ember-1.1** — pin the model explicitly in every session. Good Muse work: independent adjudication/re-adjudication lanes (the higher-tier check on other members' flags).
- `~/.local/bin/muse` **dies over plain SSH** (locked macOS Keychain). Run it via a **gui/501 LaunchAgent** inside Duckets' login session; remove the LaunchAgent when the lane finishes.
- If that route genuinely fails after a real attempt, the lane's agent does the reads itself and says so plainly — never claim Muse ran when it didn't.

### Subagent lanes (Juno's own)
- `subagent.spawn` all lanes in ONE turn so they truly run concurrently. Briefs are self-contained (the lane cannot see the conversation).
- Lanes report by handoff; Juno folds results into the board and tells the user at real milestones only.

## Emergency stop (Duckets' order, 2026-12-10 — upgraded same day)

One kill list, one source of truth: **Mac `~/swarm-watch/stop_swarm.sh`**. The Swarm Watch button, Juno's lever (`~/workspace/swarm-watch/emergency_stop.sh`, which also kills VM-local codex/grok processes), and `swarm stop --all` all run it. It kills the **harness families themselves**, whether or not a swarm mission spawned them — every codex process, the Muse CLI, grok + grok-local, mcode-local / minimax-code (incl. ACP mode), ACP drivers, lane/build drivers, and the **Hermes gateway** (Hermes is a co-orchestrator; a stop that leaves it alive is not a stop) — plus bootouts of the `com.duckets.(lane|codex|swarm|minicpm)*` LaunchAgents, then raises `~/swarm-watch/STOPPED`. Mission- and lane-scoped `swarm stop` stays recorded-pids-only; the family kill is global-stop-only.

- Matching is on a `ps` snapshot with tree-kill (TERM, second pass for spawn races, KILL survivors) — **never `pgrep -f`**: on the Mac, pgrep -f also matches exec-time argv strings ps never shows, which produced phantom matches (npm MCP servers "matching" grok/codex).
- **Hard guards — never killed:** LM Studio + its engines/loaded models, Muse.app, the Hermes desktop app, the Hermes :9119 dashboard backends, sshd, Tailscale, Terminal, the Swarm Watch server, the script itself.
- `stop_swarm.sh --dry-run` (alias `--dry`) prints the full would-kill list, kills nothing, writes no flag — the only way to test the stop without firing it.
- STOPPED is a hard halt: every member checks it before any launch/respawn/retry. Only Duckets clears it.

## Merging flags

`tools/merge_flags.py <flagfile1.jsonl> [flagfile2.jsonl ...]` — merges lane outputs, dedupes by raw-line sha256, and prints: total unique flags, per-file counts, and the cross-confirmation list (hashes flagged by ≥2 files — these are the independently verified ones). Run it before every build so the drop set is built from the merged, deduped union.

## Reporting to Duckets

- Evidence over assertion: session ids, file hashes, counts. "Codex ran" means a log with a session id exists; "Qwen4 screened" means an output file with its session/model header exists.
- Milestones only: a lane landing with real findings, a build hash, a verdict. Not play-by-play.
- When he asks "are you even using X" — the answer is a checkable artifact, produced on the spot if it doesn't already exist.
