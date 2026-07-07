# Tabular rule catalog — CSV / TSV / Excel / JSON / JSONL / Parquet

Libraries: pandas, openpyxl (xlsx), pyarrow (parquet), charset_normalizer (encoding).
Profile input: `profile.json` from `scripts/profile_tabular.py`.

Threshold constants (referenced below):
- `PARSE_OK = 0.95` — min fraction of non-null values that must parse to coerce a dtype
- `COL_MISSING_DROP = 0.95` — min missing fraction to drop a column
- `INVALID_SMALL = 0.01` — max affected fraction for auto drop/clip of invalid values

## Reading & structure

| Profile finding | Default auto-clean rule |
|---|---|
| Detected encoding ≠ utf-8 | Read with detected encoding; always re-emit output as UTF-8 |
| Detected delimiter (`,` `;` `\t` `\|`) | Use it; TSV in → TSV out, else CSV in → CSV out |
| Junk preamble rows before the real header | Skip rows until the consistent-width header (profiler reports `header_row`) |
| Duplicate column names | Suffix later occurrences `_2`, `_3`, ... |
| `Unnamed: N` columns from index leaks | If values are 0..n-1 sequential → drop (it is an index); else rename `col_N` |
| Column names messy | Mechanical normalization ONLY: strip, lowercase, spaces/special chars → `_` (snake_case). Full old→new mapping goes in the report. Never semantic renames or translations |

## Values

| Profile finding | Default auto-clean rule |
|---|---|
| Object column, ≥95% parses as numeric | Coerce with `pd.to_numeric(errors="coerce")`; report count of newly-NaN cells |
| Object column, ≥95% parses as datetime | Coerce; `dayfirst` decided by the profiler's disambiguation vote (values with day>12) |
| Leading/trailing/repeated whitespace | Strip + collapse on all object columns |
| Categorical variants differing ONLY by case/whitespace (`"Jakarta "` vs `"jakarta"`) | Merge to the most frequent variant; merge map in report. Fuzzy/typo merging: never automatic |
| Missing-value sentinels: `"" NA N/A na n/a null NULL None none - ? #N/A #REF! nan NaN` | Normalize to NaN. NUMERIC sentinels (-999, -9999, 9999) → flag only, never converted |
| Fully empty rows | Drop |
| Column > 95% missing | Drop; list each with its missing % in the report |
| Exact duplicate rows | `drop_duplicates()` (all columns). Key-based near-dupes → flag only |
| Negative/invalid in measure-like columns (name matches `qty\|quantity\|units\|price\|amount\|revenue\|sales\|cost\|stock\|inventory\|delivered\|age\|count\|weight\|duration`) | If affected fraction < 1%: sales-like (`units/qty/price/amount/revenue/sales/cost`) → DROP those rows (`price` invalid means `<= 0`); inventory-like (`stock/inventory/delivered`) → `clip(lower=0)`. If ≥ 1% → flag only (systematic issue, not noise) |
| IQR outliers (1.5×) | Count reported per numeric column; NEVER removed (commented-out block in script per script-style.md) |
| Dates outside [1970-01-01, today + 1 year] | Flag only, never nulled |

## Format specifics

| Case | Rule |
|---|---|
| JSON array of records | `pd.json_normalize(sep="_")` → treat as tabular |
| JSON nested lists of scalars | Join to `"; "`-separated string |
| JSON lists of dicts inside records | Keep as JSON string, flag for user (explode is a modeling decision) |
| JSONL / NDJSON | Read line-wise, then as records above |
| Config-like JSON (single object, mostly scalar values — e.g. kpis.json) | NOT a dataset. Decline this file with one explanatory line; no output for it |
| Excel multi-sheet | Profile every sheet. Sheets failing triage (merged-cell dashboards, chart sheets, < 2 data rows, < 2 columns) → skip with stated reason. Each data sheet cleaned separately → `<file>_<sheet>_clean.csv` |
| Parquet | Read via pyarrow; output parquet (preserve dtypes). If pyarrow unattainable on every interpreter → CSV fallback with a warning in the report |
| Output naming | `<name>_clean.<ext>` per input file (or per sheet) |

## Never automatic (flag-only, always)

- Imputation of any kind (mean/median/mode/ffill/interpolate)
- Statistical outlier removal
- Fuzzy/typo category merging (only exact case/whitespace merges are allowed)
- Semantic column renames or translations
- Row aggregation/resampling
- Dropping columns below the 95%-missing bar
- Dtype coercion below the 95% parse bar
- Converting numeric sentinels (-999 etc.) to NaN
