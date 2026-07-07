"""Deterministic tabular profiler for the clean-data skill.

Usage:
    python profile_tabular.py <file> [<file> ...] --out <output_dir>

Profiles CSV/TSV/TXT (delimited), XLSX, JSON/JSONL/NDJSON, and Parquet files and writes
<output_dir>/profile.json. Measures only — makes no cleaning decisions and never touches
the input files.
"""

import argparse
import csv
import io
import json
import re
import sys
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

warnings.filterwarnings("ignore")

SENTINELS = ["", "NA", "N/A", "na", "n/a", "null", "NULL", "None", "none",
             "-", "?", "#N/A", "#REF!", "nan", "NaN"]
NUMERIC_SENTINELS = [-999, -9999, 9999, -99]
MEASURE_RE = re.compile(
    r"qty|quantity|units|price|amount|revenue|sales|cost|stock|inventory|"
    r"delivered|age|count|weight|duration", re.I)
PRICE_LIKE_RE = re.compile(r"price|cost|amount|revenue", re.I)
DATE_MIN = pd.Timestamp("1970-01-01")
DATE_MAX = pd.Timestamp(datetime.now() + timedelta(days=365))
MAX_VARIANT_GROUPS = 20
CASE_VARIANT_MAX_UNIQUE = 2000

TEXT_EXT = {".csv", ".tsv", ".txt"}
EXCEL_EXT = {".xlsx", ".xlsm"}
JSON_EXT = {".json", ".jsonl", ".ndjson"}
PARQUET_EXT = {".parquet"}


def jsonable(obj):
    """Convert numpy/pandas scalars so json.dump doesn't choke."""
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, (pd.Timestamp, datetime)):
        return str(obj)
    if hasattr(obj, "item"):  # numpy scalar
        try:
            return obj.item()
        except Exception:
            return str(obj)
    if isinstance(obj, float) and (obj != obj):  # NaN
        return None
    return obj


# ---------------------------------------------------------------- text sniffing

def detect_encoding(path: Path) -> str:
    raw = path.open("rb").read(65536)
    try:
        from charset_normalizer import from_bytes
        best = from_bytes(raw).best()
        if best and best.encoding:
            enc = best.encoding
            # normalize common aliases
            return {"utf_8": "utf-8", "ascii": "utf-8"}.get(enc, enc)
    except ImportError:
        pass
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            raw.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    return "latin-1"


def detect_delimiter(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        counts = {d: sample.count(d) for d in [",", ";", "\t", "|"]}
        best = max(counts, key=counts.get)
        return best if counts[best] > 0 else ","


def detect_header_row(lines: list[str], delimiter: str) -> int:
    """First line whose field count matches the modal field count of the sample."""
    if not lines:
        return 0
    counts = [len(next(csv.reader([ln], delimiter=delimiter), [])) for ln in lines]
    modal = max(set(counts), key=counts.count)
    for i, c in enumerate(counts):
        if c == modal:
            return i
    return 0


# ---------------------------------------------------------------- column profiling

def profile_column(name: str, s: pd.Series) -> dict:
    n = len(s)
    non_null = s.notna().sum()
    col = {
        "name": str(name),
        "dtype": str(s.dtype),
        "missing_pct": round(float(s.isna().mean()), 4) if n else 0.0,
        "n_unique": int(s.nunique(dropna=True)),
    }

    # pandas 3.x default string dtype is "str", not object — treat both as stringy,
    # but only after ruling out numeric/datetime dtypes below.
    is_stringy = (s.dtype == object) or pd.api.types.is_string_dtype(s)

    if pd.api.types.is_numeric_dtype(s):
        is_stringy = False
    if is_stringy:
        vals = s.dropna().astype(str)
        stripped = vals.str.strip()
        col["whitespace_issues"] = int((vals != stripped).sum())

        # sentinel hits
        hits = {sent: int((stripped == sent).sum()) for sent in SENTINELS if sent}
        hits = {k: v for k, v in hits.items() if v > 0}
        empty_hits = int((stripped == "").sum())
        if empty_hits:
            hits[""] = empty_hits
        col["sentinel_hits"] = hits

        # candidate values = non-sentinel
        cand = stripped[~stripped.isin(SENTINELS) & (stripped != "")]
        if len(cand):
            num = pd.to_numeric(cand.str.replace(",", "", regex=False), errors="coerce")
            col["numeric_parse_rate"] = round(float(num.notna().mean()), 4)
            dt = pd.to_datetime(cand, errors="coerce", format="mixed")
            col["datetime_parse_rate"] = round(float(dt.notna().mean()), 4)
            if col["datetime_parse_rate"] >= 0.5:
                col["dayfirst_vote"] = dayfirst_vote(cand)
        else:
            col["numeric_parse_rate"] = 0.0
            col["datetime_parse_rate"] = 0.0

        # case/whitespace variant groups
        if 0 < col["n_unique"] <= CASE_VARIANT_MAX_UNIQUE:
            groups: dict[str, set] = {}
            for v in vals.unique():
                key = re.sub(r"\s+", " ", str(v).strip().lower())
                groups.setdefault(key, set()).add(str(v))
            variant_groups = [sorted(g) for g in groups.values() if len(g) > 1]
            col["case_variant_groups"] = variant_groups[:MAX_VARIANT_GROUPS]
            col["n_case_variant_groups"] = len(variant_groups)

    elif pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        vals = s.dropna()
        if len(vals):
            col["min"] = float(vals.min())
            col["max"] = float(vals.max())
            col["n_negative"] = int((vals < 0).sum())
            col["n_zero"] = int((vals == 0).sum())
            col["numeric_sentinel_hits"] = {
                str(sent): int((vals == sent).sum())
                for sent in NUMERIC_SENTINELS if (vals == sent).any()
            }
            q1, q3 = vals.quantile(0.25), vals.quantile(0.75)
            iqr = q3 - q1
            if iqr > 0:
                lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
                col["iqr_outliers"] = int(((vals < lo) | (vals > hi)).sum())
                col["iqr_bounds"] = [round(float(lo), 4), round(float(hi), 4)]
        col["measure_like"] = bool(MEASURE_RE.search(str(name)))
        if col["measure_like"] and non_null:
            if PRICE_LIKE_RE.search(str(name)):
                bad = int((s.dropna() <= 0).sum())
            else:
                bad = int((s.dropna() < 0).sum())
            col["invalid_count"] = bad
            col["invalid_fraction"] = round(bad / non_null, 5)

    elif pd.api.types.is_datetime64_any_dtype(s):
        vals = s.dropna()
        if len(vals):
            col["min"] = str(vals.min())
            col["max"] = str(vals.max())
            col["date_range_violations"] = int(
                ((vals < DATE_MIN) | (vals > DATE_MAX)).sum())

    return col


def dayfirst_vote(vals: pd.Series) -> dict:
    """Evidence for day-first vs month-first among ambiguous d/m/y-style strings."""
    pat = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.]\d{2,4}")
    first_gt12 = second_gt12 = 0
    for v in vals.head(5000):
        m = pat.match(str(v))
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > 12 >= b:
                first_gt12 += 1
            elif b > 12 >= a:
                second_gt12 += 1
    verdict = "dayfirst" if first_gt12 > second_gt12 else (
        "monthfirst" if second_gt12 > first_gt12 else "ambiguous")
    return {"first_gt12": first_gt12, "second_gt12": second_gt12, "verdict": verdict}


def profile_frame(df: pd.DataFrame) -> dict:
    cols = list(df.columns)
    unnamed = []
    for c in cols:
        if str(c).startswith("Unnamed:"):
            s = df[c]
            is_index = bool(
                pd.api.types.is_integer_dtype(s) and s.notna().all()
                and (s.reset_index(drop=True) == range(len(s))).all())
            unnamed.append({"name": str(c), "looks_like_index": is_index})
    dup_names = [str(c) for c in cols if str(c).endswith((".1", ".2", "_2", "_3"))
                 and str(c).rsplit(".", 1)[0] in [str(x) for x in cols]]
    return {
        "n_rows": int(len(df)),
        "n_cols": int(len(cols)),
        "n_exact_duplicate_rows": int(df.duplicated().sum()),
        "n_fully_empty_rows": int(df.isna().all(axis=1).sum()),
        "unnamed_columns": unnamed,
        "duplicate_column_names": dup_names,
        "columns": [profile_column(c, df[c]) for c in cols],
    }


# ---------------------------------------------------------------- per-format loaders

def profile_text(path: Path) -> dict:
    enc = detect_encoding(path)
    with path.open("r", encoding=enc, errors="replace") as f:
        head = [next(f, "") for _ in range(50)]
    head = [ln for ln in head if ln.strip()]
    delim = detect_delimiter("".join(head))
    header_row = detect_header_row(head, delim)
    df = pd.read_csv(path, encoding=enc, sep=delim, skiprows=header_row,
                     encoding_errors="replace")
    out = {"format": "tsv" if delim == "\t" else "csv",
           "encoding": enc, "delimiter": delim, "header_row": header_row}
    out.update(profile_frame(df))
    return out


def profile_excel(path: Path) -> dict:
    xls = pd.ExcelFile(path)
    sheets = []
    for name in xls.sheet_names:
        try:
            df = xls.parse(name)
        except Exception as e:
            sheets.append({"sheet": name, "triage": "skipped",
                           "skip_reason": f"unreadable: {e}"})
            continue
        n_unnamed = sum(str(c).startswith("Unnamed:") for c in df.columns)
        reason = None
        if len(df) < 2:
            reason = "fewer than 2 data rows"
        elif df.shape[1] < 2:
            reason = "fewer than 2 columns"
        elif n_unnamed / max(df.shape[1], 1) > 0.5:
            reason = "layout/dashboard sheet (>50% unnamed columns)"
        entry = {"sheet": name,
                 "triage": "skipped" if reason else "data",
                 "skip_reason": reason}
        if not reason:
            entry.update(profile_frame(df))
        else:
            entry.update({"n_rows": int(len(df)), "n_cols": int(df.shape[1])})
        sheets.append(entry)
    return {"format": "xlsx", "sheets": sheets,
            "n_sheets": len(xls.sheet_names),
            "n_data_sheets": sum(1 for s in sheets if s["triage"] == "data")}


def classify_json(obj) -> str:
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj):
            return "records_array"
        return "scalar_array"
    if isinstance(obj, dict):
        list_of_dicts = [k for k, v in obj.items()
                         if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)]
        if list_of_dicts:
            return "nested_records"
        return "config_like"
    return "scalar"


def profile_json(path: Path) -> dict:
    enc = detect_encoding(path)
    text = path.read_text(encoding=enc, errors="replace")
    suffix = path.suffix.lower()
    if suffix in (".jsonl", ".ndjson"):
        records = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
        df = pd.json_normalize(records, sep="_")
        out = {"format": "jsonl", "encoding": enc, "json_shape": "records_array"}
        out.update(profile_frame(df))
        return out

    obj = json.loads(text)
    shape = classify_json(obj)
    out = {"format": "json", "encoding": enc, "json_shape": shape}
    if shape == "records_array":
        out.update(profile_frame(pd.json_normalize(obj, sep="_")))
    elif shape == "nested_records":
        key = max((k for k, v in obj.items()
                   if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)),
                  key=lambda k: len(obj[k]))
        out["record_path"] = key
        out.update(profile_frame(pd.json_normalize(obj[key], sep="_")))
    else:
        out["note"] = ("config-like JSON (single object of scalars) — not a record "
                       "dataset; per tabular-rules.md this file should be declined")
    return out


def profile_parquet(path: Path) -> dict:
    df = pd.read_parquet(path)
    out = {"format": "parquet"}
    out.update(profile_frame(df))
    return out


# ---------------------------------------------------------------- main

def profile_file(path: Path) -> dict:
    entry = {"path": str(path.resolve()), "size_bytes": path.stat().st_size}
    suffix = path.suffix.lower()
    try:
        if suffix in TEXT_EXT:
            entry.update(profile_text(path))
        elif suffix in EXCEL_EXT:
            entry.update(profile_excel(path))
        elif suffix in JSON_EXT:
            entry.update(profile_json(path))
        elif suffix in PARQUET_EXT:
            entry.update(profile_parquet(path))
        else:
            entry["error"] = f"unsupported extension for tabular profiler: {suffix}"
    except Exception as e:
        entry["error"] = f"{type(e).__name__}: {e}"
    return entry


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    parser.add_argument("--out", required=True, help="output directory for profile.json")
    args = parser.parse_args()

    paths = []
    for f in args.files:
        p = Path(f)
        if p.is_file():
            paths.append(p)
        else:
            # allow globs the shell didn't expand (Windows)
            paths.extend(sorted(q for q in p.parent.glob(p.name) if q.is_file()))
    if not paths:
        print("No input files found.", file=sys.stderr)
        sys.exit(2)

    profile = {
        "generated_by": "clean-data/scripts/profile_tabular.py",
        "python": sys.version.split()[0],
        "pandas": pd.__version__,
        "files": [profile_file(p) for p in paths],
    }

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "profile.json"
    out_path.write_text(json.dumps(jsonable(profile), indent=2), encoding="utf-8")

    n_err = sum(1 for f in profile["files"] if "error" in f)
    print(f"Profiled {len(paths)} file(s), {n_err} error(s). Wrote {out_path.resolve()}")


if __name__ == "__main__":
    main()
