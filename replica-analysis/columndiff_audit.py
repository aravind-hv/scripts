#!/usr/bin/env python3
"""Audit columnDiffs across all batches.

For every (section, column) pair, counts how many rows show a diff and what
kind (added / deleted / changed). Supports an ignore-list for known/intended
divergences so the residual "real" diffs surface cleanly.

Examples:
  # full report
  python3 columndiff_audit.py

  # ignore some known-intended columns
  python3 columndiff_audit.py --ignore workflow_version status_history

  # load ignores from a file (one name per line, '#' for comments)
  python3 columndiff_audit.py --ignore-file ignored_columns.txt

  # show 3 sample diff values per column
  python3 columndiff_audit.py --show-samples 3

  # dump rows that still have at least one non-ignored diff
  python3 columndiff_audit.py --ignore workflow_version --out flagged.json

  # custom batch directory
  python3 columndiff_audit.py --batches-dir /path/to/outputs/batches
"""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def classify(diff_key: str, diff_value):
    """Return (canonical_column_name, kind) for a top-level diff entry.

    kind is one of: 'added', 'deleted', 'changed'.
    json-diff suffixes the key with __added / __deleted; otherwise the value
    is the modified value (scalar {__old,__new}, nested dict, or array-diff).
    """
    if diff_key.endswith("__added"):
        return diff_key[: -len("__added")], "added"
    if diff_key.endswith("__deleted"):
        return diff_key[: -len("__deleted")], "deleted"
    return diff_key, "changed"


def shorten(v, n=120):
    s = json.dumps(v, default=str)
    return s if len(s) <= n else s[: n - 3] + "..."


def load_ignores(args) -> set[str]:
    ignored: set[str] = set()
    for c in args.ignore or []:
        ignored.add(c.strip())
    if args.ignore_file:
        for line in Path(args.ignore_file).read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                ignored.add(line)
    return ignored


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--batches-dir", default=str(Path.cwd() / "outputs" / "batches"),
                        help="Directory containing databaseLogs_batch_*.json (default: ./outputs/batches)")
    parser.add_argument("--ignore", nargs="*", help="Column names to treat as intended (no flagging).")
    parser.add_argument("--ignore-file", help="File of ignore-list column names, one per line.")
    parser.add_argument("--show-samples", type=int, default=0, help="Sample diff values to print per column.")
    parser.add_argument("--top", type=int, default=20, help="Top-N columns to show per section.")
    parser.add_argument("--sections", nargs="*", default=["transactions", "audits"], help="Sections to scan.")
    parser.add_argument("--out", help="Write flagged rows (rows with >=1 non-ignored diff) to this JSON file.")
    args = parser.parse_args()

    ignored = load_ignores(args)

    totals_per_section: dict[str, int] = defaultdict(int)
    counts: dict[tuple[str, str, str], int] = defaultdict(int)
    samples: dict[tuple[str, str], list] = defaultdict(list)
    rows_only_ignored: dict[str, int] = defaultdict(int)
    rows_with_flagged: dict[str, int] = defaultdict(int)
    flagged_out: dict[str, list] = defaultdict(list)

    batch_dir = Path(args.batches_dir)
    batch_files = sorted(batch_dir.glob("databaseLogs_batch_*.json"))
    if not batch_files:
        raise SystemExit(f"No batch files in {batch_dir}")

    for path in batch_files:
        with path.open() as f:
            data = json.load(f)
        for section in args.sections:
            for entry in data.get(section, {}).get("columnDiffs", []):
                diff = entry.get("diff") or {}
                if not isinstance(diff, dict):
                    continue
                totals_per_section[section] += 1
                flagged_cols = []
                for k, v in diff.items():
                    col, kind = classify(k, v)
                    counts[(section, col, kind)] += 1
                    if args.show_samples and len(samples[(section, col)]) < args.show_samples:
                        samples[(section, col)].append((kind, v))
                    if col not in ignored:
                        flagged_cols.append((col, kind))

                if flagged_cols:
                    rows_with_flagged[section] += 1
                    if args.out:
                        flagged_out[section].append({
                            "primary_id": (entry.get("primary") or {}).get("id"),
                            "replica_id": (entry.get("replica") or {}).get("id"),
                            "app_id": (entry.get("replica") or entry.get("primary") or {}).get("app_id"),
                            "transaction_id": (entry.get("replica") or entry.get("primary") or {}).get("transaction_id"),
                            "flagged_columns": flagged_cols,
                            "diff": diff,
                        })
                else:
                    rows_only_ignored[section] += 1

    print("Ignore list:")
    if ignored:
        for c in sorted(ignored):
            print(f"  - {c}")
    else:
        print("  (empty)")
    print()

    for section in args.sections:
        total = totals_per_section[section]
        print(f"=== {section} ===")
        print(f"  columnDiffs rows scanned: {total:,}")
        print(f"  rows whose only diffs are IGNORED columns: {rows_only_ignored[section]:,}")
        print(f"  rows with at least one FLAGGED (non-ignored) diff: {rows_with_flagged[section]:,}")
        print()

        col_summary: dict[str, dict[str, int]] = defaultdict(lambda: {"added": 0, "deleted": 0, "changed": 0})
        for (sec, col, kind), n in counts.items():
            if sec != section:
                continue
            col_summary[col][kind] += n

        rows = sorted(col_summary.items(), key=lambda kv: -(sum(kv[1].values())))
        col_w = max((len(c) for c, _ in rows), default=12)
        print(f"  {'column'.ljust(col_w)}  {'total':>8}  {'added':>8}  {'deleted':>8}  {'changed':>8}  {'flag?':>6}")
        for col, by_kind in rows[: args.top]:
            tot = sum(by_kind.values())
            flag = " " if col in ignored else "FLAG"
            print(f"  {col.ljust(col_w)}  {tot:>8,}  {by_kind['added']:>8,}  {by_kind['deleted']:>8,}  {by_kind['changed']:>8,}  {flag:>6}")
        if len(rows) > args.top:
            print(f"  ... and {len(rows) - args.top} more columns")

        if args.show_samples:
            print()
            print(f"  -- samples (--show-samples {args.show_samples}) --")
            for col, _ in rows[: args.top]:
                if col in ignored:
                    continue
                ss = samples.get((section, col), [])
                if not ss:
                    continue
                print(f"  {col}:")
                for kind, v in ss:
                    print(f"    [{kind}] {shorten(v)}")
        print()

    if args.out:
        path = Path(args.out)
        path.write_text(json.dumps(flagged_out, default=str, indent=2))
        total_flagged = sum(len(v) for v in flagged_out.values())
        print(f"Wrote {total_flagged:,} flagged rows to {path}")


if __name__ == "__main__":
    main()
