# Video rule catalog — .mp4 .mov .avi .mkv .webm

Binaries: ffmpeg + ffprobe (check_deps reports their paths).
- Not installed → `winget install Gyan.FFmpeg` (needs a new shell for PATH), or
  `pip install imageio-ffmpeg` as fallback — NOTE: imageio-ffmpeg ships ffmpeg only,
  NO ffprobe; the profiler then parses `ffmpeg -i` stderr for metadata instead.

Profile input: `manifest.csv` + `profile.json` from `scripts/profile_media.py video <folder>`.

| Check | Rule |
|---|---|
| Corrupt | `ffprobe -v error -show_streams` fails OR no video stream → drop `corrupt`. Files < 500 MB additionally get a full-decode check (`ffmpeg -v error -i f -f null -`); decode errors → drop `corrupt` |
| Metadata | duration, codec, WxH, fps, bitrate via `ffprobe -print_format json` → manifest |
| Exact duplicate | SHA-256 of file bytes → drop `exact_dup of <keeper>` |
| Near duplicate | Candidates = same resolution AND duration within ±0.5 s. Confirm: dHash of frames at 25%/50%/75% ALL within Hamming ≤ 5 → keep highest-bitrate member, drop rest `near_dup of <keeper>` |
| Black content | `blackdetect=d=0.5:pix_th=0.10`: black covers all but ≤ max(2 frames, 0.25 s) of the duration → drop `all_black` (detected intervals end at the last frame timestamp, short of container duration); > 50% → keep + flag `mostly_black` |
| Frozen content | `freezedetect=n=-60dB:d=2`: frozen > 50% of duration → keep + flag `mostly_frozen` |

## Never automatic

- Re-encoding, transcoding, container changes
- Trimming or cutting
- Resolution/fps changes
- Deleting originals
