#!/usr/bin/env python3
"""
ja4_lookup.py
Simple JA4+ JSON database lookup utility.

Usage:
  python ja4_lookup.py --db ja4db.json --exact t13d1517h2_8daaf6152771_b0da82dd1658
  python ja4_lookup.py --db ja4db.json --find "002f,0035,009c"
  python ja4_lookup.py --db ja4db.json --ua "Chrome/125"
"""

import argparse
import json
import gzip
import sys
from typing import Iterable, Dict, Any

def open_maybe_gzip(path: str):
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return open(path, "r", encoding="utf-8")

def load_json_variants(path: str) -> Iterable[Dict[str, Any]]:
    """
    Try:
     - full JSON array: [ {...}, {...} ]
     - newline-delimited JSON (ndjson): one JSON object per line
    """
    with open_maybe_gzip(path) as fh:
        text = fh.read().lstrip()
        if not text:
            return []
        if text[0] == "[":
            # full JSON array
            try:
                return json.loads(text)
            except Exception as e:
                raise RuntimeError(f"Failed to parse JSON array: {e}")
        # else assume ndjson
        recs = []
        for i, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                recs.append(json.loads(line))
            except Exception as e:
                raise RuntimeError(f"Failed to parse JSON on line {i}: {e}")
        return recs

def build_index(records: Iterable[Dict[str, Any]]):
    by_ja4 = {}
    for r in records:
        key = r.get("ja4_fingerprint") or r.get("ja4")
        if key:
            by_ja4.setdefault(key, []).append(r)
    return by_ja4

def find_substring(records: Iterable[Dict[str, Any]], term: str):
    term = term.lower()
    out = []
    for r in records:
        # search a few useful fields
        for f in ("ja4_fingerprint_string", "user_agent_string", "ja4_fingerprint", "ja4h_fingerprint"):
            v = r.get(f)
            if not v:
                continue
            if term in str(v).lower():
                out.append((f, r))
                break
    return out

def pretty_print(record: Dict[str, Any]):
    # print a few useful fields
    print("----")
    print("ja4_fingerprint:", record.get("ja4_fingerprint"))
    print("ja4_fingerprint_string:", record.get("ja4_fingerprint_string"))
    print("ja4h_fingerprint:", record.get("ja4h_fingerprint"))
    print("user_agent_string:", record.get("user_agent_string"))
    # dump the rest compactly
    extras = {k:v for k,v in record.items() if k not in ("ja4_fingerprint","ja4_fingerprint_string","user_agent_string","ja4h_fingerprint")}
    if extras:
        print("other:", json.dumps(extras, ensure_ascii=False))
    print("----\n")

def main():
    p = argparse.ArgumentParser(description="JA4 DB lookup")
    p.add_argument("--db", required=True, help="Path to ja4db.json or ja4db.json.gz")
    grp = p.add_mutually_exclusive_group(required=True)
    grp.add_argument("--exact", help="Exact ja4_fingerprint to lookup")
    grp.add_argument("--find", help="Substring to search (e.g. part of ja4_fingerprint_string)")
    grp.add_argument("--ua", help="Substring search inside user_agent_string")
    args = p.parse_args()

    try:
        records = list(load_json_variants(args.db))
    except Exception as e:
        print("Error loading DB:", e, file=sys.stderr)
        sys.exit(2)

    index = build_index(records)

    if args.exact:
        hits = index.get(args.exact)
        if not hits:
            print("No exact match for:", args.exact)
            sys.exit(0)
        for r in hits:
            pretty_print(r)
        sys.exit(0)

    if args.find:
        hits = find_substring(records, args.find)
        if not hits:
            print("No records contain:", args.find)
            sys.exit(0)
        for field, rec in hits:
            print(f"Matched field: {field}")
            pretty_print(rec)
        sys.exit(0)

    if args.ua:
        hits = find_substring(records, args.ua)
        if not hits:
            print("No records matching UA substring:", args.ua)
            sys.exit(0)
        for field, rec in hits:
            print(f"Matched field: {field}")
            pretty_print(rec)
        sys.exit(0)

if __name__ == "__main__":
    main()
