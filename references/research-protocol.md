# Research protocol — the dynamic layer

How to handle any data type, format, or finding the built-in rule catalogs do not cover.
The point of this skill is that an unknown format triggers RESEARCH, never a refusal.

## When to trigger research

1. **Unknown format**: extension not in the SKILL.md routing table, or no extension at all.
2. **Catalog gap**: a profile finding no rule in the modality's catalog covers (odd domain
   pattern, unfamiliar column semantics, unusual sensor artifact).
3. **Domain-specific data** even in a known container: LiDAR point clouds, DICOM medical
   images, GPS tracks, spectral/sensor logs, genomics files, financial tick data — where
   domain conventions define what "clean" means.
4. **Conflicting catalog rules**: two rules apply and disagree — research the tiebreaker.

## Procedure

### 1. Identify the format

- Read the first bytes (magic numbers) and any text header of one sample file.
- WebSearch, in this order, until you can name the format and its ecosystem:
  - `"<ext> file format"` / `"file starting with <signature> format"`
  - `"python library read <format>"`
  - `"<format> data cleaning best practices"` / `"<domain> dataset preprocessing standard"`

### 2. Rank sources

Prefer, in order:
1. Official library/format documentation and specifications (e.g. readthedocs, format RFCs).
2. Peer-reviewed papers and standards bodies (e.g. OGC, DICOM standard, ASPRS for LiDAR).
3. Established engineering blogs and major-tool docs (e.g. scikit-learn, Kaggle Learn).
4. Forums (Stack Overflow, Reddit) — acceptable for API usage, weakest for method choice.

### 3. Select the method

- Pick the smallest, best-maintained reader library that has wheels for the current
  interpreter (check with a trial `pip install`; on failure use the Step 0 fallback interpreter).
- Derive profiling checks and cleaning rules from the sources. Express each as
  `issue → action → justification (source URL)` in the decision list.
- **Two-source rule**: a DESTRUCTIVE action (dropping rows/files/points) sourced from
  research needs ≥2 independent agreeing sources. One source only → downgrade to flag-only.

### 4. Safety floor (inherited, non-negotiable)

Researched methods obey the same invariants as catalog methods:
- Additive-only: raw inputs are never modified.
- No imputation, no statistical-outlier removal, no lossy re-encoding without flagging
  instead of acting.
- Every researched decision appears in the report's **Method Provenance** section with
  its source URLs — no silent guessing.

### 5. Rejoin the pipeline

- Write a one-off profiler in the session scratchpad using the researched reader;
  emit `profile.json` (and `manifest.csv` if file-level keep/drop applies) into the
  output root, then continue with SKILL.md Steps 4–8 as normal.
- The generated `clean_<slug>.py` must bundle everything needed to re-run (imports,
  the pip package name in a comment header) so it stays reproducible.

## No caching

Do not persist researched rules back into this skill's references. Each run re-researches
what its dataset needs — methods evolve, and datasets differ. (If the user asks to make a
researched method permanent, offer to add it to the catalogs as a separate task.)

## Worked example (GPS track, .gpx)

1. Sniff: XML with `<gpx` root → GPX 1.1 schema (topografix.com spec).
2. Reader: `gpxpy` (official docs on readthedocs).
3. Researched rules typically found: drop points with invalid lat/lon (>±90/±180),
   zero-timestamp points, and exact duplicate (time, lat, lon) points [2+ sources: gpxpy
   docs + GIS StackExchange]; teleport spikes (speed > X m/s between fixes) → flag only
   unless 2 sources agree on a threshold for the activity type.
4. Report cites the spec + both sources per destructive rule.
