"""Deterministic media profiler for the clean-data skill.

Usage:
    python profile_media.py images <folder|files...> --out <dir>
    python profile_media.py geo    <folder|files...> --out <dir>
    python profile_media.py video  <folder|files...> --out <dir>
    python profile_media.py audio  <folder|files...> --out <dir>

Writes <dir>/manifest.csv (one row per file: metrics + suggested keep/drop/flag + reason)
and <dir>/profile.json (aggregates + skipped_checks). Measures only — never modifies,
moves, or deletes input files. Missing optional libraries degrade only their own checks
(recorded in profile.json["skipped_checks"]).
"""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

# Thresholds (mirror the references/*-rules.md catalogs)
DHASH_HAMMING_MAX = 5
BLUR_DROP, BLUR_FLAG = 50.0, 100.0
EXPOSURE_DROP, EXPOSURE_FLAG = 0.80, 0.30
MIN_RESOLUTION = 256
NODATA_DROP = 0.99
CLOUD_FLAG = 0.60
SILENT_DBFS, SILENT_FRACTION = -60.0, 0.98
CLIP_FRACTION = 0.01
VIDEO_FULL_DECODE_MAX = 500 * 1024 * 1024
BLACK_FLAG = 0.50

EXTS = {
    "images": {".jpg", ".jpeg", ".png", ".bmp", ".webp"},
    "geo": {".tif", ".tiff"},
    "video": {".mp4", ".mov", ".avi", ".mkv", ".webm"},
    "audio": {".wav", ".mp3", ".flac", ".m4a", ".ogg"},
}

SKIPPED: list[str] = []


# ---------------------------------------------------------------- shared helpers

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dhash_from_pil(img) -> int:
    """64-bit difference hash. img: PIL Image."""
    g = img.convert("L").resize((9, 8))
    px = g.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def collect_files(inputs: list[str], exts: set[str]) -> list[Path]:
    out: list[Path] = []
    for item in inputs:
        p = Path(item)
        if p.is_dir():
            out.extend(q for q in sorted(p.rglob("*"))
                       if q.is_file() and q.suffix.lower() in exts
                       and "cleaned" not in q.parts)
        elif p.is_file():
            out.append(p)
        else:
            out.extend(sorted(q for q in p.parent.glob(p.name) if q.is_file()))
    return out


def apply_exact_dups(rows: list[dict]) -> None:
    """Mark later files with the same sha256 as exact dups of the first."""
    seen: dict[str, str] = {}
    for r in rows:
        if r.get("action") == "drop" or not r.get("sha256"):
            continue
        k = r["sha256"]
        if k in seen:
            r["action"], r["reason"] = "drop", f"exact_dup of {seen[k]}"
        else:
            seen[k] = r["file"]


def group_near_dups(rows: list[dict], key_fn, quality_fn) -> None:
    """Greedy dHash clustering among non-dropped rows; keep best quality_fn member."""
    live = [r for r in rows if r.get("action") != "drop" and r.get("dhash") is not None]
    buckets: dict = defaultdict(list)
    for r in live:
        buckets[key_fn(r)].append(r)
    for bucket in buckets.values():
        groups: list[list[dict]] = []
        for r in bucket:
            for g in groups:
                if hamming(int(r["dhash"]), int(g[0]["dhash"])) <= DHASH_HAMMING_MAX:
                    g.append(r)
                    break
            else:
                groups.append([r])
        for g in groups:
            if len(g) < 2:
                continue
            keeper = max(g, key=quality_fn)
            for r in g:
                if r is not keeper:
                    r["action"], r["reason"] = "drop", f"near_dup of {keeper['file']}"


def write_outputs(modality: str, rows: list[dict], aggregates: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    for r in rows:
        for k in r:
            if k not in fields:
                fields.append(k)
    with (out_dir / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    actions = Counter(r.get("action", "keep") for r in rows)
    reasons = Counter(r.get("reason") for r in rows if r.get("reason"))
    flags = Counter(f for r in rows for f in str(r.get("flags", "")).split(";") if f)
    profile = {
        "generated_by": f"clean-data/scripts/profile_media.py {modality}",
        "python": sys.version.split()[0],
        "n_files": len(rows),
        "actions": dict(actions),
        "reasons": dict(reasons),
        "flags": dict(flags),
        "skipped_checks": SKIPPED,
        **aggregates,
    }
    (out_dir / "profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    print(f"Profiled {len(rows)} file(s): {dict(actions)}. "
          f"Wrote {(out_dir / 'manifest.csv').resolve()} and profile.json")


# ---------------------------------------------------------------- images

def run_images(files: list[Path], out_dir: Path, geo_mode: bool = False) -> None:
    try:
        import numpy as np
        from PIL import Image, ExifTags, ImageFile
        ImageFile.LOAD_TRUNCATED_IMAGES = False
    except Exception as e:  # ImportError, or SystemError from a broken binary wheel
        sys.exit(f"images profiler needs a working Pillow + numpy: {e} "
                 f"(pip install pillow numpy; on import errors try another "
                 f"interpreter, e.g. py -3.12)")

    gps_tag = next((k for k, v in ExifTags.TAGS.items() if v == "GPSInfo"), None)

    def laplacian_var(gray: "np.ndarray") -> float:
        g = gray.astype("float64")
        lap = (-4 * g[1:-1, 1:-1] + g[:-2, 1:-1] + g[2:, 1:-1]
               + g[1:-1, :-2] + g[1:-1, 2:])
        return float(lap.var())

    rows = []
    for p in files:
        r: dict = {"file": str(p), "size_bytes": p.stat().st_size,
                   "action": "keep", "reason": "", "flags": ""}
        try:
            r["sha256"] = sha256_file(p)
            with Image.open(p) as im:
                im.verify()
            with Image.open(p) as im:
                im.load()
                r["width"], r["height"], r["format"] = im.width, im.height, im.format
                small = im.copy()
                small.thumbnail((1024, 1024))
                r["dhash"] = dhash_from_pil(small)
                gray = np.asarray(small.convert("L"))
                r["laplacian_var"] = round(laplacian_var(gray), 2)
                r["pct_blown"] = round(float((gray >= 250).mean()), 4)
                r["pct_black"] = round(float((gray <= 5).mean()), 4)
                exif = im.getexif()
                if exif:
                    r["exif_datetime"] = str(exif.get(306) or exif.get(36867) or "")
                    r["exif_model"] = str(exif.get(272) or "")
                    gps = exif.get_ifd(gps_tag) if gps_tag else None
                    r["has_gps"] = bool(gps and (2 in gps or 4 in gps))
        except Exception as e:
            r["action"], r["reason"] = "drop", f"corrupt ({type(e).__name__})"
            rows.append(r)
            continue

        flags = []
        if min(r["width"], r["height"]) < MIN_RESOLUTION:
            r["action"], r["reason"] = "drop", "low_res"
        elif r["pct_blown"] >= EXPOSURE_DROP:
            r["action"], r["reason"] = "drop", "blown"
        elif r["pct_black"] >= EXPOSURE_DROP:
            r["action"], r["reason"] = "drop", "black"
        elif r["laplacian_var"] < BLUR_DROP:
            r["action"], r["reason"] = "drop", "blurred"
        else:
            if r["laplacian_var"] < BLUR_FLAG:
                flags.append("possibly_blurred")
            if r["pct_blown"] >= EXPOSURE_FLAG:
                flags.append("partly_blown")
            if r["pct_black"] >= EXPOSURE_FLAG:
                flags.append("partly_black")
        if r.get("has_gps"):
            flags.append("gps_exif")
        r["flags"] = ";".join(flags)
        rows.append(r)

    apply_exact_dups(rows)
    group_near_dups(rows, key_fn=lambda r: 0,
                    quality_fn=lambda r: (r.get("width", 0) * r.get("height", 0),
                                          r.get("size_bytes", 0)))
    agg = {"formats": dict(Counter(r.get("format") for r in rows if r.get("format"))),
           "n_with_gps": sum(1 for r in rows if r.get("has_gps"))}
    write_outputs("geo" if geo_mode else "images", rows, agg, out_dir)


# ---------------------------------------------------------------- geo

GEO_TAGS = {34735: "GeoKeyDirectory", 33922: "ModelTiepoint",
            33550: "ModelPixelScale", 34264: "ModelTransformation"}


def run_geo(files: list[Path], out_dir: Path) -> None:
    try:
        import numpy as np
        import tifffile
    except Exception:  # ImportError, or SystemError from a broken binary wheel
        SKIPPED.append("geo checks (tifffile/numpy unavailable — "
                       "install with: pip install tifffile numpy); "
                       "falling back to plain-image profiling via Pillow")
        run_images(files, out_dir, geo_mode=True)
        return

    rows = []
    for p in files:
        r: dict = {"file": str(p), "size_bytes": p.stat().st_size,
                   "action": "keep", "reason": "", "flags": ""}
        try:
            r["sha256"] = sha256_file(p)
            with tifffile.TiffFile(p) as tif:
                page = tif.pages[0]
                tags = {t.code for t in page.tags.values()}
                r["has_geo_tags"] = bool(tags & set(GEO_TAGS))
                r["crs_present"] = 34735 in tags
                nodata_tag = page.tags.get(42113)
                arr = page.asarray()
                r["shape"] = "x".join(map(str, arr.shape))
                r["dtype"] = str(arr.dtype)
                r["n_bands"] = int(arr.shape[2]) if arr.ndim == 3 else 1
                # subsample large rasters for stats
                step = max(1, arr.shape[0] // 1024), max(1, arr.shape[1] // 1024)
                sub = arr[::step[0], ::step[1]]
                r["mean"] = round(float(np.asarray(sub, dtype="float64").mean()), 3)
                if nodata_tag is not None:
                    try:
                        nd = float(str(nodata_tag.value).strip())
                        r["pct_nodata"] = round(float((sub == nd).mean()), 4)
                    except ValueError:
                        pass
                if r["n_bands"] >= 3 and sub.dtype == np.uint8:
                    rgb = sub[..., :3].astype("int16")
                    bright = rgb.mean(axis=-1) > 200
                    low_sat = (rgb.max(axis=-1) - rgb.min(axis=-1)) < 20
                    r["pct_cloudy"] = round(float((bright & low_sat).mean()), 4)
        except Exception as e:
            r["action"], r["reason"] = "drop", f"corrupt ({type(e).__name__})"
            rows.append(r)
            continue

        flags = []
        if r.get("pct_nodata", 0) >= NODATA_DROP:
            r["action"], r["reason"] = "drop", "empty_tile"
        elif "int" in r["dtype"] and r["mean"] < 1:
            r["action"], r["reason"] = "drop", "empty_tile"
        else:
            if not r["crs_present"]:
                flags.append("no_crs")
            if r.get("pct_cloudy", 0) >= CLOUD_FLAG:
                flags.append("likely_cloudy")
        r["flags"] = ";".join(flags)
        rows.append(r)

    apply_exact_dups(rows)
    shapes = Counter(r.get("shape") for r in rows if r.get("shape"))
    dtypes = Counter(r.get("dtype") for r in rows if r.get("dtype"))
    agg = {"shapes": dict(shapes), "dtypes": dict(dtypes),
           "mixed_shapes": len(shapes) > 1, "mixed_dtypes": len(dtypes) > 1,
           "n_without_crs": sum(1 for r in rows if r.get("crs_present") is False)}
    write_outputs("geo", rows, agg, out_dir)


# ---------------------------------------------------------------- video

def ffprobe_json(path: Path) -> dict | None:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=120)
        return json.loads(out.stdout) if out.returncode == 0 and out.stdout else None
    except (FileNotFoundError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None


def run_video(files: list[Path], out_dir: Path) -> None:
    import shutil as _sh
    if not _sh.which("ffprobe"):
        sys.exit("video profiler needs ffprobe/ffmpeg on PATH "
                 "(winget install Gyan.FFmpeg, then open a new shell)")
    try:
        from PIL import Image
        pil_ok = True
    except Exception:  # ImportError, or SystemError from a broken binary wheel
        pil_ok = False
        SKIPPED.append("video near-dup frame hashing (Pillow unavailable — "
                       "install with: pip install pillow)")

    def frame_dhash(path: Path, t: float) -> int | None:
        if not pil_ok:
            return None
        try:
            out = subprocess.run(
                ["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path),
                 "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                capture_output=True, timeout=120)
            if out.returncode != 0 or not out.stdout:
                return None
            import io
            return dhash_from_pil(Image.open(io.BytesIO(out.stdout)))
        except Exception:
            return None

    rows = []
    for p in files:
        r: dict = {"file": str(p), "size_bytes": p.stat().st_size,
                   "action": "keep", "reason": "", "flags": ""}
        r["sha256"] = sha256_file(p)
        meta = ffprobe_json(p)
        vstreams = [s for s in (meta or {}).get("streams", [])
                    if s.get("codec_type") == "video"]
        if not meta or not vstreams:
            r["action"], r["reason"] = "drop", "corrupt (ffprobe failed or no video stream)"
            rows.append(r)
            continue
        v = vstreams[0]
        r["codec"] = v.get("codec_name")
        r["width"], r["height"] = v.get("width"), v.get("height")
        try:
            num, den = (v.get("avg_frame_rate") or "0/1").split("/")
            r["fps"] = round(int(num) / int(den), 2) if int(den) else None
        except ValueError:
            r["fps"] = None
        fmt = meta.get("format", {})
        r["duration_s"] = round(float(fmt.get("duration", 0)), 2)
        r["bit_rate"] = int(fmt.get("bit_rate", 0) or 0)

        flags = []
        # full-decode + black/frozen detection in one pass
        if p.stat().st_size <= VIDEO_FULL_DECODE_MAX:
            try:
                dec = subprocess.run(
                    ["ffmpeg", "-v", "info", "-i", str(p),
                     "-vf", "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=-60dB:d=2",
                     "-an", "-f", "null", "-"],
                    capture_output=True, text=True, timeout=600)
                stderr = dec.stderr or ""
                if dec.returncode != 0:
                    r["action"], r["reason"] = "drop", "corrupt (decode errors)"
                    rows.append(r)
                    continue
                black_total = sum(
                    float(m) for m in re.findall(r"black_duration:([\d.]+)", stderr))
                freeze_total = sum(
                    float(m) for m in re.findall(r"freeze_duration:\s*([\d.]+)", stderr))
                dur = r["duration_s"] or 1
                r["pct_black"] = round(min(black_total / dur, 1.0), 4)
                r["pct_frozen"] = round(min(freeze_total / dur, 1.0), 4)
                # "all black" = black covers everything but ~2 frames: blackdetect
                # intervals end at the last frame timestamp, short of container duration
                all_black_min = dur - max(2.0 / (r["fps"] or 25.0), 0.25)
                if black_total >= all_black_min:
                    r["action"], r["reason"] = "drop", "all_black"
                    rows.append(r)
                    continue
                if r["pct_black"] > BLACK_FLAG:
                    flags.append("mostly_black")
                if r["pct_frozen"] > BLACK_FLAG:
                    flags.append("mostly_frozen")
            except subprocess.TimeoutExpired:
                flags.append("decode_check_timeout")
        else:
            flags.append("full_decode_skipped_large_file")

        # frame hashes for near-dup (only meaningful with duration)
        if r["duration_s"] > 0:
            hashes = [frame_dhash(p, r["duration_s"] * f) for f in (0.25, 0.5, 0.75)]
            if all(h is not None for h in hashes):
                r["dhash"] = hashes[1]
                r["dhash_25"], r["dhash_75"] = hashes[0], hashes[2]
        r["flags"] = ";".join(flags)
        rows.append(r)

    apply_exact_dups(rows)

    # near-dup: same resolution + duration bucket, all three frame hashes close
    live = [r for r in rows if r["action"] != "drop" and r.get("dhash") is not None]
    for i, a in enumerate(live):
        for b in live[i + 1:]:
            if b["action"] == "drop":
                continue
            if (a["width"], a["height"]) != (b["width"], b["height"]):
                continue
            if abs(a["duration_s"] - b["duration_s"]) > 0.5:
                continue
            if all(hamming(int(a[k]), int(b[k])) <= DHASH_HAMMING_MAX
                   for k in ("dhash_25", "dhash", "dhash_75")):
                loser = a if a["bit_rate"] < b["bit_rate"] else b
                winner = b if loser is a else a
                loser["action"] = "drop"
                loser["reason"] = f"near_dup of {winner['file']}"

    agg = {"codecs": dict(Counter(r.get("codec") for r in rows if r.get("codec")))}
    write_outputs("video", rows, agg, out_dir)


# ---------------------------------------------------------------- audio

def run_audio(files: list[Path], out_dir: Path) -> None:
    try:
        import numpy as np
        import soundfile as sf
    except Exception as e:  # ImportError, or SystemError from a broken binary wheel
        sys.exit(f"audio profiler needs a working soundfile + numpy: {e} "
                 f"(pip install soundfile numpy; on import errors try another "
                 f"interpreter, e.g. py -3.12)")
    import shutil as _sh
    ffmpeg = _sh.which("ffmpeg")

    def read_audio(path: Path):
        try:
            data, rate = sf.read(path, always_2d=True)
            return data, rate, None
        except Exception as e:
            if ffmpeg is None:
                return None, None, f"unreadable and no ffmpeg for decode ({e})"
            fd, tmp_name = tempfile.mkstemp(suffix=".wav")
            os.close(fd)  # Windows: unlink fails while our own fd is open
            tmp = Path(tmp_name)
            try:
                dec = subprocess.run(
                    [ffmpeg, "-v", "error", "-y", "-i", str(path), str(tmp)],
                    capture_output=True, timeout=300)
                if dec.returncode != 0:
                    return None, None, "corrupt (ffmpeg decode failed)"
                data, rate = sf.read(tmp, always_2d=True)
                return data, rate, None
            except Exception as e2:
                return None, None, f"corrupt ({type(e2).__name__})"
            finally:
                tmp.unlink(missing_ok=True)

    rows = []
    for p in files:
        r: dict = {"file": str(p), "size_bytes": p.stat().st_size,
                   "action": "keep", "reason": "", "flags": ""}
        r["sha256"] = sha256_file(p)
        data, rate, err = read_audio(p)
        if err or data is None or len(data) == 0:
            r["action"], r["reason"] = "drop", err or "corrupt (0 frames)"
            rows.append(r)
            continue
        r["sample_rate"] = int(rate)
        r["channels"] = int(data.shape[1])
        r["duration_s"] = round(len(data) / rate, 2)

        mono = data.mean(axis=1)
        frame = max(1, int(rate * 0.1))
        n_frames = max(1, len(mono) // frame)
        trimmed = mono[: n_frames * frame].reshape(n_frames, frame)
        rms = np.sqrt((trimmed.astype("float64") ** 2).mean(axis=1))
        dbfs = 20 * np.log10(np.maximum(rms, 1e-12))
        r["pct_silent_frames"] = round(float((dbfs < SILENT_DBFS).mean()), 4)
        r["pct_clipped"] = round(float((np.abs(mono) >= 0.999).mean()), 5)

        flags = []
        if r["pct_silent_frames"] >= SILENT_FRACTION:
            r["action"], r["reason"] = "drop", "silent"
        elif r["pct_clipped"] > CLIP_FRACTION:
            flags.append("clipped")
        r["flags"] = ";".join(flags)
        rows.append(r)

    apply_exact_dups(rows)
    rates = Counter(r.get("sample_rate") for r in rows
                    if r.get("sample_rate") and r["action"] != "drop")
    agg = {"sample_rates": {str(k): v for k, v in rates.items()},
           "mixed_sample_rates": len(rates) > 1,
           "modal_sample_rate": rates.most_common(1)[0][0] if rates else None}
    write_outputs("audio", rows, agg, out_dir)


# ---------------------------------------------------------------- main

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("modality", choices=["images", "geo", "video", "audio"])
    parser.add_argument("inputs", nargs="+")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    files = collect_files(args.inputs, EXTS[args.modality])
    if not files:
        print(f"No {args.modality} files found in {args.inputs}", file=sys.stderr)
        sys.exit(2)

    out_dir = Path(args.out)
    {"images": run_images, "geo": run_geo,
     "video": run_video, "audio": run_audio}[args.modality](files, out_dir)


if __name__ == "__main__":
    main()
