#!/usr/bin/env python3
"""Count rows missing in primary vs replica across all batch JSON files."""

import argparse
import json
from collections import defaultdict
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--batches-dir", default=str(Path.cwd() / "outputs" / "batches"),
                        help="Directory containing databaseLogs_batch_*.json (default: ./outputs/batches)")
    args = parser.parse_args()

    batch_dir = Path(args.batches_dir)
    batch_files = sorted(batch_dir.glob("databaseLogs_batch_*.json"))
    if not batch_files:
        raise SystemExit(f"No batch files found in {batch_dir}")

    totals: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    per_file_rows = []

    for path in batch_files:
        with path.open() as f:
            data = json.load(f)

        file_row = {"file": path.name}
        for section, payload in data.items():
            if not isinstance(payload, dict):
                continue
            for bucket in ("rowsMissingInPrimary", "rowsMissingInReplica"):
                rows = payload.get(bucket) or []
                count = len(rows)
                totals[section][bucket] += count
                file_row[f"{section}.{bucket}"] = count
        per_file_rows.append(file_row)

    headers = ["file"] + sorted(
        {k for row in per_file_rows for k in row.keys() if k != "file"}
    )
    col_w = {h: max(len(h), max((len(str(r.get(h, ""))) for r in per_file_rows), default=0)) for h in headers}
    print("Per-batch breakdown:")
    print("  " + "  ".join(h.ljust(col_w[h]) for h in headers))
    for row in per_file_rows:
        print("  " + "  ".join(str(row.get(h, "")).ljust(col_w[h]) for h in headers))

    print()
    print("Per-section totals:")
    grand_primary = 0
    grand_replica = 0
    for section in sorted(totals):
        p = totals[section]["rowsMissingInPrimary"]
        r = totals[section]["rowsMissingInReplica"]
        grand_primary += p
        grand_replica += r
        print(f"  {section}: missing in primary = {p:,}, missing in replica = {r:,}")

    print()
    print("Grand totals across all sections and batches:")
    print(f"  Total missing in primary: {grand_primary:,}")
    print(f"  Total missing in replica: {grand_replica:,}")


if __name__ == "__main__":
    main()
