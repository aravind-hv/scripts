#!/usr/bin/env python3
"""
Split a large databaseLogs.json into batches under 50MB each.
Each batch preserves the full structure:
  { transactions: { rowsMissingInPrimary, rowsMissingInReplica, columnDiffs },
    audits:        { rowsMissingInPrimary, rowsMissingInReplica, columnDiffs } }
"""

import json
import math
import os

from dotenv import load_dotenv

load_dotenv()

try:
    INPUT_FILE = os.environ["INPUT_FILE"]
    OUTPUT_DIR = os.environ["OUTPUT_DIR"]
except KeyError as e:
    raise SystemExit(f"Missing required environment variable: {e.args[0]}")

MAX_BYTES = 40 * 1024 * 1024  # 50 MB

KEYS = {
    "transactions": ["rowsMissingInPrimary", "rowsMissingInReplica", "columnDiffs"],
    "audits":       ["rowsMissingInPrimary", "rowsMissingInReplica", "columnDiffs"],
}

print("Loading JSON...")
with open(INPUT_FILE, "r") as f:
    data = json.load(f)

file_size = os.path.getsize(INPUT_FILE)
n_batches = math.ceil(file_size / MAX_BYTES)
print(f"File size: {file_size / 1024**2:.1f} MB  →  splitting into {n_batches} batches")

def make_chunks(lst, n):
    """Split lst into n chunks as evenly as possible."""
    if not lst:
        return [[] for _ in range(n)]
    size = math.ceil(len(lst) / n)
    chunks = [lst[i : i + size] for i in range(0, len(lst), size)]
    # Pad with empty lists if needed
    while len(chunks) < n:
        chunks.append([])
    return chunks

slices = {}
for section, subkeys in KEYS.items():
    slices[section] = {}
    for sk in subkeys:
        arr = data[section][sk]
        chunks = make_chunks(arr, n_batches)
        slices[section][sk] = chunks
        per = math.ceil(len(arr) / n_batches) if arr else 0
        print(f"  {section}.{sk}: {len(arr)} records  (~{per}/batch)")

os.makedirs(OUTPUT_DIR, exist_ok=True)

for i in range(n_batches):
    batch = {}
    for section, subkeys in KEYS.items():
        batch[section] = {sk: slices[section][sk][i] for sk in subkeys}

    out_path = os.path.join(OUTPUT_DIR, f"databaseLogs_batch_{i+1:02d}.json")
    with open(out_path, "w") as f:
        json.dump(batch, f)

    size_mb = os.path.getsize(out_path) / 1024**2
    total_records = sum(len(batch[s][sk]) for s in KEYS for sk in KEYS[s])
    print(f"  Wrote batch {i+1:02d}: {size_mb:.1f} MB, {total_records} records")

print(f"\nDone. Files in: {OUTPUT_DIR}")
