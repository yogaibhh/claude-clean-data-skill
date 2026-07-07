# Image rule catalog — drone photos & generic images (.jpg .jpeg .png .bmp .webp)

Libraries: Pillow + numpy ONLY (dHash and Laplacian variance are implemented inside
`scripts/profile_media.py` — no opencv, no imagehash).
Profile input: `manifest.csv` + `profile.json` from `scripts/profile_media.py images <folder>`.

The profiler already suggests `keep` / `drop` / `flag` per file with a reason.
Your job (Step 4): sanity-check the suggestions against this catalog, then have the
generated script copy keepers to `cleaned\files\`.

| Check | Rule | Threshold |
|---|---|---|
| Corrupt | `Image.open` + `verify()` THEN reopen + full `load()` (verify alone misses truncation) → drop `corrupt` | — |
| Exact duplicate | SHA-256 of file bytes → keep first (sorted by path), drop rest as `exact_dup of <keeper>` | — |
| Near duplicate | 64-bit dHash, Hamming distance ≤ 5 → group; keep the highest-resolution member (tie → largest file size), drop rest as `near_dup of <keeper>` | ≤ 5 |
| Blur | Laplacian variance on grayscale (downscaled to ≤1024 px) | < 50 → drop `blurred`; 50–100 → keep + flag `possibly_blurred` |
| Exposure | Fraction of grayscale pixels ≥250 (blown) or ≤5 (black) | ≥ 80% → drop `blown`/`black`; ≥ 30% → keep + flag |
| Min resolution | width or height < 256 px → drop `low_res` | 256 |
| Format | No conversion by default; mixed formats noted in report with a suggested normalization command (not run) | — |
| EXIF / GPS | Extract DateTimeOriginal, camera model, GPS lat/lon/alt → manifest columns. NEVER stripped. GPS presence → privacy note in report §4 | — |

## Never automatic

- Resizing, re-encoding, format conversion
- EXIF stripping (privacy decision belongs to the user)
- Rotation "fixes" (EXIF orientation is metadata, not an error)
- Color correction of any kind
- Deleting originals (additive-only invariant)
