#!/usr/bin/env python3
"""Find the time window covered by the replica comparison across all batches.

Looks at every row in every batch (rowsMissingInPrimary, rowsMissingInReplica,
columnDiffs) and reports the min/max of the timestamp fields, both overall and
per bucket.
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

TS_FIELDS = ("created_at", "updated_at", "event_time", "completed_at", "decision_at")


def parse_ts(s):
    if not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


class Window:
    __slots__ = ("lo", "hi", "n")

    def __init__(self):
        self.lo = None
        self.hi = None
        self.n = 0

    def add(self, ts):
        if ts is None:
            return
        self.n += 1
        if self.lo is None or ts < self.lo:
            self.lo = ts
        if self.hi is None or ts > self.hi:
            self.hi = ts

    def merge(self, other):
        if other.lo is not None:
            self.add(other.lo)
        if other.hi is not None:
            self.add(other.hi)

    def fmt(self):
        if self.lo is None:
            return "(no timestamps found)"
        span = self.hi - self.lo
        return f"{self.lo.isoformat()}  →  {self.hi.isoformat()}   (span: {span})"


def scan_rows(rows, by_field: dict[str, Window]) -> None:
    for row in rows:
        if not isinstance(row, dict):
            continue
        for f in TS_FIELDS:
            ts = parse_ts(row.get(f))
            if ts is not None:
                by_field[f].add(ts)


def scan_diff_rows(rows, by_field: dict[str, Window]) -> None:
    """columnDiffs entries wrap {primary: {...}, replica: {...}, diff: {...}}."""
    for row in rows:
        if not isinstance(row, dict):
            continue
        for side in ("primary", "replica"):
            inner = row.get(side)
            if isinstance(inner, dict):
                for f in TS_FIELDS:
                    ts = parse_ts(inner.get(f))
                    if ts is not None:
                        by_field[f].add(ts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--batches-dir", default=str(Path.cwd() / "outputs" / "batches"),
                        help="Directory containing databaseLogs_batch_*.json (default: ./outputs/batches)")
    args = parser.parse_args()

    batch_dir = Path(args.batches_dir)
    batch_files = sorted(batch_dir.glob("databaseLogs_batch_*.json"))
    if not batch_files:
        raise SystemExit(f"No batch files found in {batch_dir}")

    sections = ("transactions", "audits")
    buckets = ("rowsMissingInPrimary", "rowsMissingInReplica", "columnDiffs")

    per_bucket: dict[tuple[str, str], dict[str, Window]] = {
        (s, b): {f: Window() for f in TS_FIELDS} for s in sections for b in buckets
    }

    for path in batch_files:
        with path.open() as f:
            data = json.load(f)
        for section in sections:
            payload = data.get(section) or {}
            for bucket in buckets:
                rows = payload.get(bucket) or []
                target = per_bucket[(section, bucket)]
                if bucket == "columnDiffs":
                    scan_diff_rows(rows, target)
                else:
                    scan_rows(rows, target)

    overall = {f: Window() for f in TS_FIELDS}
    for windows in per_bucket.values():
        for f, w in windows.items():
            overall[f].merge(w)

    print("=== Overall window across all batches, sections, and buckets ===")
    for f in TS_FIELDS:
        print(f"  {f:13s}  {overall[f].fmt()}")
    print()

    print("=== Per section / bucket ===")
    for section in sections:
        for bucket in buckets:
            print(f"\n  [{section}.{bucket}]")
            for f in TS_FIELDS:
                w = per_bucket[(section, bucket)][f]
                print(f"    {f:13s}  {w.fmt()}   (rows with field: {w.n:,})")


if __name__ == "__main__":
    main()
