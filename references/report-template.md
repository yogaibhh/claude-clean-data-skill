# cleaning_report.md — canonical structure

Write the report with exactly these sections, in this order. Keep prose tight; counts in
tables. Absolute paths everywhere.

```markdown
# Cleaning report — <dataset name>

Run: <YYYY-MM-DD HH:MM> · Interpreter: <python path + version> · Skill: clean-data

## 1. Dataset

| | |
|---|---|
| Input | <absolute path(s), file count, total size> |
| Modality / modalities | tabular (csv) / images / ... |
| Output root | <absolute path to cleaned/> |
| Raw → clean | <rows or files: N raw → M clean (K dropped, F flagged)> |

## 2. Profile highlights

Bullet list of the findings that mattered (5–15 bullets): encoding, delimiter, dupes,
missing %, dtype issues, corrupt files, dup groups, blur/silence counts... Only findings —
actions come next.

## 3. Actions taken

| # | Issue (from profile) | Action | Count | Justification |
|---|---|---|---|---|
| 1 | 12 rows units_sold < 0 | dropped rows | 12 | tabular-rules: sales-like col, <1% affected |
| 2 | mixed-case region values | merged to most-frequent variant | 3 groups | tabular-rules: case/whitespace-only merge |

Every row cites its rule catalog OR "researched" (details in §6).

## 4. Flagged for manual review (no action taken)

| Finding | Count | Why not automatic | How to act |
|---|---|---|---|
| IQR outliers in price_unit | 214 | outlier removal is never automatic | uncomment block in clean_<slug>.py |
| GPS EXIF present in 1,240 photos | 1,240 | privacy decision is the user's | see manifest.csv gps columns |

## 5. Dropped inventory

- Tabular: columns dropped (with missing %), row-drop reasons with counts.
- Media: table of dropped files (or reference manifest.csv when > 20): filename, reason
  (corrupt / exact_dup of X / near_dup of X / blurred / silent / empty_tile / ...).

## 6. Method provenance

| Decision | Source |
|---|---|
| all §3 rows marked with a catalog | references/<modality>-rules.md (built-in) |
| <researched decision> | <method name> — <source URL 1>, <source URL 2> |

If nothing was researched: "All decisions from built-in catalogs; no web research needed."

## 7. Reproduce

    <interpreter> <absolute path to clean_<slug>.py>

Requires: <pip packages>. Reads raw from the original location; rewrites cleaned/ only.

## 8. Skipped checks (if any)

<check> SKIPPED (lib unavailable: <pkg> — install with: <cmd>)
```

Notes:
- §4 and §8 may be "None." — never omit the section.
- Media runs: mention manifest.csv explicitly in §2 and §5.
- >2 GB manifest-only mode: state it in §1 in bold.
- Research-track runs: §6 is the heart of the report — every researched rule gets its
  sources; destructive researched rules show ≥2.
