#!/usr/bin/env python3
"""
ja4_batch_lookup.py (flexible)

Batch-lookup JA4 fingerprints from a text file (one per line) against a JA4 DB JSON.

Flexible filtering:
  --verified any|yes|no         (filter matches by verified field)
  --apps-verified any|yes|no    (filter which records contribute to app histogram)

Examples:
  # Show everything, but app stats only for verified:
  python ja4_batch_lookup.py --db ja4db.json.gz --in fps.txt --apps --apps-verified yes

  # Only unverified matches, app stats for unverified:
  python ja4_batch_lookup.py --db ja4db.json.gz --in fps.txt --verified no --apps --apps-verified no

  # Only verified matches and print verified-first in samples:
  python ja4_batch_lookup.py --db ja4db.json.gz --in fps.txt --verified yes --prefer-verified --out-dir out
"""

import argparse
import gzip
import json
import os
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Tuple


def open_maybe_gzip(path: str):
    return gzip.open(path, "rt", encoding="utf-8") if path.endswith(".gz") else open(path, "r", encoding="utf-8")


def load_db_records(path: str) -> List[Dict[str, Any]]:
    with open_maybe_gzip(path) as fh:
        text = fh.read().lstrip()
        if not text:
            return []
        if text[0] == "[":
            data = json.loads(text)
            if not isinstance(data, list):
                raise ValueError("Top-level JSON is not a list")
            return data

        recs: List[Dict[str, Any]] = []
        for i, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError(f"NDJSON line {i} is not an object")
            recs.append(obj)
        return recs


def build_index(records: Iterable[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    idx: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in records:
        key = r.get("ja4_fingerprint")
        if key:
            idx[str(key)].append(r)
    return idx


def read_fingerprints(path: str) -> List[str]:
    fps: List[str] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            fps.append(s)
    return fps


def is_verified(rec: Dict[str, Any]) -> bool:
    v = rec.get("verified")
    if v is True:
        return True
    if isinstance(v, str) and v.strip().lower() in ("true", "1", "yes", "y"):
        return True
    if isinstance(v, (int, float)) and v == 1:
        return True
    return False


def verified_match(rec: Dict[str, Any], mode: str) -> bool:
    """
    mode:
      any => always include
      yes => include only verified
      no  => include only unverified
    """
    if mode == "any":
        return True
    v = is_verified(rec)
    return v if mode == "yes" else (not v)


def app_name(rec: Dict[str, Any]) -> str:
    v = rec.get("application")
    if v is None or v == "":
        return "(null)"
    return str(v)


def summarize_record(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ja4_fingerprint": r.get("ja4_fingerprint"),
        "verified": is_verified(r),
        "observation_count": r.get("observation_count"),
        "application": r.get("application"),
        "library": r.get("library"),
        "device": r.get("device"),
        "os": r.get("os"),
        "user_agent_string": r.get("user_agent_string"),
        "ja4_fingerprint_string": r.get("ja4_fingerprint_string"),
        "ja4h_fingerprint": r.get("ja4h_fingerprint"),
        "certificate_authority": r.get("certificate_authority"),
        "notes": r.get("notes"),
    }


def ensure_out_dir(path: str):
    os.makedirs(path, exist_ok=True)


def write_jsonl(path: str, rows: Iterable[Dict[str, Any]]):
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser(description="Batch lookup JA4 fingerprints against JA4 DB JSON (flexible verified/app filtering)")
    ap.add_argument("--db", required=True, help="Path to JA4 DB JSON/NDJSON (.json or .json.gz)")
    ap.add_argument("--in", dest="infile", required=True, help="Path to fingerprints file (one per line)")
    ap.add_argument("--out-dir", default=None, help="Optional output directory for JSONL/TSV results")

    ap.add_argument("--verified", choices=["any", "yes", "no"], default="any",
                    help="Filter DB hits by verified status (default: any)")
    ap.add_argument("--prefer-verified", action="store_true",
                    help="When printing sample matches, show verified entries first (sorting only; does not filter)")

    ap.add_argument("--apps", action="store_true",
                    help="Print application frequency (for matched entries after applying --verified filter)")
    ap.add_argument("--apps-verified", choices=["any", "yes", "no"], default="any",
                    help="Filter which records contribute to the application histogram(s). "
                         "This is independent of --verified and defaults to any.")

    ap.add_argument("--show-matches", type=int, default=3, help="How many matched fingerprints to print (sample)")
    ap.add_argument("--show-missing", type=int, default=10, help="How many missing fingerprints to print (sample)")
    ap.add_argument("--top-dupes", type=int, default=10, help="Show top N fingerprints with most DB entries (among your matches)")

    args = ap.parse_args()

    try:
        records = load_db_records(args.db)
    except Exception as e:
        print(f"Error loading DB: {e}", file=sys.stderr)
        sys.exit(2)

    idx = build_index(records)
    fps = read_fingerprints(args.infile)

    input_counts = Counter(fps)
    unique_fps = list(input_counts.keys())

    matched: List[Tuple[str, List[Dict[str, Any]]]] = []
    missing: List[str] = []

    app_counter = Counter()

    for fp in unique_fps:
        raw_hits = idx.get(fp, [])

        # apply match filter
        hits = [r for r in raw_hits if verified_match(r, args.verified)]

        # app stats: based on hits (post-filter) OR optionally a different filter
        if args.apps:
            if args.apps_verified == "any":
                app_hits = hits
            else:
                # apps histogram may use a different verified filter than match filter
                app_hits = [r for r in raw_hits if verified_match(r, args.apps_verified)]
            for r in app_hits:
                app_counter[app_name(r)] += 1

        if hits:
            matched.append((fp, hits))
        else:
            missing.append(fp)

    # Stats
    total_lines = sum(input_counts.values())
    unique_in = len(unique_fps)
    matched_unique = len(matched)
    missing_unique = len(missing)
    matched_lines = sum(input_counts[fp] for fp, _ in matched)
    missing_lines = sum(input_counts[fp] for fp in missing)

    match_entry_counts = [(fp, len(hits), input_counts[fp]) for fp, hits in matched]
    match_entry_counts.sort(key=lambda x: x[1], reverse=True)

    print("=== Batch JA4 Lookup Summary ===")
    print(f"DB records loaded:           {len(records):,}")
    print(f"DB unique ja4_fingerprint:   {len(idx):,}")
    print()
    print(f"Input total lines:           {total_lines:,}")
    print(f"Input unique fingerprints:   {unique_in:,}")
    print()
    print(f"Match filter (--verified):   {args.verified}")
    print()
    print(f"Matched unique:              {matched_unique:,}")
    print(f"Missing unique:              {missing_unique:,}")
    print(f"Matched lines (incl dupes):  {matched_lines:,}")
    print(f"Missing lines (incl dupes):  {missing_lines:,}")
    if unique_in:
        print(f"Coverage (unique):           {matched_unique/unique_in:.1%}")
    print()

    print(f"=== Top {args.top_dupes} fingerprints with most DB entries (among your matches) ===")
    for fp, db_count, in_count in match_entry_counts[: args.top_dupes]:
        print(f"{fp}  db_entries={db_count}  input_count={in_count}")
    print()

    if args.apps:
        print(f"=== Application frequency (apps filter: {args.apps_verified}) ===")
        for name, c in app_counter.most_common(25):
            print(f"{name}\t{c}")
        if len(app_counter) > 25:
            print(f"... ({len(app_counter)-25} more)")
        print()

    if args.show_matches > 0:
        print(f"=== Sample matched ({min(args.show_matches, len(matched))}) ===")
        for fp, hits in matched[: args.show_matches]:
            if args.prefer_verified:
                hits_sorted = sorted(hits, key=lambda r: (not is_verified(r)))
            else:
                hits_sorted = hits

            verified_count = sum(1 for r in hits_sorted if is_verified(r))
            print(f"\n{fp}  (DB entries: {len(hits_sorted)}; verified_entries: {verified_count}; input_count: {input_counts[fp]})")
            for i, r in enumerate(hits_sorted, 1):
                s = summarize_record(r)
                print(
                    f"  - entry {i}: "
                    f"verified={s['verified']} "
                    f"obs={s.get('observation_count')} "
                    f"app={s.get('application')!r} "
                    f"ua={s.get('user_agent_string')!r}"
                )
        print()

    if args.show_missing > 0:
        print(f"=== Sample missing ({min(args.show_missing, len(missing))}) ===")
        for fp in missing[: args.show_missing]:
            print(fp)
        print()

    if args.out_dir:
        ensure_out_dir(args.out_dir)

        matches_rows = []
        for fp, hits in matched:
            raw_hits = idx.get(fp, [])
            v_yes = sum(1 for r in raw_hits if is_verified(r))
            v_no = len(raw_hits) - v_yes
            matches_rows.append({
                "ja4_fingerprint": fp,
                "input_count": input_counts[fp],
                "db_entry_count_after_filter": len(hits),
                "db_entry_count_total": len(raw_hits),
                "db_verified_count_total": v_yes,
                "db_unverified_count_total": v_no,
                "entries": [summarize_record(r) for r in hits],
            })

        missing_rows = [{"ja4_fingerprint": fp, "input_count": input_counts[fp]} for fp in missing]

        write_jsonl(os.path.join(args.out_dir, "matches.jsonl"), matches_rows)
        write_jsonl(os.path.join(args.out_dir, "missing.jsonl"), missing_rows)

        if args.apps:
            with open(os.path.join(args.out_dir, "applications.tsv"), "w", encoding="utf-8") as fh:
                fh.write("application\tcount\n")
                for name, c in app_counter.most_common():
                    fh.write(f"{name}\t{c}\n")

        with open(os.path.join(args.out_dir, "missing.txt"), "w", encoding="utf-8") as fh:
            for fp in missing:
                fh.write(f"{fp}\t{input_counts[fp]}\n")

        print(f"Wrote outputs to: {args.out_dir}/")
        print("  - matches.jsonl")
        print("  - missing.jsonl")
        print("  - missing.txt")
        if args.apps:
            print("  - applications.tsv")


if __name__ == "__main__":
    main()
