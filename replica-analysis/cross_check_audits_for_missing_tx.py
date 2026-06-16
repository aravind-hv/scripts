#!/usr/bin/env python3
"""For transactions missing in primary, classify where their audit rows landed.

Each missing-in-primary (app_id, transaction_id) is cross-referenced against the
audits section's three buckets (rowsMissingInPrimary, rowsMissingInReplica,
columnDiffs). Reports raw counts only.
"""

import argparse
import json
from collections import Counter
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

    miss_tx_keys = set()
    audit_keys_by_bucket = {
        "audit_missing_in_primary": Counter(),
        "audit_missing_in_replica": Counter(),
        "audit_columnDiffs":         Counter(),
    }

    for path in batch_files:
        with path.open() as f:
            data = json.load(f)

        for r in data["transactions"]["rowsMissingInPrimary"]:
            miss_tx_keys.add((r.get("app_id"), r.get("transaction_id")))

        for r in data["audits"]["rowsMissingInPrimary"]:
            audit_keys_by_bucket["audit_missing_in_primary"][(r.get("app_id"), r.get("transaction_id"))] += 1
        for r in data["audits"]["rowsMissingInReplica"]:
            audit_keys_by_bucket["audit_missing_in_replica"][(r.get("app_id"), r.get("transaction_id"))] += 1
        for d in data["audits"]["columnDiffs"]:
            replica = d.get("replica") or d.get("primary") or {}
            audit_keys_by_bucket["audit_columnDiffs"][(replica.get("app_id"), replica.get("transaction_id"))] += 1

    print(f"Missing-in-primary transactions: {len(miss_tx_keys):,}")
    print()
    print("For each missing-in-primary (app_id, transaction_id), where did its audit rows land?")
    print("(A transaction can have multiple audit rows — we count audit-rows, not transactions.)")
    print()

    totals = {b: 0 for b in audit_keys_by_bucket}
    tx_with_only_diffs = 0
    tx_with_only_miss_primary = 0
    tx_with_mix = 0
    tx_with_no_audit = 0

    for k in miss_tx_keys:
        n_miss_p = audit_keys_by_bucket["audit_missing_in_primary"].get(k, 0)
        n_miss_r = audit_keys_by_bucket["audit_missing_in_replica"].get(k, 0)
        n_diff   = audit_keys_by_bucket["audit_columnDiffs"].get(k, 0)
        totals["audit_missing_in_primary"] += n_miss_p
        totals["audit_missing_in_replica"] += n_miss_r
        totals["audit_columnDiffs"]        += n_diff
        any_audit = n_miss_p + n_miss_r + n_diff
        if any_audit == 0:
            tx_with_no_audit += 1
        elif n_diff > 0 and n_miss_p == 0 and n_miss_r == 0:
            tx_with_only_diffs += 1
        elif n_miss_p > 0 and n_diff == 0 and n_miss_r == 0:
            tx_with_only_miss_primary += 1
        else:
            tx_with_mix += 1

    print("Audit rows attributed to missing-in-primary transactions:")
    for b, n in totals.items():
        print(f"  {b:30s}  {n:,}")

    print()
    print("Transactions, classified by their audit-row destinations:")
    n = len(miss_tx_keys)
    def fmt(label, count):
        return f"  {label:60s}  {count:>6,}  ({count/n:.1%})" if n else label
    print(fmt("no audit rows in any bucket", tx_with_no_audit))
    print(fmt("audit rows ONLY in columnDiffs", tx_with_only_diffs))
    print(fmt("audit rows ONLY in audits.missing-in-primary", tx_with_only_miss_primary))
    print(fmt("audit rows MIX", tx_with_mix))


if __name__ == "__main__":
    main()
