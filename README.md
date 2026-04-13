# ja4utils

Exploratory Utilities for working with a local copy of the JA4DB fingerprint database. Supports
single and batch lookups, per-fingerprint summarization, and inline SQL generation.

---

## Database

All scripts that take a `--db` argument expect a local copy of the JA4DB snapshot.

**Download:** https://ja4db.com/ — use the "Download DB" option to get `ja4+_db.json`.

Place it at `../ja4+_db.json` (i.e. `investigations/ja4/ja4+_db.json`) or pass the path
explicitly with `--db`.

---

## Scripts

### `ja4_lookup.py`

Single-fingerprint lookup against the local DB JSON. Supports exact match, substring
search across key fields, and user-agent substring search.

**Usage:**

```bash
# Exact match on ja4_fingerprint
python3 ja4_lookup.py --db ../ja4+_db.json --exact t13d1516h2_8daaf6152771_b0da82dd1658

# Substring search across ja4_fingerprint_string, user_agent_string, ja4_fingerprint, ja4h_fingerprint
python3 ja4_lookup.py --db ../ja4+_db.json --find t13d1717h1_5b57614c22b0_3cbfd9057e0d

# User-agent substring search
python3 ja4_lookup.py --db ../ja4+_db.json --ua "python-requests"
```

**Output:** Prints matching records to stdout. Each record shows `ja4_fingerprint`,
`ja4_fingerprint_string`, `ja4h_fingerprint`, `user_agent_string`, and any remaining fields.

---

### `ja4_batch_lookup.py`

Batch lookup of a list of fingerprints against the local DB JSON. Produces a summary
with match rate, application frequency, and verified/unverified breakdown. Optionally
writes JSONL output files.

**Usage:**

```bash
# Basic: summarize matches for a fingerprint list
python3 ja4_batch_lookup.py --db ../ja4+_db.json --in fingerprints.txt

# Show application frequency (all verified statuses)
python3 ja4_batch_lookup.py --db ../ja4+_db.json --in fingerprints.txt --apps

# Only verified matches; app stats from verified entries only
python3 ja4_batch_lookup.py --db ../ja4+_db.json --in fingerprints.txt \
  --verified yes --apps --apps-verified yes

# Write output files
python3 ja4_batch_lookup.py --db ../ja4+_db.json --in fingerprints.txt \
  --apps --out-dir ./out
```

**Input:** A text file with one fingerprint per line. Lines starting with `#` are skipped.

**Output (stdout):** Match/miss counts, coverage percentage, top fingerprints by DB entry
count, optional application frequency table, sample matched and missing fingerprints.

**Output (--out-dir):**
- `matches.jsonl` — matched fingerprints with full DB entry details
- `missing.jsonl` — fingerprints not found in the DB
- `missing.txt` — missing fingerprints as tab-separated `fingerprint\tcount`
- `applications.tsv` — application frequency table (with `--apps`)

---

### `ja4db_summarize.py`

Aggregates the raw DB JSON into a per-fingerprint summary. For each unique fingerprint,
produces counts of verified/unverified entries, top applications, and UA classification
(known browser, known tool, unknown). Optionally emits an inline SQL CTE or derived
table for embedding JA4DB metadata directly into SQL queries.

**Usage:**

```bash
# Summarize entire DB to CSV
python3 ja4db_summarize.py --db ../ja4+_db.json --out summarized_clean.csv

# JSONL output with invalid fingerprint reporting
python3 ja4db_summarize.py --db ../ja4+_db.json --out summary.jsonl \
  --format jsonl --invalid-out invalid_fps.jsonl

# Emit inline SQL CTE for all fingerprints
python3 ja4db_summarize.py --db ../ja4+_db.json --out summary.csv \
  --sql-inline-out ja4_all.sql

# Emit inline SQL filtered to a specific fingerprint list
python3 ja4db_summarize.py --db ../ja4+_db.json --out summary.csv \
  --sql-inline-out ja4_seen.sql --fp-list seen_fps.txt --include-missing
```

**Output columns (CSV/JSONL):**

| Column | Description |
|--------|-------------|
| `ja4_fingerprint` | The fingerprint string (non-ASCII bytes escaped) |
| `total_entries` | Total DB records for this fingerprint |
| `verified_yes` | Count with `verified=true` |
| `verified_no` | Count with `verified=false` |
| `application_top` | Top N applications as `name:count\|name:count` |
| `ua_distinct` | Count of distinct user-agent strings |
| `ua_known_browser` | Count classified as a known browser |
| `ua_known_tool` | Count classified as a known tool (curl, wget, python-requests, etc.) |
| `ua_unknown` | Count with unrecognized UA |
| `ua_unknown_samples` | Sample unknown UAs as `ua:count\|ua:count` |

---

## Data Files Output

### `summarized_clean.csv`

Per-fingerprint summary of the full JA4DB snapshot. One row per unique fingerprint.
Produced by `ja4db_summarize.py --db ../ja4+_db.json --out summarized_clean.csv`.

### `invalid_fps.jsonl`

Fingerprints from the DB that contained non-printable or non-ASCII bytes. Produced by
`ja4db_summarize.py --invalid-out invalid_fps.jsonl`. Each line is a JSON object with
`ja4_fingerprint` (escaped key) and `escaped_example` (Python-style escaped string).

### `results.txt`

Raw batch lookup output from running a fingerprint list against the live ja4db.com API.

### `ja4_all.sql`

Inline SQL CTE of all 1,287 JA4DB entries from `summarized_clean.csv`, emitted by
`ja4db_summarize.py --sql-inline-out`. Suitable for embedding directly in a SQL query
to join JA4DB metadata without a live API call.

### `ja4_seen.sql`

Inline SQL filtered to a specific fingerprint list. Produced by
`ja4db_summarize.py --fp-list seen_fps.txt --include-missing`, so unmatched
fingerprints appear as zero/NULL rows for join completeness.
