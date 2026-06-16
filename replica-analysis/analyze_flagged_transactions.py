#!/usr/bin/env python3
"""Analyze the residual (flagged) transaction columnDiffs.

Builds on columndiff_audit.py: for transactions that still differ after
ignoring known-intended columns, this script:

  1. Groups rows by 'diff signature' (the sorted set of flagged columns).
  2. For each signature, shows direction — primary→null, null→replica, or
     both-non-null-but-different — to indicate which side carries the change.
  3. For scalar __old/__new diffs, counts (__old, __new) transitions per
     column.
  4. App-id / workflow-id concentration among the flagged rows.

CLI mirrors columndiff_audit.py for ignores; takes --batches-dir like the rest.
"""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def classify_key(k: str):
    if k.endswith("__added"):
        return k[: -len("__added")], "added"
    if k.endswith("__deleted"):
        return k[: -len("__deleted")], "deleted"
    return k, "changed"


def load_ignores(args):
    ignored = set()
    for c in args.ignore or []:
        ignored.add(c.strip())
    if args.ignore_file:
        for line in Path(args.ignore_file).read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                ignored.add(line)
    return ignored


def direction(v):
    """For a json-diff scalar entry {__old, __new}, return one of:
       'primary->null', 'null->replica', 'both-different', or 'complex'."""
    if isinstance(v, dict) and "__old" in v and "__new" in v:
        old, new = v["__old"], v["__new"]
        if (old not in (None, "")) and (new in (None, "")):
            return "primary->null"
        if (old in (None, "")) and (new not in (None, "")):
            return "null->replica"
        return "both-different"
    return "complex"


def shorten(v, n=80):
    s = json.dumps(v, default=str)
    return s if len(s) <= n else s[: n - 3] + "..."


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--batches-dir", default=str(Path.cwd() / "outputs" / "batches"),
                   help="Directory containing databaseLogs_batch_*.json (default: ./outputs/batches)")
    p.add_argument("--ignore", nargs="*", default=["workflow_version", "status_history"],
                   help="Columns considered intended divergences (default: workflow_version status_history).")
    p.add_argument("--ignore-file", help="File of ignore-list column names.")
    p.add_argument("--top-signatures", type=int, default=10, help="Show top-N diff signatures.")
    p.add_argument("--top-transitions", type=int, default=10, help="Show top-N __old→__new transitions per scalar column.")
    p.add_argument("--out", help="Write per-row flagged records to this JSON file.")
    args = p.parse_args()

    ignored = load_ignores(args)

    batch_dir = Path(args.batches_dir)
    batch_files = sorted(batch_dir.glob("databaseLogs_batch_*.json"))
    if not batch_files:
        raise SystemExit(f"No batch files in {batch_dir}")

    flagged_rows = []
    for path in batch_files:
        with path.open() as f:
            data = json.load(f)
        for entry in data.get("transactions", {}).get("columnDiffs", []):
            diff = entry.get("diff") or {}
            if not isinstance(diff, dict):
                continue
            flagged = {}
            for k, v in diff.items():
                col, _ = classify_key(k)
                if col in ignored:
                    continue
                flagged[k] = v
            if flagged:
                flagged_rows.append({
                    "primary": entry.get("primary") or {},
                    "replica": entry.get("replica") or {},
                    "flagged": flagged,
                })

    print(f"Flagged transactions: {len(flagged_rows):,}")
    print(f"Ignore list applied: {sorted(ignored)}")
    print()

    signatures = Counter()
    for r in flagged_rows:
        cols = tuple(sorted({classify_key(k)[0] for k in r["flagged"]}))
        signatures[cols] += 1

    print(f"=== Diff signatures (sorted column sets), top {args.top_signatures} ===")
    print(f"  Total distinct signatures: {len(signatures):,}")
    print()
    for cols, n in signatures.most_common(args.top_signatures):
        print(f"  [{n:>4}]  {', '.join(cols)}")
    rest = sum(n for _, n in signatures.most_common()[args.top_signatures:])
    if rest:
        print(f"  [{rest:>4}]  (other {len(signatures) - args.top_signatures} signatures)")
    print()

    col_dirs = defaultdict(Counter)
    col_kinds = defaultdict(Counter)
    col_transitions = defaultdict(Counter)

    for r in flagged_rows:
        for k, v in r["flagged"].items():
            col, kind = classify_key(k)
            col_kinds[col][kind] += 1
            if kind == "changed":
                col_dirs[col][direction(v)] += 1
                if isinstance(v, dict) and "__old" in v and "__new" in v:
                    old, new = v["__old"], v["__new"]
                    if (old is None or isinstance(old, (str, int, float, bool))) and \
                       (new is None or isinstance(new, (str, int, float, bool))):
                        col_transitions[col][(json.dumps(old, default=str), json.dumps(new, default=str))] += 1

    print("=== Per-column direction + kind summary ===")
    rows = sorted(col_kinds.items(), key=lambda kv: -sum(kv[1].values()))
    col_w = max((len(c) for c, _ in rows), default=12)
    print(f"  {'column'.ljust(col_w)}  {'rows':>5}  {'added':>5}  {'deleted':>7}  {'changed':>7}  {'p->null':>7}  {'null->r':>7}  {'both-diff':>9}  {'complex':>7}")
    for col, kc in rows:
        total = sum(kc.values())
        dc = col_dirs[col]
        print(f"  {col.ljust(col_w)}  {total:>5,}  {kc['added']:>5,}  {kc['deleted']:>7,}  {kc['changed']:>7,}  "
              f"{dc['primary->null']:>7,}  {dc['null->replica']:>7,}  {dc['both-different']:>9,}  {dc['complex']:>7,}")
    print()

    print(f"=== Top scalar (__old → __new) transitions per column (max {args.top_transitions} per column) ===")
    for col, _ in rows:
        trans = col_transitions[col]
        if not trans:
            continue
        print(f"  {col}:")
        for (old, new), n in trans.most_common(args.top_transitions):
            print(f"    [{n:>4}]  {shorten(json.loads(old))}  →  {shorten(json.loads(new))}")
        rest_t = sum(n for _, n in trans.most_common()[args.top_transitions:])
        if rest_t:
            print(f"    [{rest_t:>4}]  (other {len(trans) - args.top_transitions} transitions)")
    print()

    apps = Counter()
    workflows = Counter()
    statuses_primary = Counter()
    statuses_replica = Counter()
    for r in flagged_rows:
        rep = r["replica"]
        pri = r["primary"]
        apps[rep.get("app_id")] += 1
        workflows[rep.get("workflow_id")] += 1
        statuses_primary[pri.get("status")] += 1
        statuses_replica[rep.get("status")] += 1

    def show_counter(label, c, top=10):
        print(f"  {label} (top {top} of {len(c)}):")
        total = sum(c.values())
        for k, n in c.most_common(top):
            print(f"    {str(k):40s}  {n:>5,}  ({n/total:.1%})")
        rest = sum(n for _, n in c.most_common()[top:])
        if rest:
            print(f"    {'(other)':40s}  {rest:>5,}  ({rest/total:.1%})")

    print("=== Concentration among flagged transactions ===")
    show_counter("app_id", apps)
    show_counter("workflow_id", workflows)
    show_counter("primary status", statuses_primary)
    show_counter("replica status", statuses_replica)
    print()

    if args.out:
        out = []
        for r in flagged_rows:
            out.append({
                "app_id": r["replica"].get("app_id"),
                "transaction_id": r["replica"].get("transaction_id"),
                "primary_id": r["primary"].get("id"),
                "replica_id": r["replica"].get("id"),
                "workflow_id": r["replica"].get("workflow_id"),
                "primary_status": r["primary"].get("status"),
                "replica_status": r["replica"].get("status"),
                "flagged": r["flagged"],
            })
        Path(args.out).write_text(json.dumps(out, default=str, indent=2))
        print(f"Wrote {len(out):,} flagged transactions to {args.out}")


if __name__ == "__main__":
    main()
