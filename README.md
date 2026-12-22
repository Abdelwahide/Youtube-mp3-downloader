# 🎵 YouTube → MP3 Downloader

A modern web application (and CLI tool) built with **Python**, **Flask**, **yt-dlp**, and **FFmpeg** to extract and convert audio from YouTube videos into **MP3** files.

---

## ✨ Features

- **Dark & responsive web UI** — quick URL input with *Paste* and *Clear* buttons
- **Instant video preview** — fetches title, channel, duration, and thumbnail
- **Selectable audio quality** — `128`, `192`, `256`, or `320 kbps` with embedded ID3 metadata (`FFmpegMetadata`)
- **Real-time progress tracking** — progress bar, download speed, estimated time remaining (ETA), and **Cancel** button
- **Built-in player & library** — play audio directly in the browser (`<audio>`), download the MP3, and browse previously saved tracks
- **YouTube authentication support** — import a Netscape `cookies.txt` file or select a browser (`Firefox`, `Edge`, `Chrome`, `Brave`)
- **CLI mode** — run directly from the terminal for scripting and automation
- **1-click Windows launcher** — `lancer.bat` automatically sets up `.venv`, installs dependencies + FFmpeg, and opens the browser

---

## 🛠️ Tech Stack

- **Backend:** Python 3.10+, Flask
- **Extraction & JS solver:** `yt-dlp[default]` (`yt-dlp-ejs`) + `deno`
- **Audio conversion:** FFmpeg & FFprobe (auto-installed locally via `install_ffmpeg.py`)
- **Frontend:** HTML5, CSS3, Vanilla JavaScript

---

## 🚀 Installation & Usage

### 1. Clone or download the repository

```bash
git clone https://github.com/YOUR_USERNAME/youtube-mp3-downloader.git
cd youtube-mp3-downloader
```

### 2. Automatic Setup (Windows)

Simply double-click **`lancer.bat`**. On first launch it automatically:
1. Creates a `.venv` virtual environment
2. Installs `yt-dlp[default]`, `deno`, and `flask`
3. Downloads `ffmpeg.exe` & `ffprobe.exe` via `install_ffmpeg.py`
4. Starts the server and opens **http://127.0.0.1:5000**

### 3. Manual Setup (Windows / Linux / macOS)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
python install_ffmpeg.py
python app.py --open-browser
```

### 4. CLI Mode

```bash
python downloader.py "https://www.youtube.com/watch?v=VIDEO_ID"
# Custom output folder and bitrate (128, 192, 256, 320):
python downloader.py "https://www.youtube.com/watch?v=VIDEO_ID" "C:\My Music" 320
```

---

## 📁 Project Structure

```text
youtube-mp3-downloader/
├── app.py               # Flask server, REST API, and web interface
├── downloader.py        # yt-dlp download & MP3 conversion engine (+ CLI)
├── install_ffmpeg.py    # Automatic FFmpeg & FFprobe installer (Windows)
├── lancer.bat           # Windows 1-click launcher (.venv + FFmpeg + browser)
├── requirements.txt     # Python dependencies (yt-dlp[default], deno, flask)
└── test_app.py          # Unit and API test suite (unittest)
```

---

## 🧪 Tests

```bash
python -m unittest test_app.py -v
```

---

## ⚠️ Disclaimer

This project is intended for educational purposes and **personal use only**. Please respect copyright laws and YouTube's Terms of Service.
