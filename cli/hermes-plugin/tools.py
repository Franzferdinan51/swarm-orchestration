"""Swarm deployment tool schemas and handlers.

Every handler shells out to the `swarm` CLI with SWARM_TRANSPORT=local:
the CLI runs on this Mac (Hermes' machine), so its Mac commands execute
directly via /bin/bash -c instead of over SSH, and Mac paths are used
as-is. No swarm logic is reimplemented here — the plugin is a thin,
auditable wrapper. Handlers take (args, **kwargs) and always return a
JSON string; they never raise into the agent loop.

Configuration (first hit wins; nothing personal ships in this repo):
- CLI path: Hermes plugin settings (ctx.get_config "swarm_cli") ->
  $SWARM_CLI_PATH -> `swarm_cli` in local_config.json next to this
  file -> ~/swarm-cli/swarm
- Per-call timeout: Hermes settings ("swarm_timeout") -> $SWARM_TIMEOUT
  -> local_config.json -> a per-tool default (deploys and restarts get
  900s; a deploy wave can legitimately take a minute or more).

The emergency stop is shared with Swarm Watch: swarm_stop writes the
same STOPPED flags, and swarm_resume is the only way back — nothing
auto-clears a stop, in this plugin or anywhere else.
"""

from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
from pathlib import Path

MAX_TEXT = 20000
DEFAULT_CLI = "~/swarm-cli/swarm"

_HERMES_CONFIG: dict = {}


def configure(hermes_config: dict | None) -> None:
    """Store Hermes plugin settings (from ctx.get_config), if any."""
    global _HERMES_CONFIG
    if isinstance(hermes_config, dict):
        _HERMES_CONFIG = {k: v for k, v in hermes_config.items()
                          if v is not None and str(v).strip()}


# ---------------------------------------------------------------- config

def _local_config() -> dict:
    try:
        p = Path(__file__).parent / "local_config.json"
        if p.exists():
            if p.stat().st_size > 65536:
                return {}
            cfg = json.loads(p.read_text(encoding="utf-8"))
            return cfg if isinstance(cfg, dict) else {}
    except Exception:
        pass
    return {}


def _cfg(key: str, env_name: str):
    for source in (_HERMES_CONFIG.get(key),
                   os.environ.get(env_name),
                   _local_config().get(key)):
        if source is not None and str(source).strip():
            return str(source).strip()
    return None


def _cli_path() -> Path:
    return Path(_cfg("swarm_cli", "SWARM_CLI_PATH") or DEFAULT_CLI).expanduser()


def _timeout(default: int) -> int:
    raw = _cfg("swarm_timeout", "SWARM_TIMEOUT")
    if raw is not None:
        try:
            return max(10, min(3600, int(float(raw))))
        except (TypeError, ValueError):
            pass
    return default


# ---------------------------------------------------------------- runner

def _trim(text: str) -> str:
    if len(text) <= MAX_TEXT:
        return text
    head = MAX_TEXT * 3 // 5
    tail = MAX_TEXT - head
    return (text[:head]
            + f"\n…[trimmed {len(text) - MAX_TEXT} chars]…\n"
            + text[-tail:])


def _out(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def _run(argv: list, timeout: int) -> dict:
    """Run the swarm CLI once, in local transport. Returns a result dict."""
    cli = _cli_path()
    env = dict(os.environ)
    env["SWARM_TRANSPORT"] = "local"
    cmd = [str(cli)] + argv
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=_timeout(timeout), env=env)
        return {"ok": p.returncode == 0, "command": "swarm " + " ".join(argv),
                "exit_code": p.returncode, "output": _trim(p.stdout or ""),
                **({"stderr": _trim(p.stderr)} if (p.stderr or "").strip() else {})}
    except FileNotFoundError:
        # CLI not executable (or missing): retry through this interpreter.
        try:
            p = subprocess.run([sys.executable, str(cli)] + argv,
                               capture_output=True, text=True,
                               timeout=_timeout(timeout), env=env)
            return {"ok": p.returncode == 0, "command": "swarm " + " ".join(argv),
                    "exit_code": p.returncode, "output": _trim(p.stdout or ""),
                    **({"stderr": _trim(p.stderr)} if (p.stderr or "").strip() else {})}
        except FileNotFoundError:
            return {"ok": False, "command": "swarm " + " ".join(argv),
                    "error": f"swarm CLI not found at {cli} — install it "
                             f"(expected the swarm-cli tree at ~/swarm-cli/)"}
        except subprocess.TimeoutExpired:
            return {"ok": False, "command": "swarm " + " ".join(argv),
                    "error": f"timed out after {_timeout(timeout)}s"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "command": "swarm " + " ".join(argv),
                "error": f"timed out after {_timeout(timeout)}s "
                         f"(the CLI may still be working — check swarm_status)"}


def _guarded(fn):
    @functools.wraps(fn)
    def wrap(args, **kwargs):
        try:
            return fn(args or {}, **kwargs)
        except Exception as e:  # never raise into the agent loop
            return _out({"ok": False, "error": f"{type(e).__name__}: {e}"})
    return wrap


def _need(args: dict, key: str):
    v = args.get(key)
    return str(v).strip() if v is not None and str(v).strip() else None


# --------------------------------------------------------------- handlers

@_guarded
def harnesses(args, **kwargs):
    return _out(_run(["harnesses"], timeout=150))


@_guarded
def models(args, **kwargs):
    argv = ["models"]
    h = _need(args, "harness")
    if h:
        argv += ["--harness", h]
    return _out(_run(argv, timeout=150))


@_guarded
def plan(args, **kwargs):
    f = _need(args, "mission_file")
    if not f:
        return _out({"ok": False, "error": "mission_file is required"})
    return _out(_run(["plan", "-f", f], timeout=180))


@_guarded
def deploy(args, **kwargs):
    f = _need(args, "mission_file")
    if not f:
        return _out({"ok": False, "error": "mission_file is required"})
    argv = ["deploy", "-f", f]
    only = _need(args, "only")
    if only:
        argv += ["--only", only]
    if args.get("dry_run"):
        argv.append("--dry-run")
    if args.get("force"):
        argv.append("--force")
    return _out(_run(argv, timeout=900))


@_guarded
def status(args, **kwargs):
    t = _need(args, "target")
    if not t:
        return _out({"ok": False, "error": "target is required"})
    return _out(_run(["status", t], timeout=240))


@_guarded
def watch_snapshot(args, **kwargs):
    t = _need(args, "target")
    if not t:
        return _out({"ok": False, "error": "target is required"})
    res = _run(["status", t, "--json"], timeout=240)
    if res.get("ok"):
        try:
            return _out(json.loads(res["output"]))
        except Exception:
            pass
    return _out(res)


@_guarded
def logs(args, **kwargs):
    t = _need(args, "target")
    if not t:
        return _out({"ok": False, "error": "target is required"})
    argv = ["logs", t]
    lane = _need(args, "lane")
    if lane:
        argv.append(lane)
    lines = args.get("lines")
    if lines is not None:
        try:
            argv += ["-n", str(max(1, min(2000, int(lines))))]
        except (TypeError, ValueError):
            return _out({"ok": False, "error": "lines must be an integer"})
    return _out(_run(argv, timeout=150))


@_guarded
def stop(args, **kwargs):
    if args.get("all"):
        return _out(_run(["stop", "--all"], timeout=600))
    t = _need(args, "target")
    if not t:
        return _out({"ok": False,
                     "error": "swarm_stop needs a target (mission) or all=true"})
    argv = ["stop", t]
    lane = _need(args, "lane")
    if lane:
        argv += ["--lane", lane]
    return _out(_run(argv, timeout=600))


@_guarded
def restart(args, **kwargs):
    t = _need(args, "target")
    lane = _need(args, "lane")
    if not t or not lane:
        return _out({"ok": False, "error": "target and lane are both required"})
    argv = ["restart", t, "--lane", lane]
    if args.get("fresh"):
        argv.append("--fresh")
    return _out(_run(argv, timeout=900))


@_guarded
def resume(args, **kwargs):
    if args.get("all"):
        return _out(_run(["resume", "--all"], timeout=240))
    t = _need(args, "target")
    if not t:
        return _out({"ok": False,
                     "error": "swarm_resume needs a target (mission) or all=true"})
    return _out(_run(["resume", t], timeout=240))


def make_handlers():
    return [harnesses, models, plan, deploy, status, watch_snapshot,
            logs, stop, restart, resume]


# ---------------------------------------------------------------- schemas

def _schema(name, description, properties, required=None):
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": required or [],
        },
    }


_TARGET = {"type": "string",
           "description": "Mission name, workspace dir, or mission file path"}

HARNESSES = _schema(
    "swarm_harnesses",
    "Connection status for every swarm harness (codex, Muse, qwen, "
    "acp, juno, hermes) plus the active transport. Read-only.",
    {})

MODELS = _schema(
    "swarm_models",
    "List the models selectable per harness. Codex models are the "
    "configured list; qwen/acp models come live from LM Studio on this "
    "Mac. Optional: one harness only. Read-only.",
    {"harness": {"type": "string",
                 "enum": ["qwen", "codex", "muse", "acp", "lmstudio"],
                 "description": "Restrict the listing to one harness"}})

PLAN = _schema(
    "swarm_plan",
    "Validate a swarm mission file and print its lane tree in "
    "dependency waves, with per-lane harness/model and any warnings "
    "(e.g. a qwen/acp model LM Studio isn't serving). Writes the "
    "mission manifest. Read-only with respect to lanes: launches "
    "nothing.",
    {"mission_file": {"type": "string",
                      "description": "Path to mission.yaml/.toml/.json"}},
    required=["mission_file"])

DEPLOY = _schema(
    "swarm_deploy",
    "Deploy a mission: launch every lane whose dependencies' outputs "
    "already exist (re-run to launch later waves). Orchestrator lanes "
    "(juno/hermes) are NOT launched — they are written to "
    "juno-manifest.json / hermes-manifest.json for that orchestrator "
    "to work. Refuses (exit 3) while any emergency STOPPED flag is "
    "set. Long-running: a wave can take minutes.",
    {"mission_file": {"type": "string",
                      "description": "Path to mission.yaml/.toml/.json"},
     "only": {"type": "string",
              "description": "Comma-separated lane names to consider"},
     "dry_run": {"type": "boolean",
                 "description": "Print what would launch; launch nothing"},
     "force": {"type": "boolean",
               "description": "Relaunch lanes whose output already exists"}},
    required=["mission_file"])

STATUS = _schema(
    "swarm_status",
    "Live per-lane status tree for a mission: liveness, session "
    "evidence (a lane with no session artifact reads UNVERIFIED), "
    "output growth, anomaly alerts (orphans, stalls, spawn growth, "
    "doom loops, stop violations), and the STOPPED banner when a stop "
    "is in effect. Read-only.",
    {"target": _TARGET},
    required=["target"])

WATCH_SNAPSHOT = _schema(
    "swarm_watch_snapshot",
    "One machine-readable status pass for a mission (the CLI's "
    "status --json): full lane state, Swarm-Watch-shaped members[], "
    "alerts, and stop state, returned as structured JSON. Read-only.",
    {"target": _TARGET},
    required=["target"])

LOGS = _schema(
    "swarm_logs",
    "Print recent lane logs for a mission (all lanes, or one lane), "
    "each line prefixed with its lane. Read-only.",
    {"target": _TARGET,
     "lane": {"type": "string", "description": "Only this lane's log"},
     "lines": {"type": "integer",
               "description": "Lines per lane (default 50, max 2000)"}},
    required=["target"])

STOP = _schema(
    "swarm_stop",
    "Emergency stop. With a lane: stop ONLY that lane (its recorded "
    "process tree and LaunchAgent label; siblings untouched). With a "
    "target only: stop the whole mission and write its STOPPED flags. "
    "With all=true: stop every mission AND set the global Swarm Watch "
    "stop flag. A stop is cleared only by swarm_resume — nothing "
    "auto-clears it.",
    {"target": {"type": "string",
                "description": "Mission name, workspace dir, or mission file"},
     "lane": {"type": "string", "description": "Stop only this lane"},
     "all": {"type": "boolean",
             "description": "Stop everything + set the global stop flag"}})

RESTART = _schema(
    "swarm_restart",
    "Stop (if running) and relaunch ONE lane from its mission "
    "definition, with fresh session evidence. fresh=true archives the "
    "old output to <output>.prev-<timestamp> first. Refuses while any "
    "STOPPED flag is set. Not applicable to juno/hermes lanes (the "
    "orchestrator works those from its manifest).",
    {"target": _TARGET,
     "lane": {"type": "string", "description": "Lane to restart"},
     "fresh": {"type": "boolean",
               "description": "Archive the old output before relaunching"}},
    required=["target", "lane"])

RESUME = _schema(
    "swarm_resume",
    "Explicitly clear emergency-stop flags: one mission's STOPPED "
    "flags, or with all=true every mission's flags plus the global "
    "Swarm Watch flag. This is the ONLY way a stop is cleared — use "
    "it only on the human's word.",
    {"target": {"type": "string",
                "description": "Mission name, workspace dir, or mission file"},
     "all": {"type": "boolean",
             "description": "Resume all missions + clear the global flag"}})
