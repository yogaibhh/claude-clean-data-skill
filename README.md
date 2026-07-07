# clean-data — full-auto dynamic data cleaning skill for Claude Code

A [Claude Code Agent Skill](https://code.claude.com/docs/en/skills) that turns "clean this
dataset" into a finished, reproducible pipeline — for basically any kind of data, not just CSVs.

Drop this folder into a project's `.claude/skills/`, then either type `/clean-data <path>`
or just ask Claude in plain language ("bersihin data ini", "dedupe these photos", "find
corrupt videos in this folder") — Claude Code discovers and triggers the skill on its own.

## What it does

1. **Profiles** the input — encoding, delimiters, missing values, duplicates, outliers,
   corrupt files, blur, silence, exposure, GPS/EXIF, GeoTIFF tags, and more, depending on
   what you feed it.
2. **Decides how to clean it** from built-in rule catalogs (thresholds and defaults
   documented in [`references/`](references/)) — or, if the format or issue isn't covered,
   **researches it on the web** (official docs → standards bodies → engineering blogs, in
   that order) and cites its sources. This is the "dynamic" part: an unfamiliar format
   (LiDAR, DICOM, GPX tracks, sensor logs, whatever) triggers research instead of a refusal.
3. **Generates a reproducible Python script** (`clean_<name>.py`) that applies every
   decision explicitly and can be re-run standalone.
4. **Executes it** and writes a markdown report explaining exactly what changed and why.

It runs **full-auto** — no back-and-forth confirming each cleaning decision — but stays
safe because of one hard rule: **it never modifies, moves, or deletes your raw input
files.** Everything it produces goes into a new `cleaned/` folder next to your data.

## Supported data

| Category | Formats |
|---|---|
| Tabular | CSV, TSV, Excel (multi-sheet), JSON / JSONL (incl. nested → flattened), Parquet |
| Images | JPG, PNG, BMP, WebP — including drone photos with EXIF/GPS |
| Geospatial | GeoTIFF / satellite imagery |
| Video | MP4, MOV, AVI, MKV, WebM |
| Audio | WAV, MP3, FLAC, M4A, OGG |
| Anything else | Handled via the web-research track — see [`references/research-protocol.md`](references/research-protocol.md) |

## Example output

```
data/raw/cleaned/
├── FMCG_2022_2024_clean.csv   # cleaned data
├── clean_fmcg_2022_2024.py    # reproducible script — re-run anytime
├── cleaning_report.md         # what changed, why, and where decisions came from
└── profile.json               # raw profiler output
```

Sample report excerpt:

```markdown
## 3. Actions taken
| Issue | Action | Count | Justification |
|---|---|---|---|
| 3 rows units_sold < 0 | dropped rows | 3 | tabular-rules: sales-like col, <1% affected |
| 3 negative stock_available | clipped to 0 | 3 | tabular-rules: inventory-like col |

## 6. Method provenance
All decisions from built-in catalogs; no web research needed.
```

## What it will never do automatically

Every rule catalog documents a "never automatic" list — things like imputing missing
values, removing statistical outliers, fuzzy-merging typo'd categories, stripping EXIF/GPS
metadata, or re-encoding media. These are always **flagged** in the report for a human to
decide, never silently applied.

## Repository layout

```
SKILL.md                       # entry point: frontmatter + the 8-step orchestration pipeline
references/
├── tabular-rules.md           # CSV/TSV/Excel/JSON/JSONL/Parquet rule catalog
├── image-rules.md             # drone & generic image rule catalog
├── geospatial-rules.md        # GeoTIFF/satellite rule catalog
├── video-rules.md             # video rule catalog
├── audio-rules.md             # audio rule catalog
├── research-protocol.md       # how the web-research track works for uncovered cases
├── script-style.md            # style guide the generated clean_<name>.py must follow
└── report-template.md         # canonical structure of cleaning_report.md
scripts/
├── check_deps.py              # reports which libraries/binaries are available
├── profile_tabular.py         # deterministic tabular profiler → profile.json
└── profile_media.py           # deterministic media profiler (images/geo/video/audio) → manifest.csv + profile.json
```

`SKILL.md` is the router: it decides which reference files to read and which profiler to
run based on the input. The profilers are bundled because their measurements are always
the same math; the rule *selection* and script *generation* are left to Claude, since
that's where per-dataset judgment actually matters.

## Requirements

- [Claude Code](https://code.claude.com) with skills support
- Python 3.10+ (the skill lazily installs what it needs per run: `pandas`/`openpyxl` for
  tabular, `pyarrow` for Parquet, `pillow`/`numpy`/`tifffile` for images/geo,
  `soundfile`/`numpy` for audio)
- `ffmpeg`/`ffprobe` on PATH for video (and MP3/M4A decoding in the audio path)

If a dependency can't be installed on your interpreter, the skill degrades gracefully —
it skips only the checks that need it and says so in the report, it never hard-fails the
whole run over one missing optional library.

## Installing

Copy (or `git submodule add`) this folder into your project as
`.claude/skills/clean-data/`, or into `~/.claude/skills/clean-data/` to make it available
across all your projects. Claude Code picks it up automatically — no restart needed.

## Design notes

- Built to Anthropic's official [Agent Skills](https://code.claude.com/docs/en/skills)
  spec: a lean `SKILL.md` router with detail pushed into `references/` (loaded on demand)
  and deterministic work pushed into `scripts/`.
- The generated cleaning scripts intentionally read like hand-written pandas — plain
  functions, explicit commented decisions, no framework — so they're easy to audit and
  safe to hand to someone who's never seen this skill before.
