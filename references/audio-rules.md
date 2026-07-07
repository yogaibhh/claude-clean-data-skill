# Audio rule catalog — .wav .mp3 .flac .m4a .ogg

Libraries: soundfile + numpy (NOT librosa — heavy numba dependency; NOT pydub —
unmaintained). MP3/M4A that soundfile can't open are decoded to a temp WAV via the
already-required ffmpeg, then analyzed; the temp is deleted afterward.

Profile input: `manifest.csv` + `profile.json` from `scripts/profile_media.py audio <folder>`.

| Check | Rule |
|---|---|
| Corrupt | Fails to open/decode, or 0 frames → drop `corrupt` |
| Metadata | sample rate, channels, duration, subtype/bit depth → manifest |
| Exact duplicate | SHA-256 of file bytes → drop `exact_dup of <keeper>` |
| Silence | RMS < −60 dBFS over ≥ 98% of 100 ms frames → drop `silent` |
| Clipping | > 1% of samples at ≥ 0.999 full scale → keep + flag `clipped` (clipping is not fixable, only removable — the user decides) |
| Mixed sample rates | If the set has mixed rates: generated script resamples all to the MODAL rate (documented in report; reversible from raw). Uniform rates → untouched |
| Loudness normalization | NEVER automatic — generated script includes a commented-out peak-normalize block the user can opt into |

## Never automatic

- Loudness/peak normalization
- Noise reduction, filtering, effects
- Format conversion (except the documented modal-rate resample for mixed-rate sets)
- Trimming silence from otherwise non-silent files
- Deleting originals
