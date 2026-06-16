#!/usr/bin/env python3
"""Split a large databaseLogs.json into batches under ~40 MB each.

Each batch preserves the full structure:
  { transactions: { rowsMissingInPrimary, rowsMissingInReplica, columnDiffs },
    audits:        { rowsMissingInPrimary, rowsMissingInReplica, columnDiffs } }
"""

import argparse
import json
import math
import os

MAX_BYTES = 40 * 1024 * 1024  # ~40 MB target per batch

KEYS = {
    "transactions": ["rowsMissingInPrimary", "rowsMissingInReplica", "columnDiffs"],
    "audits":       ["rowsMissingInPrimary", "rowsMissingInReplica", "columnDiffs"],
}


def make_chunks(lst, n):
    """Split lst into n chunks as evenly as possible."""
    if not lst:
        return [[] for _ in range(n)]
    size = math.ceil(len(lst) / n)
    chunks = [lst[i : i + size] for i in range(0, len(lst), size)]
    while len(chunks) < n:
        chunks.append([])
    return chunks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True,
                        help="Path to the large databaseLogs.json produced by prod-replica-mirroring/compare")
    parser.add_argument("--output", required=True,
                        help="Output directory for the databaseLogs_batch_NN.json files")
    args = parser.parse_args()

    print("Loading JSON...")
    with open(args.input, "r") as f:
        data = json.load(f)

    file_size = os.path.getsize(args.input)
    n_batches = math.ceil(file_size / MAX_BYTES)
    print(f"File size: {file_size / 1024**2:.1f} MB  →  splitting into {n_batches} batches")

    slices = {}
    for section, subkeys in KEYS.items():
        slices[section] = {}
        for sk in subkeys:
            arr = data[section][sk]
            slices[section][sk] = make_chunks(arr, n_batches)
            per = math.ceil(len(arr) / n_batches) if arr else 0
            print(f"  {section}.{sk}: {len(arr)} records  (~{per}/batch)")

    os.makedirs(args.output, exist_ok=True)

    for i in range(n_batches):
        batch = {}
        for section, subkeys in KEYS.items():
            batch[section] = {sk: slices[section][sk][i] for sk in subkeys}

        out_path = os.path.join(args.output, f"databaseLogs_batch_{i+1:02d}.json")
        with open(out_path, "w") as f:
            json.dump(batch, f)

        size_mb = os.path.getsize(out_path) / 1024**2
        total_records = sum(len(batch[s][sk]) for s in KEYS for sk in KEYS[s])
        print(f"  Wrote batch {i+1:02d}: {size_mb:.1f} MB, {total_records} records")

    print(f"\nDone. Files in: {args.output}")


if __name__ == "__main__":
    main()
