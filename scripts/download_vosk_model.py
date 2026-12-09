"""One-time helper script to download an offline Vosk English model (Indian English default)."""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.paths import MODELS_DIR, ensure_directories

VOSK_MODELS = {
    "en-in": (
        "vosk-model-small-en-in-0.4",
        "https://alphacephei.com/vosk/models/vosk-model-small-en-in-0.4.zip",
    ),
    "en-us": (
        "vosk-model-small-en-us-0.15",
        "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
    ),
    "te": (
        "vosk-model-small-te-0.42",
        "https://alphacephei.com/vosk/models/vosk-model-small-te-0.42.zip",
    ),
}


def download_vosk_model(variant: str = "en-in") -> Path:
    """Download and extract the selected offline Vosk small model (~36-40 MB)."""
    ensure_directories()
    folder_name, url = VOSK_MODELS[variant]
    target_dir = MODELS_DIR / folder_name
    archive_path = MODELS_DIR / f"{folder_name}.zip"

    if target_dir.exists() and any(target_dir.iterdir()):
        print(f"Vosk model already exists at: {target_dir}")
        return target_dir

    print(f"Downloading Vosk offline model ({variant}) from:\n  {url}")
    with requests.get(url, stream=True, timeout=60) as response:
        response.raise_for_status()
        total = int(response.headers.get("content-length", 0))
        downloaded = 0
        with archive_path.open("wb") as fh:
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if not chunk:
                    continue
                fh.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    pct = (downloaded / total) * 100
                    print(f"\rProgress: {pct:5.1f}% ({downloaded // (1024 * 1024)} MB)", end="")
    print("\nExtracting model archive...")
    with zipfile.ZipFile(archive_path, "r") as zf:
        zf.extractall(MODELS_DIR)

    archive_path.unlink(missing_ok=True)
    print(f"Model ready at: {target_dir}")
    return target_dir


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download offline Vosk speech recognition model.")
    parser.add_argument("--variant", choices=("en-in", "en-us", "te"), default="en-in")
    args = parser.parse_args()
    download_vosk_model(args.variant)
