#!/usr/bin/env python3
"""For rows missing in replica, count transaction_ids per app_id (descending)."""

import argparse
import json
from collections import defaultdict
from pathlib import Path


def collect(batch_dir: Path, section: str) -> tuple[dict[str, set[str]], int]:
    """Return {app_id: {transaction_id, ...}} and the raw row count for a section."""
    by_app: dict[str, set[str]] = defaultdict(set)
    raw_rows = 0
    for path in sorted(batch_dir.glob("databaseLogs_batch_*.json")):
        with path.open() as f:
            data = json.load(f)
        rows = data.get(section, {}).get("rowsMissingInReplica") or []
        raw_rows += len(rows)
        for row in rows:
            app_id = row.get("app_id") or "<no app_id>"
            tx_id = row.get("transaction_id") or row.get("id")
            by_app[app_id].add(tx_id)
    return by_app, raw_rows


def report(title: str, by_app: dict[str, set[str]], raw_rows: int) -> None:
    print(f"=== {title} (missing in replica) ===")
    print(f"raw row count: {raw_rows:,}  |  unique transaction_ids: "
          f"{sum(len(v) for v in by_app.values()):,}  |  distinct app_ids: {len(by_app):,}")
    rows = sorted(by_app.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    app_w = max((len(a) for a, _ in rows), default=6)
    print(f"  {'app_id'.ljust(app_w)}  count")
    for app_id, tx_ids in rows:
        print(f"  {app_id.ljust(app_w)}  {len(tx_ids):,}")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--batches-dir", default=str(Path.cwd() / "outputs" / "batches"),
                        help="Directory containing databaseLogs_batch_*.json (default: ./outputs/batches)")
    args = parser.parse_args()

    batch_dir = Path(args.batches_dir)
    if not sorted(batch_dir.glob("databaseLogs_batch_*.json")):
        raise SystemExit(f"No batch files found in {batch_dir}")

    for section in ("transactions", "audits"):
        by_app, raw_rows = collect(batch_dir, section)
        report(section, by_app, raw_rows)


if __name__ == "__main__":
    main()
