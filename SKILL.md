---
description: Full-auto data cleaning for ANY dataset. Profiles the input, auto-selects
  cleaning rules (built-in catalogs for tabular CSV/TSV/Excel/JSON/JSONL/Parquet,
  images and drone photos, GeoTIFF satellite imagery, video, audio; web-researched
  methods for any other format), generates a reproducible Python cleaning script,
  executes it without a confirmation gate, and writes a markdown cleaning report
  with method provenance. Never modifies raw files - all outputs go to a new
  cleaned/ folder. Use when the user says clean this data, clean my dataset,
  bersihkan data, bersihin data, data cleaning, preprocess, dedupe, remove
  duplicates, fix messy CSV, drop bad rows, handle missing values, find corrupt
  images/videos/audio, or prepare data for analysis or ML.
argument-hint: "<file | folder | glob> [--out <dir>]"
allowed-tools: Bash(python *), Bash(py *), Bash(ffprobe *), Bash(ffmpeg *), PowerShell(python *), PowerShell(py *), WebSearch, WebFetch
---

# clean-data — full-auto dynamic data cleaning

## Contract

- **Input**: `$ARGUMENTS` = a file, a folder, or a glob. Optional `--out <dir>` overrides the output root.
- **Output** (all under `<dataset_dir>\cleaned\`): cleaned file(s), `clean_<slug>.py` (reproducible script), `cleaning_report.md`, `profile.json` (+ `manifest.csv` for media).
- **Invariant — additive only**: NEVER modify, move, or delete any raw input file. Everything is written to the `cleaned\` folder. Re-runs may overwrite `cleaned\`.
- **Full-auto**: never ask the user to confirm a cleaning decision. Decide from the rule catalogs in `references/` (or web research when the catalogs don't cover the case) and document every decision in the report. The ONLY permitted question is input ambiguity (Step 1).
- Actions each rule catalog marks **"never automatic"** are never performed — they are flagged in the report for the user to decide.

## Pipeline

Execute these steps in order. Steps 0 and 2 decide which reference files to read — read only the ones for modalities actually present.

### Step 0 — Interpreter & dependencies

1. Detect modalities first (Step 2 routing table below, extensions only — cheap).
2. Run: `python "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" --modalities <comma-list>`
3. For each missing package: tell the user what is being installed and why (one line), then run the exact `install_cmd` from the JSON output. Do not pre-approve installs silently.
4. **Python-version fallback**: if pip fails ("no matching distribution", build error) OR an installed lib crashes at import/runtime (e.g. `SystemError`/`ImportError` from a binary wheel on an alpha Python), switch the ENTIRE run to `py -3.12` (re-run check_deps with it, install there, use it for every subsequent python invocation). Record which interpreter was used in the report.
5. If a package still cannot be installed: proceed anyway, skip only the checks that need it, and record `SKIPPED (lib unavailable: X — install with: ...)` in the report. Never hard-fail the run for a missing optional lib.

### Step 1 — Input resolution

- `$ARGUMENTS` empty → list data-looking files/folders in the cwd and ask the user which to clean. This is the only question allowed.
- Single file → dataset = that file; `dataset_dir` = its parent folder.
- Folder → recursively enumerate supported/known files, EXCLUDING any existing `cleaned\` folder; `dataset_dir` = the folder.
- Glob → expand it; `dataset_dir` = common parent.
- Output root = `<dataset_dir>\cleaned\` unless `--out` is given.

### Step 2 — Modality detection (routing table)

| Extension | Modality | Rules file | Profiler |
|---|---|---|---|
| .csv .tsv .txt(delimited) | tabular | references/tabular-rules.md | scripts/profile_tabular.py |
| .xlsx .xlsm | tabular (multi-sheet) | references/tabular-rules.md | scripts/profile_tabular.py |
| .json .jsonl .ndjson | tabular (after shape triage) | references/tabular-rules.md | scripts/profile_tabular.py |
| .parquet | tabular | references/tabular-rules.md | scripts/profile_tabular.py |
| .jpg .jpeg .png .bmp .webp | images | references/image-rules.md | scripts/profile_media.py images |
| .tif .tiff | sniff GeoTIFF tag → geo, else images | references/geospatial-rules.md | scripts/profile_media.py geo |
| .mp4 .mov .avi .mkv .webm | video | references/video-rules.md | scripts/profile_media.py video |
| .wav .mp3 .flac .m4a .ogg | audio | references/audio-rules.md | scripts/profile_media.py audio |
| **anything else / no extension** | **RESEARCH TRACK** | references/research-protocol.md | ad-hoc (you write it) |

- `.tif` sniff and unknown-extension signature sniff are done by the profilers / research track; you only route.
- Mixed folder → group files per modality, run Steps 3–6 per group, produce ONE combined report.
- **Research track**: read `references/research-protocol.md` and follow it — sniff the file signature, WebSearch the format and its established cleaning practices, pick a reader library and method, then rejoin the pipeline at Step 3 with a one-off profiler you write in the scratchpad. Unknown formats trigger research, never refusal.

### Step 3 — Profile

- Known modality: run the bundled profiler, e.g.
  `python "${CLAUDE_SKILL_DIR}/scripts/profile_tabular.py" <input...> --out <output_root>`
  `python "${CLAUDE_SKILL_DIR}/scripts/profile_media.py" images <folder> --out <output_root>`
- Profilers write `profile.json` (and `manifest.csv` for media) into the output root. **Read the JSON file, not stdout.**
- Research track: write and run a one-off profiler using the researched reader lib; save its output as `profile.json` in the same shape (per-issue counts) as best fits.

### Step 4 — Rule selection (the decision list)

1. Read the matching `references/*-rules.md` for each modality present.
2. Map every profile finding to a rule: build an explicit decision list — `issue → action → justification (rule or source)`. This list becomes the report's Actions table.
3. Findings that hit a rule marked **never automatic** → add to "Flagged for manual review" instead of acting.
4. **Catalog gap** (finding not covered: odd domain pattern, unfamiliar column semantics, unusual sensor artifact) → targeted WebSearch per `references/research-protocol.md`; adopt the best-supported method; record method + source URLs. Research-derived DESTRUCTIVE actions (dropping data) require ≥2 agreeing sources, else downgrade to flag-only.

### Step 5 — Generate the cleaning script

- Write `clean_<slug>.py` into the output root (`slug` = dataset name, snake_case).
- Follow `references/script-style.md` exactly (it is distilled from the user's own pipeline style).
- Tabular: script reads raw → applies each decision as explicit, commented code → writes cleaned file(s).
- Media: script reads `manifest.csv` → copies keepers into `cleaned\files\` (preserving relative structure) → prints keep/drop counts. If keepers total > 2 GB, do NOT copy — manifest-only mode, stated prominently in the report.
- The script must be re-runnable standalone: `python clean_<slug>.py` reproduces the cleaned output from raw.

### Step 6 — Execute

- Run the generated script with the resolved interpreter from Step 0.
- On failure: diagnose from the traceback, fix the generated script, re-run. Max 3 attempts; after that, report the failure honestly in the report and the chat summary — never pretend success.

### Step 7 — Report

Write `cleaning_report.md` in the output root following `references/report-template.md`. It must include the Actions table (with counts), flagged items, dropped inventory with reasons, reproduction instructions, interpreter + library versions, and a **Method Provenance** section separating catalog-based decisions from web-researched ones (with source URLs).

### Step 8 — Chat summary

5–8 lines: what was cleaned, headline counts (rows/files raw → clean, dropped, flagged), absolute paths to the cleaned output, script, and report. Do not paste the report into chat.

## Failure & edge handling

- Empty folder / nothing matches → say so clearly, list what WAS found, stop. No traceback.
- File with no extension → content-sniff (magic bytes) first, then research track.
- A single corrupt file among many is a DATA issue (profiler records it, cleaning drops it), not a run failure.
- Config-like JSON (single object of scalars, e.g. `kpis.json`) is not a dataset — decline that file with one explanatory line in the report/summary.
