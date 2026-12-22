"""
YouTube MP3 Downloader - Flask Web Application
Provides a modern web UI to download YouTube videos as MP3.
"""

import os
import sys
import uuid
import time
import threading
import traceback
import webbrowser
from flask import Flask, render_template_string, request, jsonify, send_file
import yt_dlp

from downloader import (
    download_as_mp3,
    get_video_info,
    is_valid_youtube_url,
    check_ffmpeg,
    check_deno,
    validate_cookies_content,
    _clean_error_message,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_COOKIES_FILE,
    ALLOWED_BROWSERS,
    ALLOWED_QUALITIES,
    DEFAULT_QUALITY,
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB max upload

# Thread-safe in-memory store for download tasks
_tasks_lock = threading.Lock()
tasks: dict[str, dict] = {}
_cancel_events: dict[str, threading.Event] = {}
_MAX_TASKS = 100


def _prune_old_tasks() -> None:
    """Keep task store bounded by removing oldest finished tasks."""
    if len(tasks) <= _MAX_TASKS:
        return
    finished_ids = [
        tid
        for tid, t in tasks.items()
        if t.get("status") in ("success", "error", "cancelled")
    ]
    for tid in finished_ids[: max(0, len(tasks) - _MAX_TASKS)]:
        tasks.pop(tid, None)
        _cancel_events.pop(tid, None)


def _update_task(task_id: str, **updates) -> None:
    with _tasks_lock:
        if task_id in tasks:
            tasks[task_id].update(updates)


def _get_task(task_id: str) -> dict | None:
    with _tasks_lock:
        t = tasks.get(task_id)
        return dict(t) if t else None


def _safe_library_path(filename: str) -> str | None:
    """Resolve a filename safely inside DEFAULT_OUTPUT_DIR (prevents path traversal)."""
    if not filename or "/" in filename or "\\" in filename or filename in (".", ".."):
        return None
    base_dir = os.path.realpath(DEFAULT_OUTPUT_DIR)
    candidate = os.path.realpath(os.path.join(base_dir, filename))
    if not candidate.startswith(base_dir + os.sep):
        return None
    if not candidate.lower().endswith(".mp3") or not os.path.isfile(candidate):
        return None
    return candidate


def _validated_browser(raw_browser: str | None) -> str | None:
    if raw_browser and str(raw_browser).lower() in ALLOWED_BROWSERS:
        return str(raw_browser).lower()
    return None


def _validated_quality(raw_quality: str | None) -> str:
    q = str(raw_quality or DEFAULT_QUALITY)
    return q if q in ALLOWED_QUALITIES else DEFAULT_QUALITY


HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>YouTube MP3 Downloader</title>
  <style>
    :root {
      --bg: #0d0f14;
      --card: #161925;
      --surface: #1e2233;
      --border: #2b3048;
      --accent: #e94560;
      --accent-hover: #d6304a;
      --text: #eef0f6;
      --muted: #8b92a8;
      --success: #00c853;
      --warning: #ffb347;
      --radius: 12px;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
      background: radial-gradient(circle at top, #181c2b 0%, var(--bg) 55%);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 28px 16px;
    }
    h1 {
      font-size: 2.2rem;
      margin-bottom: 6px;
      background: linear-gradient(135deg, var(--accent), #ff758c);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      letter-spacing: -0.5px;
    }
    .subtitle { color: var(--muted); margin-bottom: 22px; font-size: .98rem; text-align: center; }

    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 24px;
      width: 100%;
      max-width: 660px;
      box-shadow: 0 12px 36px rgba(0,0,0,.45);
    }

    .input-group { display: flex; gap: 8px; }
    .url-wrap {
      flex: 1;
      display: flex;
      align-items: center;
      background: #0f111a;
      border: 2px solid var(--border);
      border-radius: var(--radius);
      padding-right: 6px;
      transition: border-color .2s;
    }
    .url-wrap:focus-within { border-color: var(--accent); }
    input[type="text"] {
      flex: 1;
      padding: 13px 14px;
      border: none;
      background: transparent;
      color: var(--text);
      font-size: .98rem;
      outline: none;
      min-width: 0;
    }
    input[type="text"]::placeholder { color: #565d75; }

    .icon-btn {
      background: transparent;
      border: none;
      color: var(--muted);
      cursor: pointer;
      padding: 6px 8px;
      border-radius: 8px;
      font-size: .82rem;
      font-weight: 600;
    }
    .icon-btn:hover { background: rgba(255,255,255,.06); color: var(--text); }

    .btn {
      padding: 13px 22px;
      border: none;
      border-radius: var(--radius);
      background: var(--accent);
      color: #fff;
      font-size: .98rem;
      font-weight: 600;
      cursor: pointer;
      transition: background .2s, transform .1s;
      white-space: nowrap;
    }
    .btn:hover { background: var(--accent-hover); }
    .btn:active { transform: scale(.98); }
    .btn:disabled { opacity: .5; cursor: not-allowed; }

    .btn-sm {
      padding: 7px 13px;
      font-size: .84rem;
      border-radius: 8px;
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      cursor: pointer;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-weight: 500;
    }
    .btn-sm:hover { background: #272c42; }
    .btn-success {
      background: rgba(0,200,83,.16);
      border-color: rgba(0,200,83,.45);
      color: #69f0ae;
    }
    .btn-success:hover { background: rgba(0,200,83,.26); }
    .btn-danger {
      background: rgba(233,69,96,.16);
      border-color: rgba(233,69,96,.4);
      color: #ff8a9b;
    }
    .btn-danger:hover { background: rgba(233,69,96,.26); }

    .options-row {
      margin-top: 12px;
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: center;
      justify-content: space-between;
      font-size: .88rem;
      color: var(--muted);
    }
    .options-group {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    select {
      padding: 7px 10px;
      border-radius: 8px;
      background: #0f111a;
      color: var(--text);
      border: 1px solid var(--border);
      font-size: .86rem;
    }

    .banner {
      margin-bottom: 14px;
      padding: 11px 14px;
      border-radius: var(--radius);
      font-size: .88rem;
      display: none;
      line-height: 1.45;
    }
    .banner.warning {
      display: block;
      background: rgba(255,179,71,.12);
      border: 1px solid rgba(255,179,71,.5);
      color: var(--warning);
    }

    .auth-box {
      margin-top: 14px;
      padding: 12px 14px;
      background: rgba(255,255,255,.025);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      font-size: .88rem;
    }
    .auth-box summary {
      cursor: pointer;
      color: var(--muted);
      font-weight: 600;
      display: flex;
      align-items: center;
      justify-content: space-between;
      list-style: none;
    }
    .auth-box summary::-webkit-details-marker { display: none; }
    .auth-content {
      margin-top: 12px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      color: #cbd0df;
      line-height: 1.45;
    }
    .auth-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }

    .pill {
      display: inline-block;
      padding: 3px 10px;
      border-radius: 20px;
      font-size: .75rem;
      font-weight: 600;
      background: rgba(255,255,255,.08);
      color: var(--muted);
    }
    .pill.active { background: rgba(0,200,83,.15); color: var(--success); }
    .hint { color: var(--muted); font-size: .8rem; }
    code {
      background: rgba(255,255,255,.08);
      padding: 1px 5px;
      border-radius: 4px;
      font-size: .84em;
    }

    .preview {
      margin-top: 18px;
      display: none;
      gap: 14px;
      align-items: center;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 12px;
    }
    .preview.visible { display: flex; }
    .preview img {
      width: 120px; height: 68px;
      object-fit: cover; border-radius: 8px;
      flex-shrink: 0;
    }
    .preview-info { min-width: 0; }
    .preview-info h3 {
      font-size: .98rem; margin-bottom: 4px;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    }
    .preview-info p { color: var(--muted); font-size: .84rem; }

    .progress-wrap { margin-top: 18px; display: none; }
    .progress-wrap.visible { display: block; }
    .progress-bar-bg {
      height: 10px; background: #0f111a;
      border-radius: 6px; overflow: hidden;
      border: 1px solid var(--border);
    }
    .progress-bar {
      height: 100%; width: 0%;
      background: linear-gradient(90deg, var(--accent), #ff758c);
      border-radius: 6px; transition: width .25s;
    }
    .progress-meta {
      margin-top: 8px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: .86rem;
      color: var(--muted);
      gap: 10px;
    }

    .result {
      margin-top: 18px; padding: 14px 16px;
      border-radius: var(--radius);
      display: none;
      word-break: break-word;
      line-height: 1.45;
    }
    .result.visible { display: block; }
    .result.success { background: rgba(0,200,83,.09); border: 1px solid rgba(0,200,83,.5); }
    .result.error { background: rgba(233,69,96,.1); border: 1px solid rgba(233,69,96,.55); white-space: pre-line; }
    .result-actions {
      margin-top: 12px;
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }
    audio.player {
      width: 100%;
      margin-top: 12px;
      height: 36px;
    }

    .log-box { margin-top: 16px; }
    .log-box summary {
      cursor: pointer;
      color: var(--muted);
      font-size: .8rem;
      user-select: none;
    }
    #log {
      margin-top: 8px; padding: 10px;
      background: #0b0d13; border: 1px solid var(--border);
      border-radius: 8px; font-family: Consolas, monospace;
      font-size: .76rem; color: #9ea6bd;
      max-height: 140px; overflow-y: auto;
      white-space: pre-wrap;
    }

    .section { margin-top: 22px; width: 100%; max-width: 660px; }
    .section-head {
      display: flex; justify-content: space-between; align-items: center;
      margin-bottom: 10px;
    }
    .section h2 { font-size: 1rem; color: var(--muted); font-weight: 600; }
    .item {
      display: flex; justify-content: space-between; align-items: center; gap: 10px;
      background: var(--card); border: 1px solid var(--border);
      padding: 10px 14px; border-radius: 10px; margin-bottom: 8px; font-size: .88rem;
    }
    .item .title { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .item .sub { color: var(--muted); font-size: .78rem; white-space: nowrap; }
    .badge {
      padding: 3px 9px; border-radius: 20px;
      font-size: .74rem; font-weight: 600; white-space: nowrap;
    }
    .badge.ok { background: rgba(0,200,83,.15); color: var(--success); }
    .badge.fail { background: rgba(233,69,96,.15); color: var(--accent); }

    footer { margin-top: auto; padding-top: 28px; color: #545b70; font-size: .8rem; text-align: center; }

    @media (max-width: 540px) {
      .input-group { flex-direction: column; }
      .preview { flex-direction: column; align-items: flex-start; }
      .preview img { width: 100%; height: 150px; }
    }
  </style>
</head>
<body>

  <h1>YouTube → MP3</h1>
  <p class="subtitle">Collez un lien YouTube, convertissez et téléchargez l'audio en MP3</p>

  <div class="card">
    <div class="banner" id="systemBanner"></div>

    <div class="input-group">
      <div class="url-wrap">
        <input type="text" id="url" placeholder="https://www.youtube.com/watch?v=..." autocomplete="off">
        <button type="button" class="icon-btn" id="pasteBtn" title="Coller depuis le presse-papiers">Coller</button>
        <button type="button" class="icon-btn" id="clearUrlBtn" title="Effacer" style="display:none">✕</button>
      </div>
      <button class="btn" id="downloadBtn">Télécharger</button>
    </div>

    <div class="options-row">
      <div class="options-group">
        <label for="qualitySelect">Qualité MP3 :</label>
        <select id="qualitySelect">
          <option value="128">128 kbps (léger)</option>
          <option value="192" selected>192 kbps (recommandé)</option>
          <option value="256">256 kbps (haute)</option>
          <option value="320">320 kbps (maximale)</option>
        </select>
      </div>
      <button type="button" class="btn-sm" id="openFolderBtn" style="display:none">📂 Ouvrir le dossier MP3</button>
    </div>

    <details class="auth-box" id="authBox">
      <summary>
        <span>Authentification YouTube (cookies)</span>
        <span class="pill" id="cookieStatusPill">Non configuré</span>
      </summary>
      <div class="auth-content">
        <div class="auth-row">
          <label for="browserSelect">Navigateur :</label>
          <select id="browserSelect">
            <option value="">Utiliser cookies.txt (si importé)</option>
            <option value="firefox">Firefox</option>
            <option value="edge">Microsoft Edge</option>
            <option value="chrome">Google Chrome</option>
            <option value="brave">Brave</option>
          </select>
        </div>
        <div class="auth-row">
          <input type="file" id="cookiesFileInput" accept=".txt" style="display:none">
          <button type="button" class="btn-sm" id="uploadCookiesBtn">Importer cookies.txt</button>
          <button type="button" class="btn-sm btn-danger" id="clearCookiesBtn" style="display:none">Supprimer cookies.txt</button>
        </div>
        <p class="hint">
          Si YouTube demande « Sign in to confirm you're not a bot », connectez-vous à YouTube, exportez vos cookies au format Netscape (<code>cookies.txt</code>) et importez le fichier ici. Sous Windows, Edge/Chrome verrouillent leur base de cookies tant qu'ils sont ouverts ; <code>cookies.txt</code> reste le plus fiable.
        </p>
      </div>
    </details>

    <div class="preview" id="preview">
      <img id="prevThumb" src="" alt="Miniature vidéo">
      <div class="preview-info">
        <h3 id="prevTitle"></h3>
        <p id="prevMeta"></p>
      </div>
    </div>

    <div class="progress-wrap" id="progress">
      <div class="progress-bar-bg"><div class="progress-bar" id="bar"></div></div>
      <div class="progress-meta">
        <span id="progressLabel">Préparation…</span>
        <button type="button" class="btn-sm btn-danger" id="cancelBtn">Annuler</button>
      </div>
    </div>

    <div class="result" id="result"></div>

    <details class="log-box" id="logBox">
      <summary>Journal technique</summary>
      <div id="log"></div>
    </details>
  </div>

  <div class="section" id="libraryWrap" style="display:none">
    <div class="section-head">
      <h2>🎵 Bibliothèque MP3 (<span id="libraryPath"></span>)</h2>
      <button type="button" class="btn-sm" id="refreshLibraryBtn">Actualiser</button>
    </div>
    <div id="libraryList"></div>
  </div>

  <div class="section" id="historyWrap" style="display:none">
    <div class="section-head">
      <h2>📋 Historique de session</h2>
    </div>
    <div id="historyList"></div>
  </div>

  <footer>YouTube MP3 Downloader &mdash; Usage personnel uniquement</footer>

<script>
  var dlHistory = [];
  var pollTimer = null;
  var currentTaskId = null;
  var hasCookiesFile = false;

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function formatSpeed(bps) {
    if (!bps || bps <= 0) return '';
    if (bps >= 1024 * 1024) return (bps / (1024 * 1024)).toFixed(1) + ' Mo/s';
    return Math.round(bps / 1024) + ' Ko/s';
  }

  function formatEta(secs) {
    if (!secs || secs <= 0) return '';
    if (secs < 60) return Math.round(secs) + ' s';
    var m = Math.floor(secs / 60);
    var s = Math.round(secs % 60);
    return m + 'm ' + String(s).padStart(2, '0') + 's';
  }

  function formatSize(bytes) {
    if (!bytes) return '';
    return (bytes / (1024 * 1024)).toFixed(1) + ' Mo';
  }

  function log(msg) {
    var el = document.getElementById('log');
    el.textContent += '[' + new Date().toLocaleTimeString() + '] ' + msg + '\\n';
    el.scrollTop = el.scrollHeight;
  }

  function showError(msg) {
    var result = document.getElementById('result');
    result.className = 'result visible error';
    result.textContent = 'Erreur : ' + msg;
    if (msg.indexOf('cookies.txt') !== -1 || msg.indexOf('anti-bot') !== -1) {
      document.getElementById('authBox').open = true;
    }
  }

  function resetBtn() {
    var btn = document.getElementById('downloadBtn');
    btn.disabled = false;
    btn.textContent = 'Télécharger';
    currentTaskId = null;
  }

  function updateCookieUI() {
    var pill = document.getElementById('cookieStatusPill');
    var clearBtn = document.getElementById('clearCookiesBtn');
    var browser = document.getElementById('browserSelect').value;
    if (browser) {
      pill.textContent = 'Navigateur : ' + browser;
      pill.classList.add('active');
    } else if (hasCookiesFile) {
      pill.textContent = 'cookies.txt actif';
      pill.classList.add('active');
    } else {
      pill.textContent = 'Non configuré';
      pill.classList.remove('active');
    }
    clearBtn.style.display = hasCookiesFile ? 'inline-block' : 'none';
  }

  function loadLibrary() {
    fetch('/api/library')
      .then(function(r) { return r.json(); })
      .then(function(data) {
        var wrap = document.getElementById('libraryWrap');
        var list = document.getElementById('libraryList');
        document.getElementById('libraryPath').textContent = data.output_dir || '';
        var files = data.files || [];
        if (files.length === 0) {
          wrap.style.display = 'none';
          return;
        }
        wrap.style.display = 'block';
        list.innerHTML = files.slice(0, 10).map(function(f) {
          var enc = encodeURIComponent(f.name);
          return '<div class="item">' +
            '<span class="title" title="' + escapeHtml(f.name) + '">' + escapeHtml(f.name) + '</span>' +
            '<span class="sub">' + formatSize(f.size) + '</span>' +
            '<a class="btn-sm btn-success" href="/api/library/file/' + enc + '" download>MP3</a>' +
          '</div>';
        }).join('');
      })
      .catch(function() {});
  }

  window.addEventListener('DOMContentLoaded', function() {
    log('Application chargée, vérification du système…');
    fetch('/api/check')
      .then(function(r) { return r.json(); })
      .then(function(d) {
        log('FFmpeg=' + d.ffmpeg + ' | Deno=' + d.deno + ' | yt-dlp=' + (d.yt_dlp_version || '?'));
        hasCookiesFile = !!d.has_cookies_file;
        updateCookieUI();
        if (d.can_open_folder) {
          document.getElementById('openFolderBtn').style.display = 'inline-flex';
        }
        var warnings = [];
        if (!d.ffmpeg) {
          warnings.push('<strong>FFmpeg / FFprobe introuvables :</strong> lancez <code>python install_ffmpeg.py</code>.');
        }
        if (!d.deno) {
          warnings.push('<strong>Deno non détecté :</strong> certains flux YouTube peuvent échouer. Installez avec <code>pip install deno</code>.');
        }
        if (warnings.length) {
          var banner = document.getElementById('systemBanner');
          banner.classList.add('warning');
          banner.innerHTML = warnings.join('<br>');
        }
        loadLibrary();
      })
      .catch(function(e) { log('Erreur vérification : ' + e); });
  });

  var urlInput = document.getElementById('url');
  var clearUrlBtn = document.getElementById('clearUrlBtn');
  urlInput.addEventListener('input', function() {
    clearUrlBtn.style.display = urlInput.value ? 'inline-block' : 'none';
  });
  clearUrlBtn.addEventListener('click', function() {
    urlInput.value = '';
    clearUrlBtn.style.display = 'none';
    urlInput.focus();
  });
  document.getElementById('pasteBtn').addEventListener('click', function() {
    if (navigator.clipboard && navigator.clipboard.readText) {
      navigator.clipboard.readText().then(function(txt) {
        if (txt) {
          urlInput.value = txt.trim();
          clearUrlBtn.style.display = 'inline-block';
        }
      }).catch(function() { urlInput.focus(); });
    } else {
      urlInput.focus();
    }
  });

  document.getElementById('openFolderBtn').addEventListener('click', function() {
    fetch('/api/open-folder', { method: 'POST' }).catch(function() {});
  });

  document.getElementById('refreshLibraryBtn').addEventListener('click', loadLibrary);
  document.getElementById('browserSelect').addEventListener('change', updateCookieUI);

  document.getElementById('uploadCookiesBtn').addEventListener('click', function() {
    document.getElementById('cookiesFileInput').click();
  });

  document.getElementById('cookiesFileInput').addEventListener('change', function(e) {
    var file = e.target.files[0];
    if (!file) return;
    var form = new FormData();
    form.append('file', file);
    fetch('/api/cookies', { method: 'POST', body: form })
      .then(function(r) { return r.json(); })
      .then(function(d) {
        if (d.error) {
          showError(d.error);
          return;
        }
        hasCookiesFile = true;
        document.getElementById('browserSelect').value = '';
        updateCookieUI();
        log('cookies.txt importé avec succès.');
      })
      .catch(function(err) { showError('Import cookies impossible : ' + err); });
    e.target.value = '';
  });

  document.getElementById('clearCookiesBtn').addEventListener('click', function() {
    fetch('/api/cookies', { method: 'DELETE' })
      .then(function(r) { return r.json(); })
      .then(function() {
        hasCookiesFile = false;
        updateCookieUI();
        log('cookies.txt supprimé.');
      })
      .catch(function(err) { log('Erreur suppression cookies : ' + err); });
  });

  document.getElementById('cancelBtn').addEventListener('click', function() {
    if (!currentTaskId) return;
    document.getElementById('progressLabel').textContent = 'Annulation…';
    fetch('/api/cancel/' + currentTaskId, { method: 'POST' }).catch(function() {});
  });

  document.getElementById('downloadBtn').addEventListener('click', startDownload);
  urlInput.addEventListener('keydown', function(e) {
    if (e.key === 'Enter') startDownload();
  });

  function startDownload() {
    var url = urlInput.value.trim();
    if (!url) {
      showError('Veuillez coller une URL YouTube.');
      return;
    }

    var browser = document.getElementById('browserSelect').value;
    var quality = document.getElementById('qualitySelect').value;
    log('Démarrage (' + quality + ' kbps) : ' + url);

    var btn = document.getElementById('downloadBtn');
    var preview = document.getElementById('preview');
    var progress = document.getElementById('progress');
    var result = document.getElementById('result');
    var bar = document.getElementById('bar');

    btn.disabled = true;
    btn.textContent = 'En cours…';
    preview.classList.remove('visible');
    progress.classList.remove('visible');
    result.className = 'result';
    result.innerHTML = '';
    bar.style.width = '0%';

    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }

    // Aperçu vidéo en parallèle
    fetch('/api/info', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({url: url, browser: browser})
    })
    .then(function(r) { return r.json(); })
    .then(function(info) {
      if (!info.error && info.title) {
        document.getElementById('prevThumb').src = info.thumbnail || '';
        document.getElementById('prevTitle').textContent = info.title;
        var mins = Math.floor((info.duration || 0) / 60);
        var secs = (info.duration || 0) % 60;
        document.getElementById('prevMeta').textContent =
          (info.uploader || '') + ' · ' + mins + ':' + String(secs).padStart(2, '0');
        preview.classList.add('visible');
      }
    })
    .catch(function() {});

    fetch('/api/download', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({url: url, browser: browser, quality: quality})
    })
    .then(function(r) { return r.json(); })
    .then(function(data) {
      if (data.error) {
        showError(data.error);
        resetBtn();
        return;
      }

      var taskId = data.task_id;
      currentTaskId = taskId;
      log('Tâche ' + taskId + ' lancée.');

      progress.classList.add('visible');
      document.getElementById('progressLabel').textContent = 'Démarrage du téléchargement…';

      var pollCount = 0;
      var consecutiveErrors = 0;
      pollTimer = setInterval(function() {
        pollCount++;
        if (pollCount > 600) {
          clearInterval(pollTimer);
          pollTimer = null;
          progress.classList.remove('visible');
          showError('Délai d’attente dépassé (10 min).');
          resetBtn();
          return;
        }

        fetch('/api/status/' + taskId)
          .then(function(r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            consecutiveErrors = 0;
            return r.json();
          })
          .then(function(s) {
            if (s.progress) {
              if (s.progress.status === 'downloading') {
                bar.style.width = s.progress.percent + '%';
                var details = ['Téléchargement : ' + s.progress.percent + '%'];
                var spd = formatSpeed(s.progress.speed);
                var eta = formatEta(s.progress.eta);
                if (spd) details.push(spd);
                if (eta) details.push('reste ' + eta);
                document.getElementById('progressLabel').textContent = details.join(' · ');
              } else if (s.progress.status === 'converting') {
                bar.style.width = '100%';
                document.getElementById('progressLabel').textContent = 'Conversion en MP3…';
              }
            }

            if (s.status === 'success') {
              clearInterval(pollTimer);
              pollTimer = null;
              log('Succès : ' + s.title);
              progress.classList.remove('visible');
              result.className = 'result visible success';
              result.innerHTML =
                '<strong>✅ ' + escapeHtml(s.title || 'Audio') + '</strong> (' + escapeHtml(s.quality || quality) + ' kbps)<br>' +
                '<small style="color:#8b92a8">' + escapeHtml(s.filepath || '') + '</small>' +
                '<audio class="player" controls src="/api/file/' + taskId + '?inline=1"></audio>' +
                '<div class="result-actions">' +
                  '<a class="btn-sm btn-success" href="/api/file/' + taskId + '" download>⬇ Enregistrer le MP3</a>' +
                '</div>';
              addHistory(s.title || 'Audio', true);
              loadLibrary();
              resetBtn();
            } else if (s.status === 'cancelled') {
              clearInterval(pollTimer);
              pollTimer = null;
              log('Téléchargement annulé.');
              progress.classList.remove('visible');
              showError(s.error || 'Téléchargement annulé.');
              resetBtn();
            } else if (s.status === 'error') {
              clearInterval(pollTimer);
              pollTimer = null;
              log('Erreur : ' + s.error);
              progress.classList.remove('visible');
              showError(s.error || 'Erreur inconnue');
              addHistory(url.substring(0, 50), false);
              resetBtn();
            }
          })
          .catch(function(e) {
            consecutiveErrors++;
            log('Erreur suivi (' + consecutiveErrors + ') : ' + e);
            if (consecutiveErrors >= 5) {
              clearInterval(pollTimer);
              pollTimer = null;
              progress.classList.remove('visible');
              showError('Connexion au serveur perdue.');
              resetBtn();
            }
          });
      }, 800);
    })
    .catch(function(e) {
      showError('Impossible de contacter le serveur : ' + e);
      resetBtn();
    });
  }

  function addHistory(title, ok) {
    dlHistory.unshift({title: title, ok: ok});
    var wrap = document.getElementById('historyWrap');
    var list = document.getElementById('historyList');
    wrap.style.display = 'block';
    list.innerHTML = dlHistory.map(function(h) {
      return '<div class="item">' +
        '<span class="title">' + escapeHtml(h.title) + '</span>' +
        '<span class="badge ' + (h.ok ? 'ok' : 'fail') + '">' + (h.ok ? 'MP3' : 'Erreur') + '</span>' +
      '</div>';
    }).join('');
  }
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@app.route("/api/check")
def api_check():
    """Check system dependencies and cookie configuration."""
    return jsonify(
        {
            "ffmpeg": check_ffmpeg(),
            "deno": check_deno(),
            "yt_dlp_version": yt_dlp.version.__version__,
            "output_dir": DEFAULT_OUTPUT_DIR,
            "has_cookies_file": os.path.isfile(DEFAULT_COOKIES_FILE),
            "qualities": list(ALLOWED_QUALITIES),
            "can_open_folder": os.name == "nt",
        }
    )


@app.route("/api/cookies", methods=["POST", "DELETE"])
def api_cookies():
    """Upload or remove the Netscape cookies.txt file."""
    if request.method == "DELETE":
        if os.path.isfile(DEFAULT_COOKIES_FILE):
            os.remove(DEFAULT_COOKIES_FILE)
        return jsonify({"status": "deleted"})

    uploaded = request.files.get("file")
    if not uploaded:
        return jsonify({"error": "Aucun fichier reçu."}), 400

    content = uploaded.read().decode("utf-8", errors="replace")
    ok, err = validate_cookies_content(content)
    if not ok:
        return jsonify({"error": err}), 400

    with open(DEFAULT_COOKIES_FILE, "w", encoding="utf-8") as f:
        f.write(content)

    return jsonify({"status": "saved"})


@app.route("/api/info", methods=["POST"])
def api_info():
    data = request.get_json(silent=True) or {}
    url = data.get("url", "")
    browser = _validated_browser(data.get("browser"))
    if not is_valid_youtube_url(url):
        return jsonify({"error": "URL YouTube invalide"}), 400
    try:
        info = get_video_info(url, cookies_browser=browser)
        return jsonify(info)
    except Exception as e:
        return jsonify({"error": _clean_error_message(str(e))}), 500


@app.route("/api/download", methods=["POST"])
def api_download():
    data = request.get_json(silent=True) or {}
    url = data.get("url", "")
    browser = _validated_browser(data.get("browser"))
    quality = _validated_quality(data.get("quality"))

    print(f"[API] /api/download url={url!r} browser={browser!r} quality={quality}", flush=True)

    if not is_valid_youtube_url(url):
        return (
            jsonify(
                {
                    "error": (
                        "URL YouTube invalide. Formats acceptés : "
                        "youtube.com/watch?v=..., youtu.be/..., youtube.com/shorts/..., music.youtube.com/..."
                    )
                }
            ),
            400,
        )

    if not check_ffmpeg():
        return (
            jsonify({"error": "FFmpeg / FFprobe introuvables ! Lancez : python install_ffmpeg.py"}),
            500,
        )

    task_id = str(uuid.uuid4())[:8]
    cancel_evt = threading.Event()

    with _tasks_lock:
        _prune_old_tasks()
        tasks[task_id] = {"status": "pending", "progress": None}
        _cancel_events[task_id] = cancel_evt

    def run():
        try:
            def hook(p):
                _update_task(task_id, progress=p)

            result = download_as_mp3(
                url,
                output_dir=DEFAULT_OUTPUT_DIR,
                progress_hook=hook,
                cookies_browser=browser,
                quality=quality,
                cancel_event=cancel_evt,
            )
            _update_task(task_id, **result)
            print(f"[API] Task {task_id} finished: {result['status']}", flush=True)
        except Exception as e:
            err_msg = f"Erreur serveur : {_clean_error_message(str(e))}"
            _update_task(task_id, status="error", error=err_msg)
            print(f"[API] Task {task_id} error: {err_msg}", flush=True)
            traceback.print_exc()

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"task_id": task_id})


@app.route("/api/cancel/<task_id>", methods=["POST"])
def api_cancel(task_id):
    with _tasks_lock:
        evt = _cancel_events.get(task_id)
        task = tasks.get(task_id)
    if not task or not evt:
        return jsonify({"error": "Tâche introuvable"}), 404
    evt.set()
    return jsonify({"status": "cancelling"})


@app.route("/api/status/<task_id>")
def api_status(task_id):
    task = _get_task(task_id)
    if not task:
        return jsonify({"error": "Tâche introuvable"}), 404
    return jsonify(task)


@app.route("/api/file/<task_id>")
def api_file(task_id):
    task = _get_task(task_id)
    if not task or task.get("status") != "success":
        return jsonify({"error": "Fichier introuvable"}), 404

    filepath = task.get("filepath", "")
    if not filepath or not os.path.isfile(filepath):
        return jsonify({"error": "Fichier absent sur le disque"}), 404

    inline = request.args.get("inline") == "1"
    return send_file(
        filepath,
        mimetype="audio/mpeg",
        as_attachment=not inline,
        download_name=os.path.basename(filepath),
    )


@app.route("/api/library")
def api_library():
    """List downloaded MP3 files in DEFAULT_OUTPUT_DIR."""
    files = []
    if os.path.isdir(DEFAULT_OUTPUT_DIR):
        for entry in os.scandir(DEFAULT_OUTPUT_DIR):
            if entry.is_file() and entry.name.lower().endswith(".mp3"):
                st = entry.stat()
                files.append(
                    {
                        "name": entry.name,
                        "size": st.st_size,
                        "mtime": st.st_mtime,
                    }
                )
        files.sort(key=lambda x: x["mtime"], reverse=True)
    return jsonify({"output_dir": DEFAULT_OUTPUT_DIR, "files": files})


@app.route("/api/library/file/<path:filename>")
def api_library_file(filename):
    path = _safe_library_path(filename)
    if not path:
        return jsonify({"error": "Fichier introuvable"}), 404
    return send_file(
        path,
        mimetype="audio/mpeg",
        as_attachment=True,
        download_name=os.path.basename(path),
    )


@app.route("/api/open-folder", methods=["POST"])
def api_open_folder():
    if os.name != "nt":
        return jsonify({"error": "Disponible uniquement sous Windows"}), 400
    os.makedirs(DEFAULT_OUTPUT_DIR, exist_ok=True)
    try:
        os.startfile(DEFAULT_OUTPUT_DIR)
        return jsonify({"status": "opened"})
    except OSError as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    open_browser = "--open-browser" in sys.argv
    port = int(os.environ.get("PORT", "5000"))

    print("=" * 50)
    print("  YouTube MP3 Downloader")
    print("=" * 50)
    print(f"  FFmpeg / FFprobe : {'OK' if check_ffmpeg() else 'MANQUANT'}")
    print(f"  Deno JS runtime  : {'OK' if check_deno() else 'MANQUANT'}")
    print(f"  yt-dlp version   : {yt_dlp.version.__version__}")
    print(f"  Dossier sortie   : {DEFAULT_OUTPUT_DIR}")
    print(f"  URL locale       : http://127.0.0.1:{port}")
    print("=" * 50)

    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()

    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
