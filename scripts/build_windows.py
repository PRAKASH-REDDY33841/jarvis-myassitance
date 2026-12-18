"""Build a portable Windows JARVIS bundle (JARVIS.exe + zip) using PyInstaller."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DIST_DIR = ROOT_DIR / "dist"
BUILD_DIR = ROOT_DIR / "build"
APP_NAME = "JARVIS"


def main() -> int:
    for folder in (BUILD_DIR, DIST_DIR / APP_NAME):
        if folder.exists():
            shutil.rmtree(folder)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        APP_NAME,
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(BUILD_DIR),
        "--collect-all",
        "vosk",
        "--collect-all",
        "faster_whisper",
        "--collect-all",
        "ctranslate2",
        "--hidden-import",
        "pyttsx3.drivers",
        "--hidden-import",
        "pyttsx3.drivers.sapi5",
        "--hidden-import",
        "win32timezone",
        "--hidden-import",
        "comtypes.gen",
        "--add-data",
        f"{ROOT_DIR / 'config' / 'settings.example.json'};config",
        "--add-data",
        f"{ROOT_DIR / 'README.md'};.",
        str(ROOT_DIR / "main.py"),
    ]

    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=str(ROOT_DIR))

    bundle_dir = DIST_DIR / APP_NAME
    (bundle_dir / "config").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT_DIR / "config" / "settings.example.json", bundle_dir / "config" / "settings.example.json")
    scripts_out = bundle_dir / "scripts"
    scripts_out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT_DIR / "scripts" / "download_vosk_model.py", scripts_out / "download_vosk_model.py")

    # Include the offline Vosk English-India model when present so wake-word & confirmation work out of the box
    vosk_src = ROOT_DIR / "models" / "vosk-model-small-en-in-0.4"
    if vosk_src.exists() and any(vosk_src.iterdir()):
        vosk_dst = bundle_dir / "models" / "vosk-model-small-en-in-0.4"
        vosk_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(vosk_src, vosk_dst, dirs_exist_ok=True)
        print(f"Bundled offline Vosk model: {vosk_dst}")

    zip_base = DIST_DIR / "JARVIS-Windows-x64"
    zip_path = Path(f"{zip_base}.zip")
    if zip_path.exists():
        zip_path.unlink()
    archive = shutil.make_archive(str(zip_base), "zip", root_dir=str(DIST_DIR), base_dir=APP_NAME)
    print(f"Built portable Windows release: {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
