"""Plain-python tests for the swarm Hermes plugin.

Run: python3 tests/test_plugin.py   (no pytest, no Hermes install needed)

Covers: registration shape + manifest/README consistency, config
precedence (Hermes settings > env > local_config > default), the
argument mapping from tool args to CLI argv, SWARM_TRANSPORT=local
being forced on every call, output trimming staying valid JSON,
timeout reporting, missing-arg guards, and handlers never raising.
The CLI subprocess is stubbed — these tests never launch a real
swarm command. Every test runs even if an earlier one fails.
"""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_DIR.parent))  # so the pkg loads by path


def load_pkg():
    spec = importlib.util.spec_from_file_location(
        "swarm_pkg", PLUGIN_DIR / "__init__.py",
        submodule_search_locations=[str(PLUGIN_DIR)])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["swarm_pkg"] = mod
    spec.loader.exec_module(mod)
    return mod


PKG = load_pkg()
TOOLS = PKG.tools


class FakeCtx:
    def __init__(self):
        self.tools = {}
        self.skills = {}
        self.config = {}

    def register_tool(self, name, toolset, schema, handler, description, emoji=None):
        assert schema["name"] == name, f"schema name mismatch for {name}"
        assert description == schema["description"], f"description drift for {name}"
        assert callable(handler)
        self.tools[name] = (toolset, schema, handler)

    def register_skill(self, name, path):
        assert Path(path).exists()
        self.skills[name] = path

    def get_config(self, key, default=None):
        return self.config.get(key, default)


class FakeProc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


CALLS = []


def fake_run(cmd, capture_output, text, timeout, env):
    CALLS.append({"cmd": cmd, "timeout": timeout, "env": env})
    return FakeProc(0, "fake cli output\n")


FAILURES = []


def check(label, fn):
    try:
        fn()
        print(f"  ok  {label}")
    except Exception as e:
        FAILURES.append((label, e))
        print(f"FAIL  {label}: {type(e).__name__}: {e}")


def t_registration():
    ctx = FakeCtx()
    PKG.register(ctx)
    assert len(ctx.tools) == 10, f"expected 10 tools, got {len(ctx.tools)}"
    for name, (toolset, _schema, _h) in ctx.tools.items():
        assert toolset == "swarm", f"{name} in wrong toolset {toolset}"
        assert name.startswith("swarm_")
    assert "swarm-orchestration" in ctx.skills, "skill not registered"


def t_manifest_consistency():
    import re
    yaml_text = (PLUGIN_DIR / "plugin.yaml").read_text()
    m = re.search(r"provides_tools:\n((?:  - .*\n)+)", yaml_text)
    listed = [ln.strip()[2:] for ln in m.group(1).splitlines()]
    assert listed == [name for name, _, _ in PKG._TOOLS], \
        f"plugin.yaml provides_tools != _TOOLS: {listed}"


def t_arg_mapping():
    cases = [
        ("harnesses", {}, ["harnesses"]),
        ("models", {}, ["models"]),
        ("models", {"harness": "codex"}, ["models", "--harness", "codex"]),
        ("plan", {"mission_file": "/m.yaml"}, ["plan", "-f", "/m.yaml"]),
        ("deploy", {"mission_file": "/m.yaml", "only": "a,b", "dry_run": True},
         ["deploy", "-f", "/m.yaml", "--only", "a,b", "--dry-run"]),
        ("status", {"target": "demo"}, ["status", "demo"]),
        ("watch_snapshot", {"target": "demo"}, ["status", "demo", "--json"]),
        ("logs", {"target": "demo", "lane": "x", "lines": 10},
         ["logs", "demo", "x", "-n", "10"]),
        ("stop", {"target": "demo", "lane": "x"}, ["stop", "demo", "--lane", "x"]),
        ("stop", {"all": True}, ["stop", "--all"]),
        ("restart", {"target": "demo", "lane": "x", "fresh": True},
         ["restart", "demo", "--lane", "x", "--fresh"]),
        ("resume", {"target": "demo"}, ["resume", "demo"]),
        ("resume", {"all": True}, ["resume", "--all"]),
    ]
    handlers = {fn.__name__: fn for fn in TOOLS.make_handlers()}
    real_run = TOOLS.subprocess.run
    TOOLS.subprocess.run = fake_run
    try:
        for fn_name, args, want_argv in cases:
            CALLS.clear()
            out = json.loads(handlers[fn_name](args))
            assert out["ok"] is True, f"{fn_name}: {out}"
            assert CALLS, f"{fn_name}: subprocess never called"
            got = CALLS[-1]["cmd"][1:]
            assert got == want_argv, f"{fn_name}: argv {got} != {want_argv}"
            assert CALLS[-1]["env"].get("SWARM_TRANSPORT") == "local", \
                f"{fn_name}: SWARM_TRANSPORT not forced to local"
    finally:
        TOOLS.subprocess.run = real_run


def t_snapshot_passthrough():
    handlers = {fn.__name__: fn for fn in TOOLS.make_handlers()}
    real_run = TOOLS.subprocess.run
    payload = {"mission": "demo", "members": [], "alerts": []}
    TOOLS.subprocess.run = lambda *a, **k: FakeProc(0, json.dumps(payload))
    try:
        out = json.loads(handlers["watch_snapshot"]({"target": "demo"}))
        assert out == payload, f"snapshot not passed through: {out}"
    finally:
        TOOLS.subprocess.run = real_run


def t_missing_args():
    handlers = {fn.__name__: fn for fn in TOOLS.make_handlers()}
    for fn_name, args in [("plan", {}), ("deploy", {}), ("status", {}),
                          ("watch_snapshot", {}), ("logs", {}),
                          ("stop", {}), ("restart", {"target": "demo"}),
                          ("resume", {})]:
        out = json.loads(handlers[fn_name](args))
        assert out["ok"] is False and "error" in out, f"{fn_name}: {out}"


def t_timeout_reported():
    handlers = {fn.__name__: fn for fn in TOOLS.make_handlers()}
    real_run = TOOLS.subprocess.run

    def boom(*a, **k):
        raise subprocess.TimeoutExpired(cmd="swarm", timeout=1)
    TOOLS.subprocess.run = boom
    try:
        out = json.loads(handlers["harnesses"]({}))
        assert out["ok"] is False and "timed out" in out["error"], out
    finally:
        TOOLS.subprocess.run = real_run


def t_trimming():
    big = "x" * (TOOLS.MAX_TEXT * 3)
    trimmed = TOOLS._trim(big)
    assert len(trimmed) < len(big)
    assert "trimmed" in trimmed
    # the wrapper stays valid JSON with a huge output inside
    out = TOOLS._out({"ok": True, "output": trimmed})
    json.loads(out)


def t_config_precedence():
    # default when nothing is set anywhere (local_config.json in the
    # repo points at ~/swarm-cli/swarm, which IS the default — clear
    # the hermes layer and confirm the resolved path is absolute-ish)
    TOOLS.configure({})
    p = TOOLS._cli_path()
    assert str(p).endswith("swarm-cli/swarm"), p
    TOOLS.configure({"swarm_cli": "/opt/somewhere/swarm"})
    assert str(TOOLS._cli_path()) == "/opt/somewhere/swarm"
    TOOLS.configure({})
    # no timeout configured anywhere -> the per-tool default stands
    assert TOOLS._timeout(150) == 150
    TOOLS.configure({"swarm_timeout": "42"})
    assert TOOLS._timeout(150) == 42
    TOOLS.configure({})


def main():
    print(f"testing plugin at {PLUGIN_DIR}")
    check("registration shape (10 tools, toolset, skill)", t_registration)
    check("plugin.yaml provides_tools == _TOOLS", t_manifest_consistency)
    check("arg mapping + SWARM_TRANSPORT=local", t_arg_mapping)
    check("watch_snapshot JSON passthrough", t_snapshot_passthrough)
    check("missing-arg guards return errors, never raise", t_missing_args)
    check("timeout reported as error JSON", t_timeout_reported)
    check("output trimming stays valid JSON", t_trimming)
    check("config precedence", t_config_precedence)
    if FAILURES:
        print(f"\n{len(FAILURES)} FAILURE(S)")
        return 1
    print("\nall tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
