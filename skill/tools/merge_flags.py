#!/usr/bin/env python3
"""Merge swarm lane flag files into one deduped drop/flag set.

Usage: merge_flags.py <flagfile.jsonl> [more.jsonl ...] [--out merged.jsonl]

Each input line is a JSON object with at least: line, sha256, source, class, evidence.
Dedupes by raw-line sha256. Prints per-file counts, the unique total, and the
cross-confirmation list (hashes flagged by 2+ files = independently verified).
"""
import json, sys, collections

def main():
    argv = sys.argv[1:]
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__); sys.exit(2)
    by_hash = {}
    per_file = collections.Counter()
    flagged_by = collections.defaultdict(set)
    for path in args:
        name = path.rsplit("/", 1)[-1]
        with open(path) as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                rec = json.loads(ln)
                h = rec.get("sha256")
                if not h:
                    continue
                per_file[name] += 1
                flagged_by[h].add(name)
                if h not in by_hash:
                    rec = dict(rec)
                    rec["flagged_by"] = [name]
                    by_hash[h] = rec
                else:
                    if name not in by_hash[h]["flagged_by"]:
                        by_hash[h]["flagged_by"].append(name)
    print("per-file flags:")
    for name, n in per_file.most_common():
        print(f"  {name}: {n}")
    print(f"unique flags (by raw-line sha256): {len(by_hash)}")
    cross = {h: fs for h, fs in flagged_by.items() if len(fs) >= 2}
    print(f"cross-confirmed (2+ files): {len(cross)}")
    for h, fs in sorted(cross.items()):
        rec = by_hash[h]
        print(f"  line {rec.get('line')} [{rec.get('source')}] class {rec.get('class')} <- {', '.join(sorted(fs))}")
    by_class = collections.Counter(r.get("class") for r in by_hash.values())
    print("unique flags by class:", dict(by_class))
    if out:
        with open(out, "w") as f:
            for rec in sorted(by_hash.values(), key=lambda r: r.get("line", 0)):
                f.write(json.dumps(rec) + "\n")
        print(f"wrote {out}")

if __name__ == "__main__":
    main()
