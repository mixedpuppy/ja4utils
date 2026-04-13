#!/usr/bin/env python3
r"""
ja4db_summarize.py

Summarize a JA4 JSON/NDJSON into per-ja4_fingerprint rows, and optionally
emit a Redash-friendly inline SQL snippet filtered to a provided fingerprint list.
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional

# -----------------------------
# UA classification (simple heuristics)
# -----------------------------
BROWSER_PATTERNS = [
    r"\bMozilla/5\.0\b",
    r"\bChrome/\d+",
    r"\bFirefox/\d+",
    r"\bSafari/\d+",
    r"\bEdg(e|A|iOS)?/\d+",
    r"\bOPR/\d+",
]
TOOL_PATTERNS = [
    r"\bcurl/\d+",
    r"\bwget/\d+",
    r"\bpython-requests/\d+",
    r"\bokhttp/\\d+",
    r"\bJava/\d+",
]
BROWSER_RE = re.compile("|".join(BROWSER_PATTERNS), re.IGNORECASE)
TOOL_RE = re.compile("|".join(TOOL_PATTERNS), re.IGNORECASE)


def ua_class(ua: Optional[str]) -> str:
    if ua is None:
        return "null"
    s = str(ua).strip()
    if not s:
        return "null"
    if BROWSER_RE.search(s):
        return "known_browser"
    if TOOL_RE.search(s):
        return "known_tool"
    return "unknown"


# -----------------------------
# Fingerprint safety helpers
# -----------------------------
_PRINTABLE_ASCII = re.compile(r"^[ -~]+$")  # space..tilde inclusive


def fp_is_printable_ascii(fp: str) -> bool:
    return bool(fp) and _PRINTABLE_ASCII.match(fp) is not None


def fp_escape(fp: str) -> str:
    # Return ASCII-only escape representation (control chars -> \uXXXX / \xNN)
    s = fp if isinstance(fp, str) else str(fp)
    return s.encode("unicode_escape", errors="backslashreplace").decode("ascii")


def fp_key(fp_raw: str) -> str:
    return fp_raw if fp_is_printable_ascii(fp_raw) else fp_escape(fp_raw)


def is_verified(rec: Dict[str, Any]) -> bool:
    v = rec.get("verified")
    if v is True:
        return True
    if isinstance(v, str) and v.strip().lower() in ("true", "1", "yes", "y"):
        return True
    if isinstance(v, (int, float)) and int(v) == 1:
        return True
    return False


def app_value(rec: Dict[str, Any]) -> Optional[str]:
    v = rec.get("application")
    if v is None:
        return None
    s = str(v).strip()
    return s or None


# -----------------------------
# Load DB (JSON array or NDJSON)
# -----------------------------
def load_db_records(path: str) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read().lstrip()
    if not text:
        return []
    if text[0] == "[":
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError("Top-level JSON is not a list")
        return [x for x in data if isinstance(x, dict)]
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


# -----------------------------
# Summarize
# -----------------------------
def compact_top(counter: Counter, top_n: int) -> str:
    return "|".join(f"{k}:{v}" for k, v in counter.most_common(top_n))


def summarize(
    records: Iterable[Dict[str, Any]],
    top_apps: int = 5,
    unknown_ua_samples: int = 3,
    drop_invalid_fp: bool = False,
    invalid_fp_collector: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    if invalid_fp_collector is None:
        invalid_fp_collector = {}

    totals = Counter()
    v_yes = Counter()
    v_no = Counter()

    app_set = Counter()
    app_counts = defaultdict(Counter)

    ua_distinct = defaultdict(set)
    ua_browser = Counter()
    ua_tool = Counter()
    ua_unknown = Counter()
    ua_unknown_examples = defaultdict(Counter)

    missing_fp = 0
    invalid_fp_records = 0
    invalid_fp_examples: List[str] = []

    raw_example: Dict[str, str] = {}
    raw_valid: Dict[str, bool] = {}

    for r in records:
        raw = r.get("ja4_fingerprint")
        if not raw:
            missing_fp += 1
            continue
        raw = str(raw)
        valid = fp_is_printable_ascii(raw)
        if not valid:
            invalid_fp_records += 1
            if len(invalid_fp_examples) < 10:
                invalid_fp_examples.append(fp_escape(raw))
            invalid_fp_collector.setdefault(fp_key(raw), fp_escape(raw))
            if drop_invalid_fp:
                continue
        k = fp_key(raw)
        if k not in raw_example:
            raw_example[k] = raw
            raw_valid[k] = valid

        totals[k] += 1
        if is_verified(r):
            v_yes[k] += 1
        else:
            v_no[k] += 1

        av = app_value(r)
        if av is not None:
            app_set[k] += 1
            app_counts[k][av] += 1

        ua = r.get("user_agent_string")
        if ua is not None and str(ua).strip():
            ua_s = str(ua)
            ua_distinct[k].add(ua_s)
            cls = ua_class(ua_s)
        else:
            cls = "null"

        if cls == "known_browser":
            ua_browser[k] += 1
        elif cls == "known_tool":
            ua_tool[k] += 1
        elif cls == "unknown":
            ua_unknown[k] += 1
            if unknown_ua_samples > 0 and ua is not None:
                ua_unknown_examples[k][fp_escape(str(ua))] += 1

    # diagnostics to stderr
    print(f"[diag] records missing ja4_fingerprint: {missing_fp}", file=sys.stderr)
    print(f"[diag] records with non-printable/non-ASCII ja4_fingerprint: {invalid_fp_records}", file=sys.stderr)
    if invalid_fp_examples:
        print("[diag] examples (escaped):", file=sys.stderr)
        for ex in invalid_fp_examples:
            print(f"[diag]   {ex}", file=sys.stderr)

    rows: List[Dict[str, Any]] = []
    for k in sorted(totals.keys()):
        rows.append(
            {
                "ja4_fingerprint": k,
                "total_entries": int(totals[k]),
                "verified_yes": int(v_yes.get(k, 0)),
                "verified_no": int(v_no.get(k, 0)),
                "application_top": compact_top(app_counts.get(k, Counter()), top_apps)
                if app_set.get(k, 0) > 0
                else None,
                "ua_distinct": len(ua_distinct.get(k, set())),
                "ua_known_browser": int(ua_browser.get(k, 0)),
                "ua_known_tool": int(ua_tool.get(k, 0)),
                "ua_unknown": int(ua_unknown.get(k, 0)),
                "ua_unknown_samples": compact_top(ua_unknown_examples.get(k, Counter()), unknown_ua_samples)
                if ua_unknown.get(k, 0) > 0
                else None,
            }
        )
    return rows


# -----------------------------
# Outputs
# -----------------------------
def write_csv(path: str, rows: List[Dict[str, Any]]):
    if not rows:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ja4_fingerprint", "total_entries", "verified_yes", "verified_no"])
        return
    preferred = [
        "ja4_fingerprint",
        "total_entries",
        "verified_yes",
        "verified_no",
        "application_top",
        "ua_distinct",
        "ua_known_browser",
        "ua_known_tool",
        "ua_unknown",
        "ua_unknown_samples",
    ]
    fieldnames = [c for c in preferred if c in rows[0]] + [c for c in rows[0].keys() if c not in preferred]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            out = {k: ("" if v is None else v) for k, v in r.items()}
            w.writerow(out)


def write_jsonl(path: str, rows: List[Dict[str, Any]]):
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


# -----------------------------
# Inline SQL emitter (CTE or derived) filtered to a provided fp list
# -----------------------------
def _sql_literal(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, (int, float)):
        return str(int(val))
    s = str(val)
    s = s.replace("\\", "\\\\").replace("'", "''")
    return f"'{s}'"


def read_fp_list(path: str) -> List[str]:
    out: List[str] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            out.append(s)
    return out


def emit_sql_inline_for_fp_list(
    path: str,
    rows: List[Dict[str, Any]],
    fp_list_path: str,
    *,
    name: str = "ja4_summary",
    mode: str = "cte",
    include_missing: bool = True,
) -> Dict[str, int]:
    fp_list = read_fp_list(fp_list_path)
    if not fp_list:
        raise ValueError("Empty fingerprint list")

    row_map: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        fp = r.get("ja4_fingerprint") or r.get("ja4_fingerprint_key")
        if fp is not None:
            row_map[str(fp)] = r

    ordered_rows: List[Dict[str, Any]] = []
    matched = 0
    missing = 0
    for fp in fp_list:
        r = row_map.get(fp)
        if r is not None:
            ordered_rows.append(r)
            matched += 1
        elif include_missing:
            ordered_rows.append(
                {
                    "ja4_fingerprint": fp,
                    "total_entries": 0,
                    "verified_yes": 0,
                    "verified_no": 0,
                    "application_top": None,
                    "ua_distinct": 0,
                    "ua_known_browser": 0,
                    "ua_known_tool": 0,
                    "ua_unknown": 0,
                    "ua_unknown_samples": None,
                }
            )
            missing += 1

    cols = [
        "ja4_fingerprint",
        "total_entries",
        "verified_yes",
        "verified_no",
        "application_top",
        "ua_distinct",
        "ua_known_browser",
        "ua_known_tool",
        "ua_unknown",
        "ua_unknown_samples",
    ]

    select_lines: List[str] = []
    for r in ordered_rows:
        vals: List[str] = []
        for c in cols:
            v = r.get(c)
            if isinstance(v, (int, float)):
                vals.append(str(int(v)))
            else:
                if v is None:
                    vals.append("NULL")
                else:
                    vals.append(_sql_literal(v))
        select_cols = ", ".join(f"{val} AS `{col}`" for val, col in zip(vals, cols))
        select_lines.append(f"SELECT {select_cols}")

    union_body = "\nUNION ALL\n".join(select_lines)
    if mode == "cte":
        snippet = f"WITH `{name}` AS (\n{union_body}\n)\nSELECT * FROM `{name}`;\n"
    else:
        snippet = f"(\n{union_body}\n) AS `{name}`\n"

    with open(path, "w", encoding="utf-8") as fh:
        fh.write("-- Inline SQL table generated by ja4db_summarize.py (filtered to provided fingerprint list)\n")
        fh.write(f"-- requested fps: {len(fp_list):,}  matched: {matched:,}  missing: {missing:,}\n\n")
        fh.write(snippet)

    return {"requested": len(fp_list), "matched": matched, "missing": missing}

def emit_sql_inline_from_rows(path: str, rows: List[Dict[str, Any]], *, name: str = "ja4_summary", mode: str = "cte", max_rows: Optional[int] = None) -> int:
    """
    Emit inline SQL (CTE or derived) for the provided rows list (optionally limited).
    Returns number of rows emitted.
    """
    if max_rows is not None:
        rows = rows[:max_rows]

    cols = [
        "ja4_fingerprint",
        "total_entries",
        "verified_yes",
        "verified_no",
        "application_top",
        "ua_distinct",
        "ua_known_browser",
        "ua_known_tool",
        "ua_unknown",
        "ua_unknown_samples",
    ]

    select_lines: List[str] = []
    for r in rows:
        vals: List[str] = []
        for c in cols:
            v = r.get(c)
            if isinstance(v, (int, float)):
                vals.append(str(int(v)))
            else:
                if v is None:
                    vals.append("NULL")
                else:
                    vals.append(_sql_literal(v))
        select_cols = ", ".join(f"{val} AS `{col}`" for val, col in zip(vals, cols))
        select_lines.append(f"SELECT {select_cols}")

    union_body = "\nUNION ALL\n".join(select_lines)
    if mode == "cte":
        snippet = f"WITH `{name}` AS (\n{union_body}\n)\nSELECT * FROM `{name}`;\n"
    else:
        snippet = f"(\n{union_body}\n) AS `{name}`\n"

    with open(path, "w", encoding="utf-8") as fh:
        fh.write("-- Inline SQL table generated by ja4db_summarize.py (all rows)\n")
        fh.write(f"-- rows_emitted: {len(select_lines):,}\n\n")
        fh.write(snippet)

    return len(select_lines)

# -----------------------------
# CLI
# -----------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description="Summarize JA4 DB per ja4_fingerprint")
    ap.add_argument("--db", required=True, help="Path to JA4 DB JSON/NDJSON (.json)")
    ap.add_argument("--out", required=True, help="Output file path (CSV or JSONL)")
    ap.add_argument("--format", choices=["csv", "jsonl"], default="csv", help="Output format")
    ap.add_argument("--top-apps", type=int, default=5, help="Top N applications to include")
    ap.add_argument("--unknown-ua-samples", type=int, default=3, help="Number of unknown UA samples per fp")
    ap.add_argument("--drop-invalid-fp", action="store_true", help="Drop records with non-printable fp")
    ap.add_argument("--invalid-out", default=None, help="Optional path to JSONL of invalid fp examples")
    ap.add_argument("--fp-list", default=None, help="Optional path (one fingerprint per line) to limit emitted inline SQL")
    ap.add_argument("--sql-inline-max-rows", type=int, default=None, help="Optional: limit inline SQL to this many rows when emitting all rows")
    ap.add_argument("--sql-inline-out", default=None, help="Optional path to write inline SQL snippet (CTE or derived)")
    ap.add_argument("--sql-inline-mode", choices=["cte", "derived"], default="cte", help="CTE or derived table output")
    ap.add_argument("--include-missing", action="store_true", help="Include missing fps from the list as zero/NULL rows in inline SQL")
    args = ap.parse_args()

    try:
        records = load_db_records(args.db)
    except Exception as e:
        print(f"Error loading DB: {e}", file=sys.stderr)
        sys.exit(2)

    invalid_map: Dict[str, str] = {}
    rows = summarize(
        records,
        top_apps=args.top_apps,
        unknown_ua_samples=args.unknown_ua_samples,
        drop_invalid_fp=args.drop_invalid_fp,
        invalid_fp_collector=invalid_map,
    )

    if args.format == "csv":
        write_csv(args.out, rows)
    else:
        write_jsonl(args.out, rows)

    print(f"Wrote {len(rows):,} fingerprint summaries -> {args.out}", file=sys.stderr)

    if args.invalid_out:
        with open(args.invalid_out, "w", encoding="utf-8") as fh:
            for k, ex in sorted(invalid_map.items()):
                fh.write(json.dumps({"ja4_fingerprint": k, "escaped_example": ex}, ensure_ascii=False) + "\n")
        print(f"Wrote {len(invalid_map):,} invalid fingerprint examples -> {args.invalid_out}", file=sys.stderr)

    if args.sql_inline_out:
        if args.fp_list:
            res = emit_sql_inline_for_fp_list(
                path=args.sql_inline_out,
                rows=rows,
                fp_list_path=args.fp_list,
                name="ja4_summary",
                mode=args.sql_inline_mode,
                include_missing=args.include_missing,
            )
            print(f"Wrote inline SQL -> {args.sql_inline_out} (requested={res['requested']:,} matched={res['matched']:,} missing={res['missing']:,})", file=sys.stderr)
        else:
            # Emit inline SQL for ALL summarized rows (optionally limited)
            emitted = emit_sql_inline_from_rows(
                path=args.sql_inline_out,
                rows=rows,
                name="ja4_summary",
                mode=args.sql_inline_mode,
                max_rows=args.sql_inline_max_rows,
            )
            print(f"Wrote inline SQL for all rows -> {args.sql_inline_out} (rows_emitted={emitted:,})", file=sys.stderr)


if __name__ == "__main__":
    main()
