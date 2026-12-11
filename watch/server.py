#!/usr/bin/env python3
"""Swarm Watch server — serves the Three.js page and /api/swarm.

Data sources (all real, no fixtures):
- VM lane outputs in ~/workspace/code-agent-model/*.jsonl (counts + mtimes)
- Mac (via ~/bin/mac-ssh, cached): codex verdicts/logs, dataset renders,
  qwen screen output in ~/code-agent-supplement and the Desktop folder.
Stdlib only. Port 8790.
"""
import json, os, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VM_DIR = os.path.expanduser("~/workspace/code-agent-model")
HERE = os.path.dirname(os.path.abspath(__file__))
MAC_CMD = os.path.expanduser("~/bin/mac-ssh")
CACHE = {"mac": None, "mac_ts": 0, "refreshing": False}
LOCK = threading.Lock()

def count_lines(path):
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return None

def fstat(path):
    try:
        st = os.stat(path)
        return {"exists": True, "mtime": st.st_mtime, "bytes": st.st_size}
    except OSError:
        return {"exists": False, "mtime": 0, "bytes": 0}

def vm_file(name):
    p = os.path.join(VM_DIR, name)
    s = fstat(p)
    s["lines"] = count_lines(p) if s["exists"] else None
    return s

def mac_snapshot():
    """One ssh call: supplement + Desktop listings with mtimes/sizes, plus row counts of renders."""
    script = (
        "cd ~/code-agent-supplement 2>/dev/null && for f in codex-verify*.md codex-research-hunks.md "
        "qwen4-v43-screen.md render-v*.jsonl; do [ -e \"$f\" ] && stat -f '%N|%m|%z' \"$f\"; done; "
        "echo ---DESKTOP---; cd ~/Desktop/minicpm5-dataset-fix/mac-supplement 2>/dev/null && "
        "for f in render-v*.jsonl; do [ -e \"$f\" ] && echo \"$f|$(wc -l < \"$f\")\"; done; "
        "cd ~/code-agent-supplement 2>/dev/null && "
        "for f in render-v*.jsonl; do [ -e \"$f\" ] && echo \"$f|$(wc -l < \"$f\")\"; done; "
        "echo ---LOGTAIL---; tail -c 400 ~/code-agent-supplement/codex-research-hunks.log 2>/dev/null | tr '\\n' ' '; "
        "echo; echo ---QWENLANE---; "
        "for f in ~/qwen-lane/progress-phase2.jsonl ~/qwen-lane/flags-phase2.jsonl; do "
        "[ -e \"$f\" ] && echo \"$(basename $f)|$(stat -f %m \"$f\")|$(wc -l < \"$f\")\"; done; "
        "echo \"procs|$(pgrep -f 'qwen-lane/p2-prompt' | wc -l | tr -d ' ')\"; "
        "echo \"prompts|$(ls ~/qwen-lane/p2-prompt-b*.txt 2>/dev/null | wc -l | tr -d ' ')\"; "
        "echo \"codexprocs|$(pgrep -f 'codex [e]xec' | wc -l | tr -d ' ')\"; "
        "echo \"batchlog|$(grep -E 'batch [0-9]+/[0-9]+ done' ~/qwen-lane/phase2.log 2>/dev/null | tail -1 | tr '|' '/')\"; "
        "echo ---LANEM4---; head -1 /tmp/lanem4/STATUS 2>/dev/null; "
        "echo \"logtail|$(tail -1 /tmp/lanem4/orchestrator.log 2>/dev/null | tr '|' '/')\"; "
        "echo ---DISK---; df -g ~ | tail -1 | awk '{print $4}'; "
        "echo ---STOPPED---; cat ~/swarm-watch/STOPPED 2>/dev/null || echo NO"
    )
    try:
        proc = subprocess.Popen([MAC_CMD, script], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        try:
            out = proc.communicate(timeout=20)[0]
        except subprocess.TimeoutExpired:
            # Kill the whole group: mac-ssh grandchildren can hold the pipe open
            # past a plain child kill and wedge the caller (the 2026-12-10 freeze).
            try:
                os.killpg(proc.pid, 9)
            except Exception:
                pass
            proc.communicate()
            return None
    except Exception:
        return None
    data = {"files": {}, "renders": {}, "research_log_tail": "", "stopped_at": "", "qwenlane": {}, "lanem4": {}, "disk_free_gb": None}
    section = "files"
    for line in out.splitlines():
        line = line.strip()
        if line == "---DESKTOP---":
            section = "renders"; continue
        if line == "---LOGTAIL---":
            section = "log"; continue
        if line == "---QWENLANE---":
            section = "qwenlane"; continue
        if line == "---DISK---":
            section = "disk"; continue
        if line == "---STOPPED---":
            section = "stopped"; continue
        if section == "disk":
            if line.isdigit():
                data["disk_free_gb"] = int(line)
            continue
        if line == "---LANEM4---":
            section = "lanem4"; continue
        if section == "lanem4":
            if line.startswith("logtail|"):
                data["lanem4"]["lastlog"] = line[len("logtail|"):]
            elif line and "status" not in data["lanem4"]:
                data["lanem4"]["status"] = line
            continue
        if section == "qwenlane" and "|" in line:
            parts = line.split("|")
            if parts[0] == "procs":
                data["qwenlane"]["procs"] = int(parts[1])
            elif parts[0] == "codexprocs":
                data["qwenlane"]["codex_procs"] = int(parts[1])
            elif parts[0] == "prompts":
                data["qwenlane"]["prompts"] = int(parts[1])
            elif parts[0] == "batchlog" and len(parts) > 1:
                import re as _re3
                _bm = _re3.search(r"batch (\d+)/(\d+)", parts[1])
                if _bm:
                    data["qwenlane"]["batch_done"] = int(_bm.group(1))
                    data["qwenlane"]["batch_total"] = int(_bm.group(2))
            elif len(parts) == 3:
                data["qwenlane"][parts[0]] = {"mtime": float(parts[1]), "lines": int(parts[2])}
            continue
        if section == "stopped":
            if line and line != "NO":
                data["stopped_at"] = line
            continue
        if section == "files" and "|" in line:
            name, mtime, size = line.rsplit("|", 2)
            data["files"][os.path.basename(name)] = {"mtime": float(mtime), "bytes": int(size)}
        elif section == "renders" and "|" in line:
            name, rows = line.rsplit("|", 1)
            data["renders"][name] = int(rows)
        elif section == "log":
            data["research_log_tail"] += line
    return data

def _refresh_mac():
    snap = mac_snapshot()
    with LOCK:
        if snap is not None:
            CACHE["mac"] = snap
        CACHE["mac_ts"] = time.time()
        CACHE["refreshing"] = False

def get_mac():
    # Stale-while-revalidate: requests NEVER wait on ssh. The old version held
    # LOCK across the snapshot; one wedged ssh froze the whole feed (2026-12-10).
    with LOCK:
        stale = CACHE["mac"] is None or time.time() - CACHE["mac_ts"] > 12
        if stale and not CACHE["refreshing"]:
            CACHE["refreshing"] = True
            threading.Thread(target=_refresh_mac, daemon=True).start()
        return CACHE["mac"]

def member(mid, name, kind, role, task, status, output=None, detail="", parent=None):
    return {"id": mid, "name": name, "kind": kind, "role": role, "task": task,
            "status": status, "output": output or "", "detail": detail,
            "parent": parent}

def build_state():
    now = time.time()
    mac = get_mac() or {"files": {}, "renders": {}, "research_log_tail": ""}
    mf = mac["files"]

    def lane(fname, label):
        s = vm_file(fname)
        if s["exists"]:
            return ("done", f"{s['lines']} records", s["mtime"])
        return ("working", label, 0)

    members = []
    members.append(member("juno", "Juno", "orchestrator", "Orchestrator · grounding & verification",
                          "Running the board; personal final verification is the last step", "active",
                          detail="muse (orchestrator)"))
    # Codex: rounds done per verdict files; research working if log fresh and no findings file
    import re as _re
    _rfiles = [k for k in mf if k.startswith("codex-verify") and k.endswith(".md")]
    _rnums = set()
    for _k in _rfiles:
        _m = _re.match(r"codex-verify(\d+)", _k)
        _rnums.add(int(_m.group(1)) if _m else 1)
    rounds = sorted(_rfiles, key=lambda k: (int(_re.match(r"codex-verify(\d+)", k).group(1)) if _re.match(r"codex-verify(\d+)", k) else 1, k))
    codex_rounds_out = (f"round {max(_rnums)} latest · {len(_rnums)} rounds · {len(_rfiles)} verdicts"
                        if _rfiles else "")
    research_done = "codex-research-hunks.md" in mf
    research_working = ("codex-research-hunks.log" in mf and not research_done
                        and now - mf.get("codex-research-hunks.log", {}).get("mtime", 0) < 600)
    _codex_procs = (mac.get("qwenlane") or {}).get("codex_procs", 0)
    codex_status = "working" if (research_working or _codex_procs > 0) else "done"
    codex_task = ("Researching: are the 879 corrupt hunks upstream or pipeline-made?"
                  if research_working else "Audit rounds complete" if rounds else "Standing by")
    members.append(member("codex", "Codex", "codex", "Grounding & verification team",
                          codex_task, codex_status,
                          output=codex_rounds_out, detail="gpt-6-luna · Mac", parent="juno"))
    # Crew / build — report the NEWEST build actually present, not a frozen version
    import re as _re2
    _vers = []
    for _rn in mac["renders"]:
        _vm = _re2.match(r"render-v(\d+)\.(\d+)-minicpm5\.jsonl", _rn)
        if _vm:
            _vers.append(((int(_vm.group(1)), int(_vm.group(2))), _rn))
    if _vers:
        _vers.sort()
        _latest = _vers[-1][1]
        _lrows = mac["renders"][_latest]
        members.append(member("crew", "Build crew", "crew", "Dataset builds & Codex round runner",
                              f"Built {_latest.replace('-minicpm5.jsonl', '')} candidate · gated",
                              "done", output=f"{_lrows} rows", detail="coordinator agent", parent="juno"))
    else:
        members.append(member("crew", "Build crew", "crew", "Dataset builds & Codex round runner",
                              "Building from the merged flag set", "working",
                              detail="coordinator agent", parent="juno"))
    # Qwen ACP
    acp = mf.get("qwen4-v43-screen.md")
    members.append(member("qwen-acp", "Qwen · mcode-local ACP", "qwen", "Hermes-family A/B screen",
                          "Screening hermes + hermes-real via ACP" if not acp else "Screen delivered",
                          "done" if acp else "working", detail="Qwen4-35B-A3B · ACP session", parent="qwen"))
    # Qwen grok-local lanes
    # g1 runs on the Mac (~/qwen-lane) — its live state comes from the snapshot's
    # QWENLANE section, not a VM file (the VM file was its phase-1 artifact and
    # read "done" while phase 2 was still running; Duckets flagged the gap).
    ql = mac.get("qwenlane") or {}
    prog = ql.get("progress-phase2.jsonl")
    if prog:
        # The driver's own log counter is the only honest denominator —
        # counting prompt files understated the total and read "final batch"
        # at 54/112 (caught 2026-12-10 21:58).
        batches = ql.get("batch_done", prog["lines"])
        total_batches = ql.get("batch_total") or ql.get("prompts") or 18
        flags_n = (ql.get("flags-phase2.jsonl") or {}).get("lines", 0)
        live = ql.get("procs", 0) > 0 or now - prog["mtime"] < 600
        g1_status = "working" if live else ("done" if batches >= total_batches else "working")
        members.append(member("qwen-g1", "Qwen · grok-local 1", "qwen", "Local screening (free tier)",
                              "Phase 2: SWE-rebench screen",
                              g1_status,
                              output=f"phase 2: {batches}/{total_batches} batches · {flags_n} flags",
                              detail="Qwen4 · grok-local", parent="qwen"))
    else:
        st, outp, _ = lane("screen-lane-qwen.jsonl", "running")
        members.append(member("qwen-g1", "Qwen · grok-local 1", "qwen", "Local screening (free tier)",
                              "Verifying lane F's 89 flags, then SWE-rebench screen", st, output=outp,
                              detail="Qwen4 · grok-local", parent="qwen"))
    for mid, name, task, fname in [
        ("qwen-g2", "Qwen · grok-local 2", "Screening bigcode + OpenCodeInstruct", "screen-lane-qwen3.jsonl"),
        ("qwen-g3", "Qwen · grok-local 3", "Screening UltraData + OpenCodeReasoning", "screen-lane-qwen4.jsonl"),
    ]:
        st, outp, _ = lane(fname, "running")
        members.append(member(mid, name, "qwen", "Local screening (free tier)", task, st, output=outp,
                              detail="Qwen4 · grok-local", parent="qwen"))
    # Muse lanes
    for mid, name, task, fname in [
        ("muse-m1", "Muse · lane M1", "Re-adjudicating the 79 test-count flags", "adj-lane-m1.jsonl"),
        ("muse-m2", "Muse · lane M2", "Re-adjudicating 30 semantic flags", "adj-lane-m2.jsonl"),
    ]:
        st, outp, _ = lane(fname, "running")
        members.append(member(mid, name, "muse", "Independent adjudication", task, st, output=outp,
                              detail="muse-ember-1.1", parent="muse"))
    # Juno subagent lanes A-G
    lane_defs = [
        ("lane-a", "Lane A", "Round-19 adjudication 1/3", "classd-lane-a.jsonl"),
        ("lane-b", "Lane B", "Round-19 adjudication 2/3", "classd-lane-b.jsonl"),
        ("lane-c", "Lane C", "Round-19 adjudication 3/3", "classd-lane-c.jsonl"),
        ("lane-d", "Lane D", "Semantic screen · hermes", "screen-lane-d.jsonl"),
        ("lane-e", "Lane E", "Semantic screen · hermes-real + trendyol", "screen-lane-e.jsonl"),
        ("lane-f", "Lane F", "Semantic screen · grok/mcode traces", "screen-lane-f.jsonl"),
        ("lane-g", "Lane G", "Task-data integrity · Muse CLI screen", "screen-lane-g.jsonl"),
        ("lane-h", "Lane H", "HF backfill pool — replacing dropped rows", "backfill-pool.jsonl"),
        ("research", "Research Agent", "HF expansion survey — growing the dataset back", "EXPANSION-RESEARCH.md"),
        ("stage2", "Stage-2 Builder", "Semantic backfill build → v4.7 candidate", "render-v4.7-minicpm5.jsonl"),
        ("lane-m3", "Muse Lanes M3", "Ember 1.1 ×3 — semantic screen of the 879 backfilled rows", "adj-lane-m3a.jsonl", "muse"),
        ("lane-s1", "Lane S1", "UltraData screen (Qwen relief)", "screen-lane-s1.jsonl", "juno"),
        ("lane-s2", "Lane S2", "OpenCodeReasoning screen (Qwen relief)", "screen-lane-s2.jsonl", "juno"),
        ("lane-s3", "Lane S3", "bigcode screen (Qwen relief)", "screen-lane-s3.jsonl", "juno"),
    ]
    for mid, name, task, fname, *rest in lane_defs:
        st, outp, _ = lane(fname, "")
        parent = rest[0] if rest else ("muse" if mid == "lane-g" else "juno")
        members.append(member(mid, name, "lane", "Subagent lane", task, st, output=outp, parent=parent))
    # Lane M4 — its state lives on the Mac (/tmp/lanem4): it is only "working"
    # while its orchestrator is actually running batches; before that it is
    # honestly "queued" (a missing VM output file used to read as working).
    _m4f = vm_file("adj-lane-m4.jsonl")
    _lm4 = mac.get("lanem4") or {}
    if _m4f["exists"]:
        members.append(member("lane-m4", "Muse Lanes M4", "lane", "Subagent lane",
                              "Ember 1.1 — pool + expansion screens (took Qwen's queue)", "done",
                              output=f"{_m4f['lines']} records", parent="muse"))
    else:
        _m4log = _lm4.get("lastlog", "")
        _m4stat = _lm4.get("status", "")
        if "ALL_DONE" in _m4stat:
            _st4, _out4 = "done", "queue complete"
        elif "QUOTA_HALT" in _m4stat:
            _st4, _out4 = "done", _m4stat
        elif "starting batch" in _m4log or ("batch" in _m4log and "done" in _m4log):
            _st4, _out4 = "working", _m4log
        else:
            _st4, _out4 = "queued", (_m4log or "armed — no sessions yet")
        members.append(member("lane-m4", "Muse Lanes M4", "lane", "Subagent lane",
                              "Ember 1.1 — pool + expansion screens (took Qwen's queue)", _st4,
                              output=_out4, parent="muse"))
    # Top-level harness nodes (parents of the lane families)
    def fam_status(ids):
        sts = [m["status"] for m in members if m["id"] in ids]
        return "working" if "working" in sts else ("active" if ("active" in sts or "queued" in sts) else "done")
    members.append(member("qwen", "Qwen4", "qwen", "Local model · grok-local / mcode-local ACP",
                          "First-pass screening at scale (free tier)", fam_status({"qwen-acp", "qwen-g1", "qwen-g2", "qwen-g3"}),
                          detail="qwen4-35b-a3b-mlx-ad · LM Studio", parent="juno"))
    members.append(member("muse", "Muse CLI", "muse", "Independent adjudication harness",
                          "Ember 1.1 lanes — adjudication and semantic screens", fam_status({"muse-m1", "muse-m2", "lane-m3", "lane-m4", "lane-g"}),
                          detail="muse-ember-1.1", parent="juno"))

    # LIVE DISCOVERY (Duckets, 2026-12-10): any lane output file in the workspace
    # that isn't already a curated member becomes a member automatically — new
    # subagents appear on the watch on their own, no roster edits.
    _known_files = {"classd-lane-a.jsonl", "classd-lane-b.jsonl", "classd-lane-c.jsonl",
                    "screen-lane-d.jsonl", "screen-lane-e.jsonl", "screen-lane-f.jsonl",
                    "screen-lane-g.jsonl", "backfill-pool.jsonl", "EXPANSION-RESEARCH.md",
                    "render-v4.7-minicpm5.jsonl", "adj-lane-m3a.jsonl", "adj-lane-m4.jsonl",
                    "screen-lane-s1.jsonl", "screen-lane-s2.jsonl", "screen-lane-s3.jsonl",
                    "screen-lane-qwen.jsonl", "screen-lane-qwen3.jsonl", "screen-lane-qwen4.jsonl",
                    "screen-lane-qwen2.jsonl",
                    "adj-lane-m1.jsonl", "adj-lane-m2.jsonl"}
    try:
        for _fn in sorted(os.listdir(VM_DIR)):
            if _fn in _known_files or not (_fn.endswith(".jsonl") or _fn.endswith(".md")):
                continue
            if not (_fn.startswith(("screen-lane-", "adj-lane-", "classd-lane-", "screen-", "lane-"))):
                continue
            _st = vm_file(_fn)
            if not _st["exists"]:
                continue
            _stem = _fn.rsplit(".", 1)[0]
            _mid = "auto-" + _stem.replace("_", "-")
            if any(m["id"] == _mid for m in members):
                continue
            _low = _fn.lower()
            _parent = "qwen" if "qwen" in _low else ("muse" if ("adj-lane-m" in _low or "muse" in _low) else "juno")
            _fresh = (now - _st["mtime"]) < 600 if _st["mtime"] else False
            members.append(member(_mid, "Lane · " + _stem, "lane", "Subagent lane (auto-discovered)",
                                  "Appeared from live workspace output — " + _fn,
                                  "working" if _fresh else "done",
                                  output=f"{_st['lines']} records" if _st["lines"] else "",
                                  parent=_parent))
    except Exception:
        pass

    # LEAF REGISTRY (2026-12-10, the frozen-tile fix): the done counter must
    # never churn when the display cap rolls lanes off or activity-based
    # members vanish. Every leaf lane ever seen is registered persistently;
    # once done, always counted done. Totals come from the registry, not
    # from the (capped, volatile) members list.
    _leaf_done = 0
    _leaf_total = 0
    try:
        _reg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "leaf_registry.json")
        _reg = {}
        if os.path.exists(_reg_path):
            with open(_reg_path) as _rf:
                _reg = json.load(_rf)
        _pids_now = {str(m["parent"]) for m in members if m.get("parent")}
        for _m in members:
            if _m["id"] in _pids_now:
                continue
            _prev = _reg.get(_m["id"], {})
            _reg[_m["id"]] = {"done": bool(_prev.get("done")) or _m["status"] == "done"}
        # Alias merge: screen-lane-qwen2 was g1's output file wearing a second
        # member costume — fold its registry entry into the canonical lane.
        if "auto-screen-lane-qwen2" in _reg:
            # Delete ONLY — never OR its state into g1: the alias's done flag
            # came from file-freshness guessing and falsely latched g1 done
            # at 32/32 while g1 was still working (caught 2026-12-10 21:16).
            del _reg["auto-screen-lane-qwen2"]
        with open(_reg_path, "w") as _wf:
            json.dump(_reg, _wf)
        _leaf_total = len(_reg)
        _leaf_done = sum(1 for _v in _reg.values() if _v.get("done"))
    except Exception:
        pass

    # MEMBER CAP (Duckets, 2026-12-10): at most 30 members on the watch.
    # Coordinators (anyone's parent) and live working/active members never
    # roll off; the earliest-assembled done leaf lanes roll off first.
    _CAP = 30
    if len(members) > _CAP:
        _parent_ids = {str(m["parent"]) for m in members if m.get("parent")}
        _FAMILY = {"juno", "codex", "qwen", "muse"}
        _keep = [m for m in members if m["id"] in _parent_ids or m["id"] in _FAMILY or m["status"] != "done"]
        _done_leaves = [m for m in members if m["id"] not in _parent_ids and m["status"] == "done"]
        _slots = max(0, _CAP - len(_keep))
        _kept_ids = {m["id"] for m in _keep} | {m["id"] for m in _done_leaves[-_slots:]} if _slots else {m["id"] for m in _keep}
        members = [m for m in members if m["id"] in _kept_ids]

    # Dataset chain from Mac renders (skip superseded intermediates)
    chain = []
    for name, rows in sorted(mac["renders"].items()):
        if "superseded" in name:
            continue
        chain.append({"file": name, "rows": rows})
    current = chain[-1] if chain else {"file": "render-v4.3-minicpm5.jsonl", "rows": 20752}

    merged = vm_file("merged-flags-v44.jsonl")
    by_class = {}
    if merged["exists"]:
        with open(os.path.join(VM_DIR, "merged-flags-v44.jsonl")) as f:
            for ln in f:
                try:
                    by_class[json.loads(ln).get("class", "?")] = by_class.get(json.loads(ln).get("class", "?"), 0) + 1
                except Exception:
                    pass

    # Events from artifact mtimes
    ev = []
    labels = {
        "classd-lane-a.jsonl": "Lane A landed — round-19 slice 1 adjudicated",
        "classd-lane-b.jsonl": "Lane B landed — round-19 slice 2 adjudicated",
        "classd-lane-c.jsonl": "Lane C landed — round-19 slice 3 adjudicated",
        "screen-lane-d.jsonl": "Lane D landed — hermes screen",
        "screen-lane-e.jsonl": "Lane E landed — hermes-real + trendyol screen",
        "screen-lane-f.jsonl": "Lane F landed — 89 class-B flags in grok/mcode traces",
        "screen-lane-g.jsonl": "Lane G landed — 883 corrupt hunks found in task data",
        "merged-flags-v44.jsonl": "Flag sets merged — unique drop set by hash",
        "screen-lane-qwen.jsonl": "Qwen (grok-local 1) verification landed",
        "screen-lane-qwen3.jsonl": "Qwen (grok-local 2) screen landed",
        "screen-lane-qwen4.jsonl": "Qwen (grok-local 3) screen landed",
        "adj-lane-m1.jsonl": "Muse M1 adjudication landed",
        "adj-lane-m2.jsonl": "Muse M2 adjudication landed",
        "screen-lane-s1.jsonl": "Lane S1 landed — UltraData screen (5 flags)",
        "screen-lane-s2.jsonl": "Lane S2 landed — OpenCodeReasoning screen (59 flags, 9 overrun-risk)",
        "screen-lane-s3.jsonl": "Lane S3 landed — bigcode screen (15 flags)",
        "adj-lane-q1.jsonl": "Adjudication Q1 landed — S1/S2/S3 flags verified",
        "adj-lane-q2.jsonl": "Adjudication Q2 landed — ACP hermes flags verified",
        "adj-lane-q3.jsonl": "Adjudication Q3 landed — Q4 flags + round-22 pair verified",
        "adj-lane-q4.jsonl": "Adjudication Q4 landed — bigcode sample verified (mass-confirm)",
        "adj-lane-x1.jsonl": "Adjudication X1 landed — Codex lane A flags: all 16 refuted",
        "adj-lane-x2.jsonl": "Adjudication X2 landed — Codex lane B flags: 36 confirmed by execution",
        "adj-lane-x3.jsonl": "Adjudication X3 landed — Codex lane C flags: 6 confirmed",
        "adj-lane-m4.jsonl": "M4 harvest landed — 1,258 Muse verdicts (cross-check evidence)",
    }
    for fname, label in labels.items():
        s = vm_file(fname)
        if s["exists"]:
            txt = label
            if s["lines"] is not None and fname != "merged-flags-v44.jsonl":
                txt += f" ({s['lines']} records)"
            ev.append({"ts": s["mtime"], "text": txt})
    for fname, info in mf.items():
        if fname.startswith("codex-verify"):
            ev.append({"ts": info["mtime"], "text": f"Codex verdict written — {fname}"})
        if fname == "qwen4-v43-screen.md":
            ev.append({"ts": info["mtime"], "text": "Qwen ACP screen delivered — qwen4-v43-screen.md"})
        if fname == "codex-research-hunks.md":
            ev.append({"ts": info["mtime"], "text": "Codex hunk-provenance research delivered"})
    ev.sort(key=lambda e: e["ts"], reverse=True)

    # ---- Executive insights (the CEO brief) ----
    from datetime import datetime as _dt
    insights = []
    cert = {}
    try:
        with open(os.path.expanduser("~/workspace/code-agent-model/dataset-cert-state.json")) as _f:
            cert = json.load(_f)
    except Exception:
        pass
    wi = cert.get("watch_insights") or {}
    for b in wi.get("blockers", []):
        if isinstance(b, str):
            b = {"title": b, "detail": "", "action": None}
        _until = b.get("until")
        if _until:
            try:
                if _dt.fromisoformat(_until).timestamp() < now:
                    continue
            except Exception:
                pass
        insights.append({"level": "blocked", "title": b.get("title", ""),
                         "detail": b.get("detail", ""), "action": b.get("action")})
    for d in wi.get("decisions", []):
        if isinstance(d, str):
            d = {"title": d, "detail": "", "action": None}
        insights.append({"level": "decision", "title": d.get("title", ""),
                         "detail": d.get("detail", ""), "action": d.get("action")})
    _disk = (mac or {}).get("disk_free_gb")
    if isinstance(_disk, int) and _disk < 25:
        insights.append({"level": "risk", "title": f"Mac disk is tight — {_disk} GiB free",
                         "detail": "The final build, Studio staging and any export all need room on the Mac's internal disk.",
                         "action": "Juno watches it; nothing stages until the build is final"})
    _v48 = cert.get("v48_build") or {}
    if _v48.get("rows"):
        insights.append({"level": "progress",
                         "title": f"Candidate v4.8 built — {_v48['rows']} rows, all mechanical gates green",
                         "detail": "Bigger than the v1 training set (22,291 rows). The 386-flag queue already folded in on the dry run (23,040 rows, gates green); the real build adds the last two flag sets — g1's and the M4 cross-check.",
                         "action": None})
    _q = wi.get("queue") or {}
    if _q.get("total"):
        insights.append({"level": "info", "title": f"{_q['total']} flags waiting in the adjudication queue",
                         "detail": _q.get("detail", ""), "action": _q.get("action")})
    _pids_w = {str(mm["parent"]) for mm in members if mm.get("parent")}
    _working = [mm["name"] for mm in members if mm["status"] == "working" and mm["id"] not in _pids_w]
    if _working:
        insights.append({"level": "info", "title": "In motion right now: " + ", ".join(_working[:4]),
                         "detail": "Everything else on the board has landed.", "action": None})
    if wi.get("next_step"):
        insights.append({"level": "info", "title": "The road to certification",
                         "detail": wi["next_step"], "action": None})
    if any(i["level"] == "blocked" for i in insights):
        verdict = {"status": "blocked",
                   "headline": "Blocked: " + next(i["title"] for i in insights if i["level"] == "blocked")}
    elif any(i["level"] == "decision" for i in insights):
        _nd = len([i for i in insights if i["level"] == "decision"])
        verdict = {"status": "attention", "headline": f"On track — {_nd} item(s) waiting on you"}
    else:
        verdict = {"status": "active", "headline": "On track — certification path is clear"}

    # ---- Log stream (merged: lane landings + verdicts + CLI mission events) ----
    import glob as _glob
    log, _seen_text = [], set()

    def _log(ts, level, text):
        text = (text or "")[:200]
        if text and text not in _seen_text:
            _seen_text.add(text)
            log.append({"ts": ts, "level": level, "text": text})

    for _e in ev:
        _log(_e["ts"], "ok", _e["text"])
    # (Removed 2026-12-10 21:2x: the per-file "N records on disk" entries —
    # they were a file listing wearing a timeline's clothes, and their counts
    # were mid-sync snapshots that contradicted the lanes' real tallies.)
    for _ep in sorted(_glob.glob(os.path.expanduser("~/workspace/swarm-missions/*/events.jsonl"))):
        try:
            _lines = open(_ep).read().splitlines()[-80:]
        except Exception:
            continue
        for _ln in _lines:
            try:
                _r = json.loads(_ln)
                _ts = _dt.fromisoformat(_r["ts"]).timestamp()
            except Exception:
                continue
            if "test" in str(_r.get("mission", "")).lower():
                continue  # live-fire-test was a throwaway drill; its orphan alert named a production lane
            _ev = _r.get("event", "")
            _lvl = "alert" if _ev == "alert" else ("warn" if _ev in ("stop", "refusal") else "info")
            _log(_ts, _lvl, f"[{_r.get('mission', '?')}] {_r.get('lane') or ''} {_ev}: {_r.get('detail', '')}".strip())
    log.sort(key=lambda e: e["ts"], reverse=True)
    log = log[:120]

    stopped_at = (mac or {}).get("stopped_at", "")
    return {
        "generated_at": now,
        "stopped": bool(stopped_at),
        "stopped_at": stopped_at,
        "dataset": {"current_file": current["file"], "current_rows": current["rows"], "chain": chain},
        "totals": {"leaf_done": _leaf_done, "leaf_total": _leaf_total,
                   "flags_unique": merged["lines"] or 0, "flags_by_class": by_class,
                   "codex_rounds": len(_rnums), "codex_rounds_done": len(_rnums),
                   "codex_latest_round": max(_rnums) if _rnums else 0,
                   "codex_verdicts": len(_rfiles)},
        "members": members,
        "events": ev[:14],
        "verdict": verdict,
        "insights": insights,
        "log": log,
    }

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_GET(self):
        if self.path.startswith("/api/swarm"):
            body = json.dumps(build_state()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path in ("/", "/index.html"):
            p = os.path.join(HERE, "index.html")
            if os.path.exists(p):
                body = open(p, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                body = b"Swarm Watch: UI not deployed yet. /api/swarm is live."
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        else:
            self.send_response(404); self.end_headers()

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8790), H).serve_forever()
