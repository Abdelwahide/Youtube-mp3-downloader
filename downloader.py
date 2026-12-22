"""
YouTube MP3 Downloader - Core module
Downloads YouTube videos and converts them to MP3 audio files using yt-dlp.
"""

import os
import re
import shutil
import tempfile
import threading
from urllib.parse import urlparse, parse_qs
import yt_dlp


DEFAULT_OUTPUT_DIR = os.path.join(os.path.expanduser("~"), "Music", "YouTube-Downloads")
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_LOCAL_FFMPEG_DIR = os.path.join(_SCRIPT_DIR, "ffmpeg_bin")
DEFAULT_COOKIES_FILE = os.path.join(_SCRIPT_DIR, "cookies.txt")
ALLOWED_BROWSERS = ("firefox", "edge", "chrome", "brave", "opera", "vivaldi")
ALLOWED_QUALITIES = ("128", "192", "256", "320")
DEFAULT_QUALITY = "192"

_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}
_VIDEO_ID_RE = re.compile(r"^[\w-]{6,20}$")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class DownloadCancelled(Exception):
    """Raised when a download is cancelled via a threading.Event."""


def _clean_error_message(raw_error: str) -> str:
    """Strip ANSI escape codes and translate common yt-dlp auth/lock errors."""
    msg = _ANSI_RE.sub("", str(raw_error)).strip()
    lower = msg.lower()

    if "confirm you're not a bot" in lower or "sign in to confirm" in lower:
        return (
            "YouTube demande une authentification (vérification anti-bot). "
            "Connectez-vous à YouTube dans votre navigateur, puis importez un fichier "
            "cookies.txt (ou sélectionnez votre navigateur) dans la section « Authentification YouTube ».\n\n"
            f"Détail : {msg}"
        )

    if (
        "could not copy chrome cookie database" in lower
        or "dpapi" in lower
        or ("cookie" in lower and "permission" in lower)
    ):
        return (
            "Impossible de lire les cookies du navigateur (base verrouillée ou chiffrée sous Windows). "
            "Fermez complètement le navigateur ou utilisez plutôt un fichier cookies.txt importé.\n\n"
            f"Détail : {msg}"
        )

    if "requested format is not available" in lower:
        return (
            "Aucun format audio compatible n'a été trouvé pour cette vidéo. "
            "Vérifiez que yt-dlp et Deno sont bien à jour, ou essayez avec des cookies YouTube valides.\n\n"
            f"Détail : {msg}"
        )

    return msg


def _binary_name(base: str) -> str:
    return f"{base}.exe" if os.name == "nt" else base


def _find_ffmpeg_dir() -> str | None:
    """Find directory containing BOTH ffmpeg and ffprobe executables."""
    ffmpeg_name = _binary_name("ffmpeg")
    ffprobe_name = _binary_name("ffprobe")

    # 1. Local bundled ffmpeg_bin/
    if (
        os.path.isfile(os.path.join(_LOCAL_FFMPEG_DIR, ffmpeg_name))
        and os.path.isfile(os.path.join(_LOCAL_FFMPEG_DIR, ffprobe_name))
    ):
        return _LOCAL_FFMPEG_DIR

    # 2. System PATH (both must be available)
    ffmpeg_sys = shutil.which("ffmpeg")
    ffprobe_sys = shutil.which("ffprobe")
    if ffmpeg_sys and ffprobe_sys:
        return os.path.dirname(ffmpeg_sys)

    return None


def check_ffmpeg() -> bool:
    """Check if both ffmpeg and ffprobe are available on the system."""
    return _find_ffmpeg_dir() is not None


def get_ffmpeg_location() -> str | None:
    """Return the directory containing ffmpeg and ffprobe, for yt-dlp's ffmpeg_location option."""
    return _find_ffmpeg_dir()


def _find_deno() -> str | None:
    """Find deno executable — system PATH or Python deno package."""
    path = shutil.which("deno")
    if path:
        return path
    try:
        import deno

        path = deno.find_deno_bin()
        if path and os.path.isfile(path):
            return path
    except Exception:
        pass
    return None


def check_deno() -> bool:
    """Check if a Deno JS runtime is available for yt-dlp EJS solving."""
    return _find_deno() is not None


def extract_video_id(url: str) -> str | None:
    """Extract and validate the YouTube video ID from a URL, or return None."""
    if not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw:
        return None

    if not re.match(r"^https?://", raw, re.IGNORECASE):
        raw = "https://" + raw

    try:
        parsed = urlparse(raw)
    except ValueError:
        return None

    host = (parsed.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        return None

    path = parsed.path or ""

    if host in ("youtu.be", "www.youtu.be"):
        candidate = path.lstrip("/").split("/")[0]
        return candidate if _VIDEO_ID_RE.match(candidate) else None

    if path == "/watch":
        vid = parse_qs(parsed.query).get("v", [None])[0]
        return vid if vid and _VIDEO_ID_RE.match(vid) else None

    for prefix in ("/shorts/", "/live/", "/embed/", "/v/"):
        if path.startswith(prefix):
            candidate = path[len(prefix) :].split("/")[0]
            return candidate if _VIDEO_ID_RE.match(candidate) else None

    return None


def is_valid_youtube_url(url: str) -> bool:
    """Validate that the given string is a supported YouTube video URL."""
    return extract_video_id(url) is not None


def normalize_youtube_url(url: str) -> str:
    """Strip playlist/radio query parameters by normalizing to canonical watch URL when possible."""
    vid = extract_video_id(url)
    if vid:
        return f"https://www.youtube.com/watch?v={vid}"
    return url.strip()


def validate_cookies_content(content: str) -> tuple[bool, str]:
    """Validate that uploaded text looks like a Netscape cookies.txt file."""
    if not content or not content.strip():
        return False, "Le fichier cookies.txt est vide."

    lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
    data_lines = [ln for ln in lines if not ln.startswith("#")]
    if not data_lines:
        return False, "Le fichier cookies.txt ne contient aucun cookie."

    valid_rows = 0
    for ln in data_lines:
        parts = ln.split("\t")
        if len(parts) >= 7:
            valid_rows += 1

    if valid_rows == 0:
        return (
            False,
            "Format invalide : le fichier doit être au format Netscape (colonnes séparées par des tabulations).",
        )

    return True, ""


def _apply_js_runtime(opts: dict) -> None:
    """Configure deno JS runtime for yt-dlp EJS challenge solving."""
    deno_bin = _find_deno()
    if deno_bin:
        opts["js_runtimes"] = {"deno": {"path": deno_bin}}


def _prepare_cookie_opts(
    opts: dict,
    cookies_file: str | None = None,
    cookies_browser: str | None = None,
) -> str | None:
    """
    Attach documented yt-dlp cookie options when configured.
    Copies cookiefile to a temporary file so concurrent yt-dlp calls never race
    when yt-dlp writes cookies back on close. Returns temp file path to clean up.
    """
    if cookies_browser and cookies_browser.lower() in ALLOWED_BROWSERS:
        opts["cookiesfrombrowser"] = (cookies_browser.lower(),)
        return None

    candidate = cookies_file or (
        DEFAULT_COOKIES_FILE if os.path.isfile(DEFAULT_COOKIES_FILE) else None
    )
    if candidate and os.path.isfile(candidate):
        fd, tmp_path = tempfile.mkstemp(prefix="yt_cookies_", suffix=".txt")
        os.close(fd)
        shutil.copyfile(candidate, tmp_path)
        opts["cookiefile"] = tmp_path
        return tmp_path

    return None


def get_video_info(
    url: str,
    cookies_file: str | None = None,
    cookies_browser: str | None = None,
) -> dict:
    """Fetch video metadata without downloading."""
    target_url = normalize_youtube_url(url)
    opts = {
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 15,
    }
    _apply_js_runtime(opts)
    tmp_cookie = _prepare_cookie_opts(
        opts, cookies_file=cookies_file, cookies_browser=cookies_browser
    )

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            return {
                "id": info.get("id", ""),
                "title": info.get("title", "Unknown"),
                "duration": info.get("duration") or 0,
                "thumbnail": info.get("thumbnail", ""),
                "uploader": info.get("uploader") or info.get("channel") or "Unknown",
                "view_count": info.get("view_count") or 0,
            }
    finally:
        if tmp_cookie and os.path.isfile(tmp_cookie):
            try:
                os.remove(tmp_cookie)
            except OSError:
                pass


def download_as_mp3(
    url: str,
    output_dir: str = DEFAULT_OUTPUT_DIR,
    progress_hook=None,
    cookies_file: str | None = None,
    cookies_browser: str | None = None,
    quality: str = DEFAULT_QUALITY,
    cancel_event: threading.Event | None = None,
) -> dict:
    """
    Download a YouTube video and convert it to MP3.

    Args:
        url: YouTube video URL.
        output_dir: Directory where the MP3 file will be saved.
        progress_hook: Optional callback for progress updates.
        cookies_file: Optional path to a Netscape-format cookies.txt file.
        cookies_browser: Optional browser name for yt-dlp cookiesfrombrowser.
        quality: Target MP3 bitrate ('128', '192', '256', '320').
        cancel_event: Optional threading.Event to abort the download cleanly.

    Returns:
        dict with 'status', 'title', 'filepath', 'filename', and optional 'error'.
    """
    if not is_valid_youtube_url(url):
        return {"status": "error", "error": "URL YouTube invalide."}

    if not check_ffmpeg():
        return {
            "status": "error",
            "error": (
                "FFmpeg / FFprobe introuvables ! "
                "Lancez install_ffmpeg.py ou installez FFmpeg puis redémarrez l'application."
            ),
        }

    bitrate = str(quality) if str(quality) in ALLOWED_QUALITIES else DEFAULT_QUALITY
    target_url = normalize_youtube_url(url)
    os.makedirs(output_dir, exist_ok=True)

    result = {"status": "pending", "title": "", "filepath": "", "filename": ""}
    final_paths: list[str] = []

    def _check_cancel():
        if cancel_event and cancel_event.is_set():
            raise DownloadCancelled("Téléchargement annulé par l'utilisateur.")

    def _hook(d):
        _check_cancel()
        if d["status"] == "downloading" and progress_hook:
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            pct = (downloaded / total * 100) if total else 0
            progress_hook(
                {
                    "status": "downloading",
                    "percent": round(min(pct, 100.0), 1),
                    "speed": d.get("speed") or 0,
                    "eta": d.get("eta") or 0,
                }
            )
        elif d["status"] == "finished":
            if progress_hook:
                progress_hook({"status": "converting", "percent": 100, "speed": 0, "eta": 0})

    def _postprocessor_hook(d):
        _check_cancel()
        if d.get("status") == "finished":
            fp = d.get("info_dict", {}).get("filepath")
            if fp and fp.lower().endswith(".mp3"):
                final_paths.append(fp)

    ffmpeg_dir = get_ffmpeg_location()

    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(output_dir, "%(title)s.%(ext)s"),
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": bitrate,
            },
            {
                "key": "FFmpegMetadata",
                "add_metadata": True,
            },
        ],
        "progress_hooks": [_hook],
        "postprocessor_hooks": [_postprocessor_hook],
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "noplaylist": True,
        "windowsfilenames": os.name == "nt",
        "socket_timeout": 30,
        "retries": 3,
    }

    if ffmpeg_dir:
        opts["ffmpeg_location"] = ffmpeg_dir

    _apply_js_runtime(opts)
    tmp_cookie = _prepare_cookie_opts(
        opts, cookies_file=cookies_file, cookies_browser=cookies_browser
    )

    try:
        _check_cancel()
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(target_url, download=True)
            title = info.get("title", "audio")
            if final_paths and os.path.isfile(final_paths[-1]):
                filepath = final_paths[-1]
            else:
                raw_path = ydl.prepare_filename(info)
                filepath = os.path.splitext(raw_path)[0] + ".mp3"
            result.update(
                {
                    "status": "success",
                    "title": title,
                    "filepath": filepath,
                    "filename": os.path.basename(filepath),
                    "quality": bitrate,
                }
            )
    except DownloadCancelled as e:
        result.update({"status": "cancelled", "error": str(e)})
    except yt_dlp.utils.DownloadError as e:
        result.update({"status": "error", "error": _clean_error_message(str(e))})
    except Exception as e:
        result.update(
            {
                "status": "error",
                "error": f"Erreur inattendue : {_clean_error_message(str(e))}",
            }
        )
    finally:
        if tmp_cookie and os.path.isfile(tmp_cookie):
            try:
                os.remove(tmp_cookie)
            except OSError:
                pass

    return result


# --------------- CLI mode ---------------
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage : python downloader.py <URL_YouTube> [dossier_sortie] [qualite_kbps]")
        sys.exit(1)

    if not check_ffmpeg():
        print("FFmpeg / FFprobe introuvables !")
        print("Lancez : python install_ffmpeg.py")
        sys.exit(1)

    url_arg = sys.argv[1]
    out_arg = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUTPUT_DIR
    qual_arg = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_QUALITY

    def cli_progress(data):
        if data["status"] == "downloading":
            print(f"\r  Téléchargement : {data['percent']:.1f}%", end="", flush=True)
        elif data["status"] == "converting":
            print("\n  Conversion en MP3…")

    print(f"Téléchargement depuis : {url_arg} ({qual_arg} kbps)")
    res = download_as_mp3(
        url_arg, output_dir=out_arg, progress_hook=cli_progress, quality=qual_arg
    )

    if res["status"] == "success":
        print(f"Terminé ! Fichier : {res['filepath']}")
    else:
        print(f"Erreur : {res['error']}")
        sys.exit(1)
