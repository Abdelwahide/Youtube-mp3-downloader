"""
Download and install FFmpeg binaries for Windows.
Run this script once before using the YouTube MP3 downloader.
"""

import os
import io
import sys
import zipfile
import shutil
import urllib.request

# Fix encoding on Windows console
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

FFMPEG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ffmpeg_bin")
FFMPEG_URL = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"


def download_ffmpeg():
    """Download and extract ffmpeg + ffprobe to a local directory."""
    if os.path.isfile(os.path.join(FFMPEG_DIR, "ffmpeg.exe")) and \
       os.path.isfile(os.path.join(FFMPEG_DIR, "ffprobe.exe")):
        print("✅ FFmpeg est déjà installé dans", FFMPEG_DIR)
        return FFMPEG_DIR

    os.makedirs(FFMPEG_DIR, exist_ok=True)
    print("📥 Téléchargement de FFmpeg (~80 MB)...")
    print("   Source:", FFMPEG_URL)

    try:
        req = urllib.request.Request(FFMPEG_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read()
    except Exception as e:
        print(f"❌ Échec du téléchargement : {e}")
        raise

    print("📦 Extraction...")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for member in zf.namelist():
            basename = os.path.basename(member)
            if basename in ("ffmpeg.exe", "ffprobe.exe"):
                target = os.path.join(FFMPEG_DIR, basename)
                with zf.open(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                print(f"  ✅ {basename} → {target}")

    # Verify
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        if not os.path.isfile(os.path.join(FFMPEG_DIR, name)):
            print(f"  ❌ {name} introuvable après extraction !")
            raise FileNotFoundError(name)

    print(f"\n✅ FFmpeg installé dans : {FFMPEG_DIR}")
    return FFMPEG_DIR


if __name__ == "__main__":
    download_ffmpeg()
