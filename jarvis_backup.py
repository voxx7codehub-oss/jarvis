#!/usr/bin/env python3
"""
Desktop clap listener: reads the default microphone and logs when two loud transients
(a double clap) are detected within a short time window.

Run:
  python -m pip install -r requirements.txt
  python clap_listen.py

Tuning (constants below):
  SAMPLE_RATE   — usually 44100 or 48000; match your device if needed.
  BLOCK_MS      — analysis window size; smaller = snappier, noisier.
  SPIKE_RATIO   — how many times louder than the noise floor counts as a clap;
                    raise if false triggers; lower if claps are missed.
  COOLDOWN_S    — minimum seconds between double-clap logs (debounce).
  MIN_DOUBLE_GAP_S / MAX_DOUBLE_GAP_S — allowed time between the two claps.
  RETRIGGER_RATIO — audio must fall below threshold * this before another hit counts.
  NOISE_FLOOR_ALPHA — closer to 1 = slower baseline adaptation to room noise.
  MIN_RMS       — ignore spikes below this absolute level (float audio ~ [-1, 1]).
  SONG_URI      — Spotify or YouTube URL/URI to open on each double clap (empty = log only).
  FOCUS_EXISTING_CURSOR_ON_DOUBLE_CLAP — if True, launch Cursor without -n (reuse / focus existing instance).
  OPEN_NEW_CURSOR_ON_DOUBLE_CLAP — if True, also launch Cursor with -n (extra new window; runs after focus launch if both).
  CURSOR_OPEN_FULLSCREEN — Windows: after focus/launch, send F11 to enter Cursor/VS Code-style fullscreen (toggle off with F11).
  OPEN_CLAUDE_CODE_IN_CHROME — Claude in Chrome after Spotify (CLAUDE_CODE_URL).
  OPEN_BINANCE_BTC_IN_CHROME — Binance BTC trade page in Chrome (BINANCE_BTC_URL).
  CLAUDE_CHROME_MONITOR / BINANCE_CHROME_MONITOR — 1-based display index (Windows: sorted left-to-top).
  CHROME_SEPARATE_SITE_PROFILES — Windows: if True, uses temp --user-data-dir per site (not your normal profile).
    Default False so Claude/Binance use your usual Chrome profile and logins; enable only if both windows keep
    opening on the same monitor and you accept a separate profile for automation.
  OPEN_CHROME_FULLSCREEN — Fullscreen on the chosen monitor (Windows: new window is detected and snapped with SetWindowPos).
  JARVIS_WELCOME_* — TTS after the song (ElevenLabs). Configure via environment or a `.env`
    file next to this script (ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID, etc.).
    With JARVIS_WELCOME_CACHE_ENABLED, audio is saved under `.cache/jarvis_welcome/` (WAV) and
    replayed when phrase + voice + model + format match—no repeat API call. Delete that folder
    or set JARVIS_WELCOME_CACHE_ENABLED=False to force a fresh fetch.
  The welcome sequence runs only once per process. The assistant speaks in the background so Cursor
    opens without waiting for playback to finish (restart the script to run again).
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
import webbrowser
from pathlib import Path

from dotenv import load_dotenv
import numpy as np
import sounddevice as sd

# --- tuning knobs -----------------------------------------------------------
SAMPLE_RATE = 44100
BLOCK_MS = 40
CHANNELS = 1

SPIKE_RATIO = 7.0
COOLDOWN_S = 0.45
MIN_DOUBLE_GAP_S = 0.05
MAX_DOUBLE_GAP_S = 0.35
RETRIGGER_RATIO = 0.55
NOISE_FLOOR_ALPHA = 0.992
MIN_RMS = 0.012
QUIET_GATE_MULT = 2.2  # update noise floor only when below floor * this

# Spotify: "spotify:track:TRACK_ID" or https://open.spotify.com/track/...
# YouTube: https://www.youtube.com/watch?v=...
SONG_URI = "https://open.spotify.com/track/39shmbIHICJ2Wxnk1fPSdz?si=2900c75c2e2d4b82"

# Cursor: focus existing instance (no -n). Set OPEN_NEW_CURSOR_ON_DOUBLE_CLAP for a new window as well.
FOCUS_EXISTING_CURSOR_ON_DOUBLE_CLAP = True
OPEN_NEW_CURSOR_ON_DOUBLE_CLAP = False
CURSOR_OPEN_FULLSCREEN = True

# Google Chrome (fallback: default browser). URLs overridable in .env.
OPEN_CLAUDE_CODE_IN_CHROME = True
OPEN_BINANCE_BTC_IN_CHROME = True
OPEN_CHROME_FULLSCREEN = True
# False = default Chrome profile (your normal user, extensions, cookies). True = temp dirs under %TEMP% per site.
CHROME_SEPARATE_SITE_PROFILES = False
# Which physical screen (1 = leftmost/top-first after sorting). Windows only; ignored elsewhere.
CLAUDE_CHROME_MONITOR = 1
BINANCE_CHROME_MONITOR = 3

# ===== MEDIA & ENTERTAINMENT URLs =====
# Streaming Services
OPEN_NETFLIX = True
NETFLIX_URL = "https://www.netflix.com"
OPEN_YOUTUBE = True
YOUTUBE_URL = "https://www.youtube.com"
OPEN_TWITCH = True
TWITCH_URL = "https://www.twitch.tv"
OPEN_HULU = True
HULU_URL = "https://www.hulu.com"
OPEN_DISNEY_PLUS = True
DISNEY_PLUS_URL = "https://www.disneyplus.com"
OPEN_AMAZON_PRIME = True
AMAZON_PRIME_URL = "https://www.primevideo.com"

# Music & Audio
OPEN_APPLE_MUSIC = True
APPLE_MUSIC_URL = "https://music.apple.com"
OPEN_YOUTUBE_MUSIC = True
YOUTUBE_MUSIC_URL = "https://music.youtube.com"
OPEN_SOUNDCLOUD = True
SOUNDCLOUD_URL = "https://soundcloud.com"

# ===== BUSINESS & FINANCIAL NEWS =====
OPEN_BLOOMBERG = True
BLOOMBERG_URL = "https://www.bloomberg.com"
OPEN_CNBC = True
CNBC_URL = "https://www.cnbc.com"
OPEN_REUTERS = True
REUTERS_URL = "https://www.reuters.com"
OPEN_FINANCIAL_TIMES = True
FINANCIAL_TIMES_URL = "https://www.ft.com"
OPEN_WALL_STREET_JOURNAL = True
WALL_STREET_JOURNAL_URL = "https://www.wsj.com"
OPEN_MARKETWATCH = True
MARKETWATCH_URL = "https://www.marketwatch.com"
OPEN_YAHOO_FINANCE = True
YAHOO_FINANCE_URL = "https://finance.yahoo.com"

# ===== NEWS & MEDIA =====
OPEN_BBC = True
BBC_URL = "https://www.bbc.com"
OPEN_CNN = True
CNN_URL = "https://www.cnn.com"
OPEN_THE_GUARDIAN = True
THE_GUARDIAN_URL = "https://www.theguardian.com"
OPEN_NEW_YORK_TIMES = True
NEW_YORK_TIMES_URL = "https://www.nytimes.com"
OPEN_FOX_NEWS = True
FOX_NEWS_URL = "https://www.foxnews.com"

# ===== SOCIAL MEDIA & COMMUNICATION =====
OPEN_TWITTER = True
TWITTER_URL = "https://www.twitter.com"
OPEN_REDDIT = True
REDDIT_URL = "https://www.reddit.com"
OPEN_INSTAGRAM = True
INSTAGRAM_URL = "https://www.instagram.com"
OPEN_TIKTOK = True
TIKTOK_URL = "https://www.tiktok.com"
OPEN_DISCORD = True
DISCORD_URL = "https://discord.com/app"
OPEN_LINKEDIN = True
LINKEDIN_URL = "https://www.linkedin.com"

# ===== GAMING & ENTERTAINMENT =====
OPEN_STEAM = True
STEAM_URL = "https://www.steampowered.com"
OPEN_TWITCH_GAMING = True
TWITCH_GAMING_URL = "https://www.twitch.tv"
OPEN_ESPN = True
ESPN_URL = "https://www.espn.com"

# ===== CRYPTOCURRENCY & TRADING =====
OPEN_COINBASE = True
COINBASE_URL = "https://www.coinbase.com"
OPEN_COINMARKETCAP = True
COINMARKETCAP_URL = "https://coinmarketcap.com"
OPEN_KRAKEN = True
KRAKEN_URL = "https://www.kraken.com"

# ===== PRODUCTIVITY & TOOLS =====
OPEN_SLACK = True
SLACK_URL = "https://slack.com/signin"
OPEN_NOTION = True
NOTION_URL = "https://www.notion.so"
OPEN_JIRA = True
JIRA_URL = "https://www.atlassian.com/software/jira"
OPEN_ASANA = True
ASANA_URL = "https://asana.com"

# Monitor assignments for various services (Windows: 1-based index)
MEDIA_CHROME_MONITOR = 2
BUSINESS_NEWS_CHROME_MONITOR = 1
SOCIAL_MEDIA_CHROME_MONITOR = 3
CRYPTO_CHROME_MONITOR = 2

JARVIS_WELCOME_ENABLED = True
JARVIS_WELCOME_PHRASE = (
    "Welcome home sir. "
    "Congratulations on the new client for your SaaS app—make sure to follow up. "
    "If it helps: a short, specific note while the deal is still fresh usually "
    "anchors trust better than a polished deck sent cold a few days later."
)
# Seconds after launching SONG_URI before speaking (gives Spotify/browser time to start).
JARVIS_AFTER_SONG_DELAY_S = 1.0
# Save ElevenLabs PCM as WAV under .cache/jarvis_welcome/; replay skips the API when the key matches.
JARVIS_WELCOME_CACHE_ENABLED = True

load_dotenv(Path(__file__).resolve().parent / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("clap_listen")


def block_samples() -> int:
    n = int(SAMPLE_RATE * BLOCK_MS / 1000)
    return max(n, 1)


def rms_mono(block: np.ndarray) -> float:
    if block.ndim > 1:
        block = np.mean(block.astype(np.float64), axis=1)
    else:
        block = block.astype(np.float64)
    if block.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(block**2)))


def _elevenlabs_pcm_sample_rate(output_format: str) -> int:
    override = (os.environ.get("ELEVENLABS_PCM_SAMPLE_RATE") or "").strip()
    if override.isdigit():
        return int(override)
    if output_format.startswith("pcm_"):
        try:
            return int(output_format.split("_", maxsplit=1)[1])
        except (ValueError, IndexError):
            pass
    return 24000


def elevenlabs_env_config() -> tuple[str, str, str, int]:
    """voice_id, model_id, output_format, pcm_sample_rate."""
    voice = (os.environ.get("ELEVENLABS_VOICE_ID") or "").strip()
    model = (os.environ.get("ELEVENLABS_MODEL_ID") or "eleven_multilingual_v2").strip()
    fmt = (os.environ.get("ELEVENLABS_OUTPUT_FORMAT") or "pcm_24000").strip()
    rate = _elevenlabs_pcm_sample_rate(fmt)
    return voice, model, fmt, rate


def _jarvis_welcome_cache_dir() -> Path:
    base = Path(__file__).resolve().parent
    override = (os.environ.get("JARVIS_WELCOME_CACHE_DIR") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return base / ".cache" / "jarvis_welcome"


def _jarvis_welcome_cache_path(
    text: str, voice_id: str, model_id: str, output_format: str
) -> Path:
    key = f"{text}|{voice_id}|{model_id}|{output_format}".encode()
    digest = hashlib.sha256(key).hexdigest()[:24]
    return _jarvis_welcome_cache_dir() / f"{digest}.wav"


def _play_pcm_wav_file(path: Path) -> bool:
    try:
        with wave.open(str(path), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            rate = wf.getframerate()
            if ch != 1 or sw != 2:
                log.warning("Unsupported cached WAV (channels=%s, width=%s).", ch, sw)
                return False
            raw = wf.readframes(wf.getnframes())
    except (OSError, wave.Error) as e:
        log.warning("Could not read cached welcome audio: %s", e)
        return False
    if not raw:
        return False
    pcm_i16 = np.frombuffer(raw, dtype=np.int16)
    pcm_f = pcm_i16.astype(np.float32) / 32768.0
    try:
        sd.play(pcm_f, rate)
        sd.wait()
    except Exception as e:
        log.warning("Could not play cached welcome audio: %s", e)
        return False
    return True


def _save_pcm_wav_file(path: Path, pcm_bytes: bytes, sample_rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with wave.open(str(tmp), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        tmp.replace(path)
    except OSError:
        if tmp.is_file():
            tmp.unlink(missing_ok=True)
        raise


def say_jarvis_welcome() -> None:
    if not JARVIS_WELCOME_ENABLED or not JARVIS_WELCOME_PHRASE.strip():
        return
    text = JARVIS_WELCOME_PHRASE.strip()
    vid, model_id, output_format, pcm_rate = elevenlabs_env_config()
    if not vid:
        log.warning("Set ELEVENLABS_VOICE_ID in the environment for ElevenLabs TTS.")
        return

    cache_path = _jarvis_welcome_cache_path(text, vid, model_id, output_format)
    if JARVIS_WELCOME_CACHE_ENABLED and cache_path.is_file():
        log.info("Playing welcome from cache: %s", cache_path)
        if _play_pcm_wav_file(cache_path):
            return
        log.warning("Cache miss after read failure; fetching from ElevenLabs.")

    api_key = (os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    if not api_key:
        log.warning("Set ELEVENLABS_API_KEY in the environment for ElevenLabs TTS.")
        return
    try:
        from elevenlabs.client import ElevenLabs
    except ImportError:
        log.warning("Install dependencies: pip install -r requirements.txt")
        return
    try:
        client = ElevenLabs(api_key=api_key)
        chunks = client.text_to_speech.convert(
            voice_id=vid,
            text=text,
            model_id=model_id,
            output_format=output_format,
        )
        raw = b"".join(chunks)
    except Exception as e:
        log.warning("ElevenLabs TTS failed: %s", e)
        return
    if not raw:
        log.warning("ElevenLabs returned empty audio.")
        return
    if JARVIS_WELCOME_CACHE_ENABLED:
        try:
            _save_pcm_wav_file(cache_path, raw, pcm_rate)
            log.info("Saved welcome audio to cache: %s", cache_path)
        except OSError as e:
            log.warning("Could not save welcome cache: %s", e)
    pcm_i16 = np.frombuffer(raw, dtype=np.int16)
    pcm_f = pcm_i16.astype(np.float32) / 32768.0
    try:
        sd.play(pcm_f, pcm_rate)
        sd.wait()
    except Exception as e:
        log.warning("Could not play ElevenLabs audio: %s", e)


def play_song(uri: str) -> None:
    u = uri.strip()
    if not u:
        return
    try:
        if sys.platform == "win32":
            os.startfile(u)
        else:
            webbrowser.open(u)
    except OSError as e:
        log.warning("Could not open SONG_URI: %s", e)


def _chrome_executable() -> str | None:
    if sys.platform == "win32":
        for base in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ):
            if not base:
                continue
            p = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            if os.path.isfile(p):
                return p
    return shutil.which("google-chrome") or shutil.which("chrome")


def _win32_sorted_monitor_rects() -> list[tuple[int, int, int, int]]:
    """Each monitor as (left, top, right, bottom), sorted left-to-right then top-to-bottom."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    collected: list[tuple[int, int, int, int]] = []

    @ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(RECT),
        wintypes.LPARAM,
    )
    def _cb(_hm, _hdc, lprc, _lp):
        r = lprc.contents
        collected.append((int(r.left), int(r.top), int(r.right), int(r.bottom)))
        return True

    ctypes.windll.user32.EnumDisplayMonitors(None, None, _cb, 0)
    collected.sort(key=lambda t: (t[0], t[1]))
    return collected


def _chrome_monitor_top_left(one_based_index: int) -> tuple[int, int]:
    """Top-left corner on virtual desktop for monitor N (1-based)."""
    l, t, _, _ = _chrome_monitor_bounds(one_based_index)
    return (l, t)


def _chrome_monitor_bounds(one_based_index: int) -> tuple[int, int, int, int]:
    """Monitor N as (left, top, right, bottom), 1-based index (sorted like other Chrome helpers)."""
    rects = _win32_sorted_monitor_rects()
    if not rects:
        return (0, 0, 1920, 1080)
    idx = one_based_index - 1
    if idx < 0:
        idx = 0
    if idx >= len(rects):
        log.warning(
            "Monitor %d requested but only %d found; using last monitor.",
            one_based_index,
            len(rects),
        )
        idx = len(rects) - 1
    return rects[idx]


def _chrome_monitor_pixel_size(one_based_index: int) -> tuple[int, int]:
    l, t, r, b = _chrome_monitor_bounds(one_based_index)
    return (max(320, r - l), max(240, b - t))


def _chrome_window_size() -> tuple[int, int]:
    w = (os.environ.get("CHROME_WINDOW_WIDTH") or "1400").strip()
    h = (os.environ.get("CHROME_WINDOW_HEIGHT") or "900").strip()
    try:
        return (max(400, int(w)), max(300, int(h)))
    except ValueError:
        return (1400, 900)


def _chrome_site_user_data_dir(site_key: str) -> str:
    p = Path(tempfile.gettempdir()) / "clap-trigger-chrome" / site_key
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


def _chrome_new_window_wait_timeout_s() -> float:
    try:
        return max(3.0, float((os.environ.get("CHROME_NEW_WINDOW_WAIT_S") or "25").strip()))
    except ValueError:
        return 25.0


def _chrome_top_level_browser_hwnds_win32() -> set[int]:
    """HWND ints for visible-or-minimized top-level Chrome browser windows."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    GW_OWNER = 4
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    found: set[int] = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd: wintypes.HWND, _lp: wintypes.LPARAM) -> bool:
        if user32.GetWindow(hwnd, GW_OWNER):
            return True
        if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        if not user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == 0:
            return True
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return True
        try:
            buf = ctypes.create_unicode_buffer(4096)
            sz = wintypes.DWORD(len(buf))
            if not kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(sz)):
                return True
            exe_path = buf.value
        finally:
            kernel32.CloseHandle(hproc)
        if os.path.basename(exe_path).lower() != "chrome.exe":
            return True
        r = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return True
        w, h = r.right - r.left, r.bottom - r.top
        if w < 80 or h < 80:
            return True
        found.add(int(hwnd))
        return True

    user32.EnumWindows(_enum, 0)
    return found


def _wait_new_chrome_hwnd_win32(before: set[int], timeout: float) -> int | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.12)
        now = _chrome_top_level_browser_hwnds_win32()
        new = now - before
        if not new:
            continue
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        best: int | None = None
        best_area = 0
        for h in new:
            r = wintypes.RECT()
            if user32.GetWindowRect(h, ctypes.byref(r)):
                a = max(0, r.right - r.left) * max(0, r.bottom - r.top)
                if a > best_area:
                    best_area = a
                    best = h
        if best is not None:
            return best
    return None


def _chrome_snap_window_to_monitor_win32(
    hwnd: int,
    one_based_monitor: int,
    *,
    fullscreen: bool,
    windowed_size: tuple[int, int] | None,
) -> None:
    import ctypes
    from ctypes import wintypes

    ml, mt, mr, mb = _chrome_monitor_bounds(one_based_monitor)
    user32 = ctypes.windll.user32
    SW_RESTORE = 9
    SW_SHOWMAXIMIZED = 3
    HWND_TOP = 0
    SWP_SHOWWINDOW = 0x0040
    SWP_FRAMECHANGED = 0x0020
    flags = SWP_SHOWWINDOW | SWP_FRAMECHANGED

    user32.ShowWindow(hwnd, SW_RESTORE)
    if fullscreen:
        w, h = mr - ml, mb - mt
        x, y = ml, mt
    else:
        ww, wh = windowed_size or _chrome_window_size()
        w, h = ww, wh
        x = ml + max(0, (mr - ml - w) // 2)
        y = mt + max(0, (mb - mt - h) // 2)
    user32.SetWindowPos(hwnd, HWND_TOP, x, y, w, h, flags)

    if fullscreen:
        user32.ShowWindow(hwnd, SW_SHOWMAXIMIZED)
        KEYEVENTF_KEYUP = 0x0002
        VK_F11 = 0x7A
        fg = user32.GetForegroundWindow()
        tid_tgt = user32.GetWindowThreadProcessId(hwnd, None)
        tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        if tid_fg and tid_tgt:
            user32.AttachThreadInput(tid_fg, tid_tgt, True)
        user32.SetForegroundWindow(hwnd)
        if tid_fg and tid_tgt:
            user32.AttachThreadInput(tid_fg, tid_tgt, False)
        user32.keybd_event(VK_F11, 0, 0, 0)
        user32.keybd_event(VK_F11, 0, KEYEVENTF_KEYUP, 0)


def _open_url_in_chrome(
    url: str,
    *,
    new_window: bool = True,
    label: str = "URL",
    window_position: tuple[int, int] | None = None,
    window_size: tuple[int, int] | None = None,
    fullscreen: bool = False,
    win32_post_fullscreen_monitor: int | None = None,
    user_data_dir: str | None = None,
) -> None:
    u = url.strip()
    if not u:
        return
    chrome = _chrome_executable()
    try:
        if chrome:
            args = [chrome]
            if user_data_dir:
                args.append(f"--user-data-dir={user_data_dir}")
                args.append("--no-first-run")
            if new_window:
                args.append("--new-window")
            if window_position is not None:
                x, y = window_position
                args.append(f"--window-position={x},{y}")
            if window_size:
                args.append(f"--window-size={window_size[0]},{window_size[1]}")
            if fullscreen and not (
                sys.platform == "win32" and win32_post_fullscreen_monitor is not None
            ):
                args.append("--start-fullscreen")
            args.append(u)
            popen_kw: dict = {
                "args": args,
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }
            if sys.platform == "win32":
                popen_kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            before: set[int] | None = None
            if sys.platform == "win32" and win32_post_fullscreen_monitor is not None:
                before = _chrome_top_level_browser_hwnds_win32()
            subprocess.Popen(**popen_kw)
            if sys.platform == "win32" and win32_post_fullscreen_monitor is not None:
                mon = win32_post_fullscreen_monitor
                hwnd = _wait_new_chrome_hwnd_win32(before, _chrome_new_window_wait_timeout_s())
                if hwnd is not None:
                    _chrome_snap_window_to_monitor_win32(
                        hwnd,
                        mon,
                        fullscreen=fullscreen,
                        windowed_size=window_size if not fullscreen else None,
                    )
                else:
                    log.warning(
                        "Chrome: timed out waiting for new window (%s); check "
                        "CHROME_NEW_WINDOW_WAIT_S or close extra Chrome instances.",
                        label,
                    )
        else:
            log.warning("Chrome not found; opening %s in default browser.", label)
            webbrowser.open(u)
    except OSError as e:
        log.warning("Could not open %s in Chrome: %s", label, e)


def open_claude_in_chrome() -> None:
    if not OPEN_CLAUDE_CODE_IN_CHROME:
        return
    url = (os.environ.get("CLAUDE_CODE_URL") or "https://claude.ai/new").strip()
    pos: tuple[int, int] | None = None
    size: tuple[int, int] | None = None
    fs = OPEN_CHROME_FULLSCREEN
    post_mon: int | None = None
    user_data: str | None = None
    if sys.platform == "win32":
        post_mon = CLAUDE_CHROME_MONITOR
        pos = _chrome_monitor_top_left(CLAUDE_CHROME_MONITOR)
        if fs:
            size = _chrome_monitor_pixel_size(CLAUDE_CHROME_MONITOR)
        else:
            size = _chrome_window_size()
        if CHROME_SEPARATE_SITE_PROFILES:
            user_data = _chrome_site_user_data_dir("claude")
    elif not fs:
        size = _chrome_window_size()
    else:
        size = None
    _open_url_in_chrome(
        url,
        new_window=True,
        label="Claude",
        window_position=pos,
        window_size=size,
        fullscreen=fs,
        win32_post_fullscreen_monitor=post_mon,
        user_data_dir=user_data,
    )


def open_binance_btc_in_chrome() -> None:
    if not OPEN_BINANCE_BTC_IN_CHROME:
        return
    url = (
        os.environ.get("BINANCE_BTC_URL")
        or "https://www.binance.com/en/trade/BTC_USDT"
    ).strip()
    pos: tuple[int, int] | None = None
    size: tuple[int, int] | None = None
    fs = OPEN_CHROME_FULLSCREEN
    post_mon: int | None = None
    user_data: str | None = None
    if sys.platform == "win32":
        post_mon = BINANCE_CHROME_MONITOR
        pos = _chrome_monitor_top_left(BINANCE_CHROME_MONITOR)
        if fs:
            size = _chrome_monitor_pixel_size(BINANCE_CHROME_MONITOR)
        else:
            size = _chrome_window_size()
        if CHROME_SEPARATE_SITE_PROFILES:
            user_data = _chrome_site_user_data_dir("binance")
    elif not fs:
        size = _chrome_window_size()
    else:
        size = None
    _open_url_in_chrome(
        url,
        new_window=True,
        label="Binance BTC",
        window_position=pos,
        window_size=size,
        fullscreen=fs,
        win32_post_fullscreen_monitor=post_mon,
        user_data_dir=user_data,
    )


# ===== STREAMING SERVICES =====
def open_netflix_in_chrome() -> None:
    if not OPEN_NETFLIX:
        return
    _open_url_in_chrome(
        NETFLIX_URL,
        new_window=True,
        label="Netflix",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_youtube_in_chrome() -> None:
    if not OPEN_YOUTUBE:
        return
    _open_url_in_chrome(
        YOUTUBE_URL,
        new_window=True,
        label="YouTube",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_twitch_in_chrome() -> None:
    if not OPEN_TWITCH:
        return
    _open_url_in_chrome(
        TWITCH_URL,
        new_window=True,
        label="Twitch",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_hulu_in_chrome() -> None:
    if not OPEN_HULU:
        return
    _open_url_in_chrome(
        HULU_URL,
        new_window=True,
        label="Hulu",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_disney_plus_in_chrome() -> None:
    if not OPEN_DISNEY_PLUS:
        return
    _open_url_in_chrome(
        DISNEY_PLUS_URL,
        new_window=True,
        label="Disney+",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_amazon_prime_in_chrome() -> None:
    if not OPEN_AMAZON_PRIME:
        return
    _open_url_in_chrome(
        AMAZON_PRIME_URL,
        new_window=True,
        label="Amazon Prime Video",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


# ===== MUSIC & AUDIO =====
def open_apple_music_in_chrome() -> None:
    if not OPEN_APPLE_MUSIC:
        return
    _open_url_in_chrome(
        APPLE_MUSIC_URL,
        new_window=True,
        label="Apple Music",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_youtube_music_in_chrome() -> None:
    if not OPEN_YOUTUBE_MUSIC:
        return
    _open_url_in_chrome(
        YOUTUBE_MUSIC_URL,
        new_window=True,
        label="YouTube Music",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_soundcloud_in_chrome() -> None:
    if not OPEN_SOUNDCLOUD:
        return
    _open_url_in_chrome(
        SOUNDCLOUD_URL,
        new_window=True,
        label="SoundCloud",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


# ===== BUSINESS & FINANCIAL NEWS =====
def open_bloomberg_in_chrome() -> None:
    if not OPEN_BLOOMBERG:
        return
    _open_url_in_chrome(
        BLOOMBERG_URL,
        new_window=True,
        label="Bloomberg",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_cnbc_in_chrome() -> None:
    if not OPEN_CNBC:
        return
    _open_url_in_chrome(
        CNBC_URL,
        new_window=True,
        label="CNBC",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_reuters_in_chrome() -> None:
    if not OPEN_REUTERS:
        return
    _open_url_in_chrome(
        REUTERS_URL,
        new_window=True,
        label="Reuters",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_financial_times_in_chrome() -> None:
    if not OPEN_FINANCIAL_TIMES:
        return
    _open_url_in_chrome(
        FINANCIAL_TIMES_URL,
        new_window=True,
        label="Financial Times",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_wall_street_journal_in_chrome() -> None:
    if not OPEN_WALL_STREET_JOURNAL:
        return
    _open_url_in_chrome(
        WALL_STREET_JOURNAL_URL,
        new_window=True,
        label="Wall Street Journal",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_marketwatch_in_chrome() -> None:
    if not OPEN_MARKETWATCH:
        return
    _open_url_in_chrome(
        MARKETWATCH_URL,
        new_window=True,
        label="MarketWatch",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_yahoo_finance_in_chrome() -> None:
    if not OPEN_YAHOO_FINANCE:
        return
    _open_url_in_chrome(
        YAHOO_FINANCE_URL,
        new_window=True,
        label="Yahoo Finance",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


# ===== NEWS & MEDIA =====
def open_bbc_in_chrome() -> None:
    if not OPEN_BBC:
        return
    _open_url_in_chrome(
        BBC_URL,
        new_window=True,
        label="BBC",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_cnn_in_chrome() -> None:
    if not OPEN_CNN:
        return
    _open_url_in_chrome(
        CNN_URL,
        new_window=True,
        label="CNN",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_the_guardian_in_chrome() -> None:
    if not OPEN_THE_GUARDIAN:
        return
    _open_url_in_chrome(
        THE_GUARDIAN_URL,
        new_window=True,
        label="The Guardian",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_new_york_times_in_chrome() -> None:
    if not OPEN_NEW_YORK_TIMES:
        return
    _open_url_in_chrome(
        NEW_YORK_TIMES_URL,
        new_window=True,
        label="New York Times",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_fox_news_in_chrome() -> None:
    if not OPEN_FOX_NEWS:
        return
    _open_url_in_chrome(
        FOX_NEWS_URL,
        new_window=True,
        label="Fox News",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


# ===== SOCIAL MEDIA & COMMUNICATION =====
def open_twitter_in_chrome() -> None:
    if not OPEN_TWITTER:
        return
    _open_url_in_chrome(
        TWITTER_URL,
        new_window=True,
        label="Twitter",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_reddit_in_chrome() -> None:
    if not OPEN_REDDIT:
        return
    _open_url_in_chrome(
        REDDIT_URL,
        new_window=True,
        label="Reddit",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_instagram_in_chrome() -> None:
    if not OPEN_INSTAGRAM:
        return
    _open_url_in_chrome(
        INSTAGRAM_URL,
        new_window=True,
        label="Instagram",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_tiktok_in_chrome() -> None:
    if not OPEN_TIKTOK:
        return
    _open_url_in_chrome(
        TIKTOK_URL,
        new_window=True,
        label="TikTok",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_discord_in_chrome() -> None:
    if not OPEN_DISCORD:
        return
    _open_url_in_chrome(
        DISCORD_URL,
        new_window=True,
        label="Discord",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_linkedin_in_chrome() -> None:
    if not OPEN_LINKEDIN:
        return
    _open_url_in_chrome(
        LINKEDIN_URL,
        new_window=True,
        label="LinkedIn",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


# ===== GAMING & ENTERTAINMENT =====
def open_steam_in_chrome() -> None:
    if not OPEN_STEAM:
        return
    _open_url_in_chrome(
        STEAM_URL,
        new_window=True,
        label="Steam",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_espn_in_chrome() -> None:
    if not OPEN_ESPN:
        return
    _open_url_in_chrome(
        ESPN_URL,
        new_window=True,
        label="ESPN",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


# ===== CRYPTOCURRENCY & TRADING =====
def open_coinbase_in_chrome() -> None:
    if not OPEN_COINBASE:
        return
    _open_url_in_chrome(
        COINBASE_URL,
        new_window=True,
        label="Coinbase",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_coinmarketcap_in_chrome() -> None:
    if not OPEN_COINMARKETCAP:
        return
    _open_url_in_chrome(
        COINMARKETCAP_URL,
        new_window=True,
        label="CoinMarketCap",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_kraken_in_chrome() -> None:
    if not OPEN_KRAKEN:
        return
    _open_url_in_chrome(
        KRAKEN_URL,
        new_window=True,
        label="Kraken",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


# ===== PRODUCTIVITY & TOOLS =====
def open_slack_in_chrome() -> None:
    if not OPEN_SLACK:
        return
    _open_url_in_chrome(
        SLACK_URL,
        new_window=True,
        label="Slack",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_notion_in_chrome() -> None:
    if not OPEN_NOTION:
        return
    _open_url_in_chrome(
        NOTION_URL,
        new_window=True,
        label="Notion",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_jira_in_chrome() -> None:
    if not OPEN_JIRA:
        return
    _open_url_in_chrome(
        JIRA_URL,
        new_window=True,
        label="Jira",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )


def open_asana_in_chrome() -> None:
    if not OPEN_ASANA:
        return
    _open_url_in_chrome(
        ASANA_URL,
        new_window=True,
        label="Asana",
        fullscreen=OPEN_CHROME_FULLSCREEN,
    )



    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        for sub in ("Programs\\cursor\\Cursor.exe", "Programs\\Cursor\\Cursor.exe"):
            if local:
                p = os.path.join(local, *sub.split("\\"))
                if os.path.isfile(p):
                    return p
    return shutil.which("cursor")


def _cursor_largest_main_hwnd_win32() -> int | None:
    """Largest top-level Cursor.exe window (visible or minimized)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    GW_OWNER = 4
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    candidates: list[tuple[int, wintypes.HWND]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd: wintypes.HWND, _lp: wintypes.LPARAM) -> bool:
        if user32.GetWindow(hwnd, GW_OWNER):
            return True
        if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        if not user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == 0:
            return True
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return True
        try:
            buf = ctypes.create_unicode_buffer(4096)
            sz = wintypes.DWORD(len(buf))
            if not kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(sz)):
                return True
            exe_path = buf.value
        finally:
            kernel32.CloseHandle(hproc)
        if os.path.basename(exe_path).lower() != "cursor.exe":
            return True
        r = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return True
        w, h = r.right - r.left, r.bottom - r.top
        if w < 200 or h < 200:
            return True
        candidates.append((w * h, hwnd))
        return True

    user32.EnumWindows(_enum, 0)
    if not candidates:
        return None
    return int(max(candidates, key=lambda t: t[0])[1])


def _cursor_foreground_hwnd_win32(hwnd: int) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    SW_RESTORE = 9
    user32.ShowWindow(hwnd, SW_RESTORE)
    fg = user32.GetForegroundWindow()
    tid_tgt = user32.GetWindowThreadProcessId(hwnd, None)
    tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    if tid_fg and tid_tgt:
        user32.AttachThreadInput(tid_fg, tid_tgt, True)
    user32.SetForegroundWindow(hwnd)
    if tid_fg and tid_tgt:
        user32.AttachThreadInput(tid_fg, tid_tgt, False)


def _cursor_send_f11_fullscreen_win32(hwnd: int) -> None:
    """F11 toggles Zen/fullscreen in Cursor (Electron)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    KEYEVENTF_KEYUP = 0x0002
    VK_F11 = 0x7A
    _cursor_foreground_hwnd_win32(hwnd)
    user32.keybd_event(VK_F11, 0, 0, 0)
    user32.keybd_event(VK_F11, 0, KEYEVENTF_KEYUP, 0)


def _focus_existing_cursor_window_win32() -> bool:
    """Bring an existing Cursor.exe main window to the foreground (no new process)."""
    if sys.platform != "win32":
        return False
    hwnd = _cursor_largest_main_hwnd_win32()
    if hwnd is None:
        return False
    _cursor_foreground_hwnd_win32(hwnd)
    return True


def run_double_clap_actions() -> None:
    """Run outside the mic loop so sleeps do not stall capture."""
    play_song(SONG_URI)
    
    # Open all enabled streaming services
    open_netflix_in_chrome()
    open_youtube_in_chrome()
    open_twitch_in_chrome()
    open_hulu_in_chrome()
    open_disney_plus_in_chrome()
    open_amazon_prime_in_chrome()
    
    # Open all enabled music services
    open_apple_music_in_chrome()
    open_youtube_music_in_chrome()
    open_soundcloud_in_chrome()
    
    # Open all enabled business & financial news
    open_bloomberg_in_chrome()
    open_cnbc_in_chrome()
    open_reuters_in_chrome()
    open_financial_times_in_chrome()
    open_wall_street_journal_in_chrome()
    open_marketwatch_in_chrome()
    open_yahoo_finance_in_chrome()
    
    # Open all enabled news outlets
    open_bbc_in_chrome()
    open_cnn_in_chrome()
    open_the_guardian_in_chrome()
    open_new_york_times_in_chrome()
    open_fox_news_in_chrome()
    
    # Open all enabled social media
    open_twitter_in_chrome()
    open_reddit_in_chrome()
    open_instagram_in_chrome()
    open_tiktok_in_chrome()
    open_discord_in_chrome()
    open_linkedin_in_chrome()
    
    # Open all enabled gaming & sports
    open_steam_in_chrome()
    open_espn_in_chrome()
    
    # Open all enabled crypto & trading
    open_coinbase_in_chrome()
    open_coinmarketcap_in_chrome()
    open_kraken_in_chrome()
    open_binance_btc_in_chrome()
    
    # Open all enabled productivity tools
    open_slack_in_chrome()
    open_notion_in_chrome()
    open_jira_in_chrome()
    open_asana_in_chrome()
    
    # Open AI code assistant
    open_claude_in_chrome()
    
    if JARVIS_WELCOME_ENABLED and JARVIS_WELCOME_PHRASE.strip():
        delay = max(0.0, JARVIS_AFTER_SONG_DELAY_S)
        if delay:
            time.sleep(delay)
        threading.Thread(target=say_jarvis_welcome, daemon=True).start()
    open_cursor_window()


def open_cursor_window() -> None:
    if not FOCUS_EXISTING_CURSOR_ON_DOUBLE_CLAP and not OPEN_NEW_CURSOR_ON_DOUBLE_CLAP:
        return
    exe = _cursor_executable()
    if not exe:
        log.warning(
            "Could not find Cursor (install app or add the `cursor` command to PATH)."
        )
        return
    popen_kw: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        popen_kw["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        if FOCUS_EXISTING_CURSOR_ON_DOUBLE_CLAP:
            focused = (
                sys.platform == "win32" and _focus_existing_cursor_window_win32()
            )
            if not focused:
                subprocess.Popen([exe], **popen_kw)
        if OPEN_NEW_CURSOR_ON_DOUBLE_CLAP:
            subprocess.Popen([exe, "-n"], **popen_kw)
    except OSError as e:
        log.warning("Could not start or focus Cursor: %s", e)
        return
    if sys.platform == "win32" and CURSOR_OPEN_FULLSCREEN:
        time.sleep(0.5)
        hwnd = _cursor_largest_main_hwnd_win32()
        if hwnd is not None:
            _cursor_send_f11_fullscreen_win32(hwnd)
        else:
            log.warning("Cursor fullscreen: no Cursor window found to send F11.")


def main() -> int:
    blocksize = block_samples()
    noise_floor = 1e-4
    last_logged_double = 0.0
    first_clap_time: float | None = None
    spike_armed = True
    welcome_sequence_done = False

    log.info(
        "Listening (double clap: %.2f–%.2fs apart, rate=%d, block=%d ms, "
        "spike_ratio=%.1f, cooldown=%.2fs). Ctrl+C to stop.",
        MIN_DOUBLE_GAP_S,
        MAX_DOUBLE_GAP_S,
        SAMPLE_RATE,
        BLOCK_MS,
        SPIKE_RATIO,
        COOLDOWN_S,
    )
    if SONG_URI.strip():
        log.info("Double clap opens this track: %s", SONG_URI.strip())
    else:
        log.info("SONG_URI is empty — set it to play one song on each double clap.")
    if FOCUS_EXISTING_CURSOR_ON_DOUBLE_CLAP:
        log.info(
            "Double clap will foreground an existing Cursor window (Windows API); "
            "falls back to launching Cursor if none is running."
        )
    if OPEN_NEW_CURSOR_ON_DOUBLE_CLAP:
        log.info("Double clap will also open a new Cursor window (-n).")
    if CURSOR_OPEN_FULLSCREEN and sys.platform == "win32":
        log.info("Cursor will be sent F11 for fullscreen after focus/launch.")
    if OPEN_CLAUDE_CODE_IN_CHROME:
        cu = (os.environ.get("CLAUDE_CODE_URL") or "https://claude.ai/new").strip()
        log.info(
            "After Spotify, open Claude in Chrome%s on monitor %d: %s",
            " fullscreen" if OPEN_CHROME_FULLSCREEN else "",
            CLAUDE_CHROME_MONITOR,
            cu,
        )
    if OPEN_BINANCE_BTC_IN_CHROME:
        bu = (
            os.environ.get("BINANCE_BTC_URL")
            or "https://www.binance.com/en/trade/BTC_USDT"
        ).strip()
        log.info(
            "After Spotify, open Binance BTC in Chrome%s on monitor %d: %s",
            " fullscreen" if OPEN_CHROME_FULLSCREEN else "",
            BINANCE_CHROME_MONITOR,
            bu,
        )
    
    # Log all enabled media & entertainment services
    enabled_services = []
    if OPEN_NETFLIX:
        enabled_services.append(f"Netflix")
    if OPEN_YOUTUBE:
        enabled_services.append(f"YouTube")
    if OPEN_TWITCH:
        enabled_services.append(f"Twitch")
    if OPEN_HULU:
        enabled_services.append(f"Hulu")
    if OPEN_DISNEY_PLUS:
        enabled_services.append(f"Disney+")
    if OPEN_AMAZON_PRIME:
        enabled_services.append(f"Amazon Prime Video")
    if OPEN_APPLE_MUSIC:
        enabled_services.append(f"Apple Music")
    if OPEN_YOUTUBE_MUSIC:
        enabled_services.append(f"YouTube Music")
    if OPEN_SOUNDCLOUD:
        enabled_services.append(f"SoundCloud")
    
    if enabled_services:
        log.info("Streaming & Music Services: %s", ", ".join(enabled_services))
    
    # Log business & financial news services
    news_services = []
    if OPEN_BLOOMBERG:
        news_services.append(f"Bloomberg")
    if OPEN_CNBC:
        news_services.append(f"CNBC")
    if OPEN_REUTERS:
        news_services.append(f"Reuters")
    if OPEN_FINANCIAL_TIMES:
        news_services.append(f"Financial Times")
    if OPEN_WALL_STREET_JOURNAL:
        news_services.append(f"Wall Street Journal")
    if OPEN_MARKETWATCH:
        news_services.append(f"MarketWatch")
    if OPEN_YAHOO_FINANCE:
        news_services.append(f"Yahoo Finance")
    if OPEN_BBC:
        news_services.append(f"BBC")
    if OPEN_CNN:
        news_services.append(f"CNN")
    if OPEN_THE_GUARDIAN:
        news_services.append(f"The Guardian")
    if OPEN_NEW_YORK_TIMES:
        news_services.append(f"New York Times")
    if OPEN_FOX_NEWS:
        news_services.append(f"Fox News")
    
    if news_services:
        log.info("Business & News Services: %s", ", ".join(news_services))
    
    # Log social media services
    social_services = []
    if OPEN_TWITTER:
        social_services.append(f"Twitter")
    if OPEN_REDDIT:
        social_services.append(f"Reddit")
    if OPEN_INSTAGRAM:
        social_services.append(f"Instagram")
    if OPEN_TIKTOK:
        social_services.append(f"TikTok")
    if OPEN_DISCORD:
        social_services.append(f"Discord")
    if OPEN_LINKEDIN:
        social_services.append(f"LinkedIn")
    
    if social_services:
        log.info("Social Media Services: %s", ", ".join(social_services))
    
    # Log gaming & crypto services
    other_services = []
    if OPEN_STEAM:
        other_services.append(f"Steam")
    if OPEN_ESPN:
        other_services.append(f"ESPN")
    if OPEN_COINBASE:
        other_services.append(f"Coinbase")
    if OPEN_COINMARKETCAP:
        other_services.append(f"CoinMarketCap")
    if OPEN_KRAKEN:
        other_services.append(f"Kraken")
    if OPEN_SLACK:
        other_services.append(f"Slack")
    if OPEN_NOTION:
        other_services.append(f"Notion")
    if OPEN_JIRA:
        other_services.append(f"Jira")
    if OPEN_ASANA:
        other_services.append(f"Asana")
    
    if other_services:
        log.info("Gaming, Crypto & Productivity Services: %s", ", ".join(other_services))
    if JARVIS_WELCOME_ENABLED:
        ev, em, ef, er = elevenlabs_env_config()
        log.info(
            "After song + %.2fs: %r (ElevenLabs voice=%s, model=%s, format=%s, pcm_rate=%d)",
            JARVIS_AFTER_SONG_DELAY_S,
            JARVIS_WELCOME_PHRASE.strip(),
            ev or "(unset)",
            em,
            ef,
            er,
        )

    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="float32",
            blocksize=blocksize,
        ) as stream:
            while True:
                data, overflowed = stream.read(blocksize)
                if overflowed:
                    log.warning("Input overflow; try a larger BLOCK_MS")

                level = rms_mono(data)

                quiet_gate = noise_floor * QUIET_GATE_MULT
                if level < quiet_gate:
                    noise_floor = NOISE_FLOOR_ALPHA * noise_floor + (
                        1.0 - NOISE_FLOOR_ALPHA
                    ) * level
                    noise_floor = max(noise_floor, 1e-7)

                threshold = max(noise_floor * SPIKE_RATIO, MIN_RMS)
                now = time.monotonic()
                retrigger_level = threshold * RETRIGGER_RATIO

                if level < retrigger_level:
                    spike_armed = True

                if (
                    spike_armed
                    and level >= threshold
                    and (now - last_logged_double) >= COOLDOWN_S
                ):
                    spike_armed = False
                    if first_clap_time is None:
                        first_clap_time = now
                    else:
                        gap = now - first_clap_time
                        if gap < MIN_DOUBLE_GAP_S:
                            pass
                        elif gap <= MAX_DOUBLE_GAP_S:
                            first_clap_time = None
                            last_logged_double = now
                            if not welcome_sequence_done:
                                welcome_sequence_done = True
                                log.info(
                                    "Double clap detected (gap=%.3fs, rms=%.5f, "
                                    "noise_floor=%.5f, threshold=%.5f) — running welcome once",
                                    gap,
                                    level,
                                    noise_floor,
                                    threshold,
                                )
                                threading.Thread(
                                    target=run_double_clap_actions, daemon=True
                                ).start()
                        else:
                            first_clap_time = now

    except KeyboardInterrupt:
        log.info("Stopped.")
        return 0
    except sd.PortAudioError as e:
        log.error("Audio error: %s", e)
        log.error("If PortAudio fails, install/repair drivers or try another SAMPLE_RATE.")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
