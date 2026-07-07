# Geospatial rule catalog — GeoTIFF / satellite tiles (.tif .tiff with geo tags)

Engine order (availability decides, profiler handles it):
1. **tifffile + numpy** (primary — pure Python, reads pixels AND GeoTIFF tags)
2. rasterio — ONLY if the user explicitly asks for full geo validation (heavy GDAL install)
3. Pillow fallback — file treated as a plain image; every geo check recorded as skipped

Profile input: `manifest.csv` + `profile.json` from `scripts/profile_media.py geo <folder>`.
A `.tif` without geo tags (34735/33922) is routed to image-rules.md instead.

| Check | Rule |
|---|---|
| Validity | File opens, ≥1 page, dtype readable → else drop `corrupt` |
| CRS presence | GeoKeyDirectoryTag (34735) / ModelTiepointTag (33922) present? Missing → **flag `no_crs`** — NEVER guess or assign a CRS |
| NoData | GDAL_NODATA tag (42113) read; % NoData pixels in manifest. ≥ 99% NoData → drop `empty_tile` |
| Black/empty tile | Mean pixel value < 1 (uint types) → drop `empty_tile` |
| Cloud heuristic | RGB-like rasters only: ≥ 60% pixels bright (>200) AND low-saturation (max−min < 20) → **flag `likely_cloudy`** — never auto-drop (snow/sand/ice false positives) |
| Bands / dtype / shape | Inventoried in manifest; mixed shapes or dtypes across a tile set → flag in report (mosaic consistency issue) |
| Exact duplicate | SHA-256 → drop `exact_dup of <keeper>` |

## Never automatic

- Reprojection or CRS assignment
- Resampling / rescaling pixel values
- Any pixel modification (cloud removal, gap filling)
- Mosaicking or tiling changes
- Dropping `likely_cloudy` or `no_crs` tiles (flag-only)
