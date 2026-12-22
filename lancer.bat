@echo off
title YouTube MP3 Downloader
cd /d "%~dp0"

echo ===================================================
echo   Demarrage de YouTube MP3 Downloader...
echo ===================================================

if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
) else (
    where py >nul 2>&1
    if not errorlevel 1 (
        echo Creation de l'environnement virtuel .venv...
        py -3.14 -m venv .venv 2>nul || py -m venv .venv
    ) else (
        where python >nul 2>&1
        if errorlevel 1 (
            echo [ERREUR] Python n'est pas detecte sur cette machine.
            pause
            exit /b 1
        )
        python -m venv .venv
    )
    if exist ".venv\Scripts\python.exe" (
        set "PY_EXE=.venv\Scripts\python.exe"
        echo Installation des dependances Python...
        "%PY_EXE%" -m pip install -r requirements.txt
    ) else (
        set "PY_EXE=python"
    )
)

:: Auto-install FFmpeg + FFprobe if missing locally and not in PATH
if not exist "ffmpeg_bin\ffmpeg.exe" (
    where ffmpeg >nul 2>&1
    if errorlevel 1 (
        echo FFmpeg absent - telechargement automatique...
        "%PY_EXE%" install_ffmpeg.py
    )
)

"%PY_EXE%" app.py --open-browser

pause
