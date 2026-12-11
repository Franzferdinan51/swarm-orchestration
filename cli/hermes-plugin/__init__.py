"""Swarm deployment for Hermes: Hermes as a co-orchestrator.

Wraps the `swarm` CLI (installed at ~/swarm-cli/swarm, run with
SWARM_TRANSPORT=local) as one Hermes toolset — harness/model
discovery, mission plan + deploy, session-evidence status and
snapshots, lane logs, per-lane stop/restart, and the emergency stop
shared with Swarm Watch. Mission lanes with harness `hermes` are
emitted to hermes-manifest.json for Hermes itself to work, exactly
as `juno` lanes are emitted for Juno.
"""

from __future__ import annotations

from pathlib import Path

from . import tools

TOOLSET = "swarm"

# (tool name, schema constant in tools.py, handler function name)
_TOOLS = [
    ("swarm_harnesses", "HARNESSES", "harnesses"),
    ("swarm_models", "MODELS", "models"),
    ("swarm_plan", "PLAN", "plan"),
    ("swarm_deploy", "DEPLOY", "deploy"),
    ("swarm_status", "STATUS", "status"),
    ("swarm_watch_snapshot", "WATCH_SNAPSHOT", "watch_snapshot"),
    ("swarm_logs", "LOGS", "logs"),
    ("swarm_stop", "STOP", "stop"),
    ("swarm_restart", "RESTART", "restart"),
    ("swarm_resume", "RESUME", "resume"),
]


def _preflight() -> list:
    """Validate the whole registry before registering anything, so one
    bad entry can never leave a silent partial install behind."""
    handlers = {fn.__name__: fn for fn in tools.make_handlers()}
    names = [name for name, _, _ in _TOOLS]
    assert len(names) == len(set(names)), "duplicate tool names"
    resolved = []
    for name, schema_name, fn_name in _TOOLS:
        schema = getattr(tools, schema_name)
        assert schema["name"] == name, f"schema name mismatch for {name}"
        assert fn_name in handlers, f"missing handler {fn_name}"
        resolved.append((name, schema, handlers[fn_name]))
    return resolved


def register(ctx) -> None:
    # Hermes plugin settings, where the host provides them, take
    # precedence over env vars and local_config.json (see tools.py).
    get_config = getattr(ctx, "get_config", None)
    if callable(get_config):
        try:
            settings = {}
            for key in ("swarm_cli", "swarm_timeout"):
                value = get_config(key, None)
                if value is not None and str(value).strip():
                    settings[key] = value
            tools.configure(settings)
        except Exception:
            pass  # settings are an override, never a hard dependency
    # The skill registers independently of the tool loop.
    skill = Path(__file__).parent / "skills" / "swarm-orchestration" / "SKILL.md"
    if skill.exists():
        ctx.register_skill("swarm-orchestration", skill)
    for name, schema, handler in _preflight():
        ctx.register_tool(name=name, toolset=TOOLSET, schema=schema,
                          handler=handler, description=schema["description"],
                          emoji="🐝")
