# prod-replica-mirroring analysis pipeline

A set of small Python scripts that ingest the output of `garage/prod-replica-mirroring/compare/index.js` and produce a layered, verdict-free analysis of the primary↔replica diff: row counts, time window, per-app concentrations, audit/transaction cross-checks, columnDiff breakdown, and a deep dive on residual flagged transactions.

## Purpose

`prod-replica-mirroring`'s compare step dumps a ~700 MB `databaseLogs.json` (plus a small `databaseMetrics.json`) per run. The raw file is too large to inspect directly. This pipeline:

1. Splits the dump into ≤40 MB structure-preserving batches.
2. Walks the batches and produces a sequence of analyses, each one a self-contained CLI that prints to stdout.

None of these scripts interpret what the numbers mean — they only describe what's in the data. Interpretation is up to the downstream reader (or a wrapper like the `consumer-replica-analysis` Claude Code skill).

## Input layout assumed

A working directory (e.g., `compare 5/`, `compare 7/`) containing:

```
<work_dir>/
└── outputs/
    ├── databaseLogs.json          # raw compare output (~700 MB)
    ├── databaseMetrics.json       # aggregate counts (small)
    ├── genericWebhookLogs.json    # not consumed by this pipeline
    ├── genericWebhookMetrics.json # not consumed by this pipeline
    └── batches/                   # written by split_batches.py
        ├── databaseLogs_batch_01.json
        ├── databaseLogs_batch_02.json
        └── ...
```

Each batch preserves the shape `{transactions: {rowsMissingInPrimary, rowsMissingInReplica, columnDiffs}, audits: {…same…}}`.

## Uniform CLI

Every script takes its inputs as CLI args — no `.env`, no environment fallbacks. The legacy `.env` / `.env.example` files in this directory are no longer consumed; they remain only as a personal shell-alias convenience.

- `split_batches.py` requires `--input <path-to-databaseLogs.json>` and `--output <batches-dir>`.
- All six analysis scripts accept `--batches-dir <path>`, defaulting to `./outputs/batches` (resolved against the current working directory). Run them from inside a `compare N/` directory with no args and they auto-find the data.
- `columndiff_audit.py` and `analyze_flagged_transactions.py` additionally accept `--ignore COL [COL ...]`, `--ignore-file PATH`, `--show-samples N`, `--top N`, and `--out FILE`.

## Pipeline

Run in this order. Each step's output is what the script prints to stdout — copy/inspect verbatim.

### 1. `split_batches.py` — chunk the raw dump

```bash
python3 ~/garage/scripts/replica-analysis/split_batches.py \
  --input "<work_dir>/outputs/databaseLogs.json" \
  --output "<work_dir>/outputs/batches"
```

Produces `databaseLogs_batch_NN.json` files, each ≤40 MB, preserving the full structure. Re-run is safe (overwrites).

### 2. `count_missing.py` — row counts per batch + grand totals

```bash
python3 ~/garage/scripts/replica-analysis/count_missing.py \
  --batches-dir "<work_dir>/outputs/batches"
```

Prints a per-batch table (`audits.rowsMissingInPrimary`, `audits.rowsMissingInReplica`, `transactions.rowsMissingInPrimary`, `transactions.rowsMissingInReplica`), per-section totals, and grand totals across all batches.

### 3. `missing_replica_by_app.py` — missing-in-replica concentration per app_id

```bash
python3 ~/garage/scripts/replica-analysis/missing_replica_by_app.py \
  --batches-dir "<work_dir>/outputs/batches"
```

For `rowsMissingInReplica` in `transactions` and `audits`: groups unique `transaction_id`s by `app_id`, sorts descending. Also prints raw row count, unique transaction_id count, and distinct app_id count.

### 4. `replica_run_timeframe.py` — time window covered by the comparison

```bash
python3 ~/garage/scripts/replica-analysis/replica_run_timeframe.py \
  --batches-dir "<work_dir>/outputs/batches"
```

Walks every row and reports min/max of `created_at`, `updated_at`, `event_time`, `completed_at`, `decision_at` — overall and broken down per section / per bucket (with rows-with-field counts).

### 5. `cross_check_audits_for_missing_tx.py` — where the audit rows of missing-in-primary transactions landed

```bash
python3 ~/garage/scripts/replica-analysis/cross_check_audits_for_missing_tx.py \
  --batches-dir "<work_dir>/outputs/batches"
```

For each `(app_id, transaction_id)` in `transactions.rowsMissingInPrimary`, looks up its corresponding audit rows in `audits.{rowsMissingInPrimary | rowsMissingInReplica | columnDiffs}` and classifies the transaction by where those audit rows ended up.

### 6. `columndiff_audit.py` — per-column diff counts (with ignore list)

```bash
python3 ~/garage/scripts/replica-analysis/columndiff_audit.py \
  --batches-dir "<work_dir>/outputs/batches" \
  --ignore workflow_version status_history \
  --top 25
```

For each `(section, column)` pair, counts rows that show a diff broken down by `added` / `deleted` / `changed`. The `--ignore` list filters known/intended divergences; ignored columns are still shown in the table but marked, and the headline counts ("rows with at least one flagged diff") exclude them. Optional `--show-samples N` prints up to N sample diff values per non-ignored column. Optional `--out flagged.json` dumps every row that has at least one non-ignored diff for follow-up.

`--ignore-file` accepts a text file with one column per line; `#` starts a line comment.

### 7. `analyze_flagged_transactions.py` — deep dive on residual flagged transactions

```bash
python3 ~/garage/scripts/replica-analysis/analyze_flagged_transactions.py \
  --batches-dir "<work_dir>/outputs/batches" \
  --ignore workflow_version status_history
```

Restricted to the `transactions` section. Reports:
1. **Diff signatures** — the sorted set of flagged columns, grouped (top-N).
2. **Per-column direction + kind** — counts of `added` / `deleted` / `changed` plus directional split (`primary→null`, `null→replica`, `both-different`, `complex`).
3. **Top scalar `__old → __new` transitions** per column (max N per column).
4. **Concentration** — top app_ids, workflow_ids, primary status values, replica status values among flagged rows.

Optional `--out flagged_tx.json` dumps the per-row flagged records.

## What this pipeline does NOT do

- Does not label numbers as good/bad, expected/unexpected, normal/anomalous.
- Does not propose causes, hypotheses, or remediation.
- Does not summarize or collapse output across steps.
- Does not write back to any database.

For an automated wrapper that runs all seven steps in sequence and prints each step's output verbatim, use the Claude Code skill `consumer-replica-analysis`.

## Dependencies

Python 3 standard library only.
