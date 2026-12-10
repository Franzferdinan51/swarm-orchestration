#!/usr/bin/env python3
"""Print a standard swarm lane brief. Fill the bracketed parts per job.

Usage: lane_brief.py "Lane D" "hermes source rows" "screen-lane-d.jsonl"
"""
import sys

TEMPLATE = """TASK: {name} — {slice_desc}. Work fast; sibling lanes run in parallel on other slices. Accuracy matters as much as speed: flag only what the item's own evidence proves.

TARGET: {target} — verify its sha256 against the supplied digest BEFORE screening. Address items by PHYSICAL LF line number only (never splitlines semantics).

YOUR SLICE: {slice_desc}. Enumerate it yourself.

SCREEN each item's full content against the taxonomy and keep rules in the job brief (attached separately — defect classes, and what must NOT be flagged: resolved retries, self-identified examples, figures that reconcile).

For every FLAG record: physical line, sha256 of the raw line bytes, source, class, evidence (claim + contradicting evidence, ~200 chars each). Cleared items need no record.

OUTPUT: ~/workspace/code-agent-model/{out} (flags only) + a final summary: items screened, flags by class, and which runner actually did the work (session evidence where a harness ran). Do NOT modify the target. Do NOT message the user."""

def main():
    if len(sys.argv) != 4:
        print(__doc__); sys.exit(2)
    name, slice_desc, out = sys.argv[1], sys.argv[2], sys.argv[3]
    target = "[path + row count + sha256 of the target file]"
    print(TEMPLATE.format(name=name, slice_desc=slice_desc, out=out, target=target))

if __name__ == "__main__":
    main()
