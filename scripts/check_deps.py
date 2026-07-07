"""Report which libraries/binaries are available for the requested modalities.

Usage:
    python check_deps.py --modalities tabular,images,geo,video,audio

Prints a single JSON object to stdout:
    {
      "python": "3.12.4 (C:\\...\\python.exe)",
      "available": {"pandas": "3.0.2", ...},
      "missing": ["pyarrow", ...],
      "install_cmds": {"pyarrow": "<this python> -m pip install pyarrow"},
      "ffmpeg": "C:\\...\\ffmpeg.exe" | null,
      "ffprobe": "C:\\...\\ffprobe.exe" | null
    }

Stdlib only. Never installs anything.
"""

import argparse
import importlib.metadata
import json
import shutil
import sys

MODALITY_PACKAGES = {
    "tabular": ["pandas", "openpyxl", "charset_normalizer", "pyarrow"],
    "images": ["pillow", "numpy"],
    "geo": ["pillow", "numpy", "tifffile"],
    "video": ["numpy"],  # plus ffmpeg/ffprobe binaries, checked separately
    "audio": ["numpy", "soundfile"],
}

# Only needed for specific sub-formats; callers may ignore if absent.
OPTIONAL_NOTES = {
    "pyarrow": "only needed for .parquet files",
    "openpyxl": "only needed for .xlsx files",
    "tifffile": "only needed for GeoTIFF tag reading",
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--modalities", required=True, help="comma-separated")
    args = parser.parse_args()

    modalities = [m.strip().lower() for m in args.modalities.split(",") if m.strip()]
    unknown = [m for m in modalities if m not in MODALITY_PACKAGES]
    if unknown:
        print(json.dumps({"error": f"unknown modalities: {unknown}; known: {list(MODALITY_PACKAGES)}"}))
        sys.exit(2)

    wanted: list[str] = []
    for m in modalities:
        for pkg in MODALITY_PACKAGES[m]:
            if pkg not in wanted:
                wanted.append(pkg)

    available: dict[str, str] = {}
    missing: list[str] = []
    for pkg in wanted:
        try:
            available[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            missing.append(pkg)

    result = {
        "python": f"{sys.version.split()[0]} ({sys.executable})",
        "available": available,
        "missing": missing,
        "install_cmds": {
            pkg: f'"{sys.executable}" -m pip install {pkg}' for pkg in missing
        },
        "notes": {pkg: OPTIONAL_NOTES[pkg] for pkg in missing if pkg in OPTIONAL_NOTES},
        "ffmpeg": shutil.which("ffmpeg"),
        "ffprobe": shutil.which("ffprobe"),
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
