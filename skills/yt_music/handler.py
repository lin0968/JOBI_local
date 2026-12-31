"""播放 YouTube 音樂：用獨立設定檔在背景開啟瀏覽器 YouTube 播放分頁，暫停或停止時直接關閉該分頁。"""
import ctypes
import json
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import winreg
from pathlib import Path

from app import proc
from app.jobs.browser import find_edge
from app.net import urlopen
from app.paths import DATA

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
_CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
_SW_SHOWNOACTIVATE = 4
_SW_MINIMIZE = 6
_HWND_BOTTOM = 1
_SWP_NOACTIVATE_POS = 0x0013  # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE

_lock = threading.RLock()
_proc: subprocess.Popen | None = None
_current: tuple[str, str, dict] | None = None
_paused_track: tuple[str, str, dict] | None = None
_wake_stopped_at: float = 0.0


def _browser() -> str | None:
    edge = find_edge()
    if edge:
        return edge
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as k:
                path = winreg.QueryValue(k, None)
                if path and Path(path).exists():
                    return path
        except OSError:
            pass
    return next((p for p in _CHROME_PATHS if Path(p).exists()), None)


def _profile_dir(settings: dict) -> Path:
    return DATA / str(settings.get("profile") or "yt_music")


def _extract_title(obj) -> str:
    if not isinstance(obj, dict):
        return ""
    if obj.get("simpleText"):
        return str(obj["simpleText"])
    if obj.get("content"):
        return str(obj["content"])
    runs = obj.get("runs")
    if isinstance(runs, list):
        return "".join(str(r.get("text", "")) for r in runs if isinstance(r, dict))
    return ""


def _find_video(data) -> tuple[str, str] | None:
    """從 ytInitialData 找出第一個可播放的 YouTube 影片 (video_id, title)。"""
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if "videoRenderer" in node and isinstance(node["videoRenderer"], dict):
                vr = node["videoRenderer"]
                vid = vr.get("videoId")
                title = _extract_title(vr.get("title"))
                if vid and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(vid)):
                    return str(vid), title or "YouTube 音樂"
            if "lockupViewModel" in node and isinstance(node["lockupViewModel"], dict):
                lm = node["lockupViewModel"]
                vid = lm.get("contentId")
                if lm.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO" and vid:
                    meta = (lm.get("metadata") or {}).get("lockupMetadataViewModel") or {}
                    title = _extract_title(meta.get("title"))
                    return str(vid), title or "YouTube 音樂"
            for val in reversed(list(node.values())):
                if isinstance(val, (dict, list)):
                    stack.append(val)
        elif isinstance(node, list):
            for item in reversed(node):
                if isinstance(item, (dict, list)):
                    stack.append(item)
    return None


def _search_youtube(query: str, timeout: float = 15.0) -> tuple[str, str] | None:
    qs = urllib.parse.urlencode({"search_query": query})
    req = urllib.request.Request(
        f"https://www.youtube.com/results?{qs}",
        headers={"User-Agent": _UA, "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8"},
    )
    with urlopen(req, timeout=timeout) as r:
        html = r.read(2_500_000).decode("utf-8", "replace")
    marker = html.find("ytInitialData")
    if marker >= 0:
        brace = html.find("{", marker)
        if brace >= 0:
            try:
                data, _ = json.JSONDecoder().raw_decode(html, brace)
                hit = _find_video(data)
                if hit:
                    return hit
            except ValueError:
                pass
    m = re.search(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', html)
    if m:
        return m.group(1), query
    return None


def _each_window(root_pid: int, fn):
    try:
        u32 = ctypes.WinDLL("user32")
        pids = set([root_pid] + proc.descendants(root_pid))
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def cb(hwnd, _lp):
            pid = ctypes.c_ulong()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids and u32.IsWindowVisible(hwnd):
                fn(u32, hwnd)
            return True

        u32.EnumWindows(WNDENUMPROC(cb), 0)
    except Exception:
        pass


def _background_after_start(p: subprocess.Popen):
    """先保持視窗可見但不搶焦點讓 YouTube 開始緩衝播放，待起播後再最小化到背景。"""
    ev = threading.Event()
    for wait_s in (0.8, 1.0):
        ev.wait(wait_s)
        if p is not _proc or p.poll() is not None:
            return
        _each_window(p.pid, lambda u32, h: u32.SetWindowPos(h, _HWND_BOTTOM, 0, 0, 0, 0, _SWP_NOACTIVATE_POS))
    ev.wait(3.2)
    if p is not _proc or p.poll() is not None:
        return
    _each_window(p.pid, lambda u32, h: u32.ShowWindow(h, _SW_MINIMIZE))


def _open_tab(url: str, browser_exe: str, profile: Path) -> subprocess.Popen:
    profile.mkdir(parents=True, exist_ok=True)
    si = subprocess.STARTUPINFO()
    si.dwFlags = subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = _SW_SHOWNOACTIVATE
    args = [
        browser_exe,
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-background-mode",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--disable-background-timer-throttling",
        "--disable-features=Translate,msEdgeSidebarV2,msHubApps,msUndersideButton,msEdgeShopping",
        "--autoplay-policy=no-user-gesture-required",
        "--window-position=60,60",
        "--window-size=400,260",
        f"--app={url}",
    ]
    p = subprocess.Popen(args, startupinfo=si, close_fds=True)
    proc.adopt(p)
    threading.Thread(target=_background_after_start, args=(p,), daemon=True).start()
    return p


def available(settings: dict) -> str | None:
    if _browser() is None:
        return "找不到 Microsoft Edge 或 Google Chrome 瀏覽器。"
    return None


def playing() -> bool:
    return _proc is not None and _proc.poll() is None


def speech_hint() -> str:
    return "停止播放、暫停一下、繼續播放" if playing() else ""


def stop() -> bool:
    """關閉目前的 YouTube 播放分頁。原本有在播放時回傳 True。"""
    global _proc, _current
    with _lock:
        was = playing()
        proc.kill_tree(_proc)
        _proc = None
        _current = None
        return was


def pause(reason: str = "user") -> bool:
    """暫停播放：直接關閉（刪除）YouTube 播放分頁，並記住曲目供手動繼續播放。"""
    global _paused_track, _wake_stopped_at
    with _lock:
        track = _current
        was = stop()
        if track is not None:
            _paused_track = track
        if reason == "wake":
            if was:
                _wake_stopped_at = time.monotonic()
            return False
        if was or (time.monotonic() - _wake_stopped_at < 20):
            _wake_stopped_at = 0.0
            return True
        return False


def resume(reason: str = "user") -> bool:
    """重新開啟上次暫停的 YouTube 播放分頁。僅於使用者主動要求時重開。"""
    global _proc, _current, _paused_track, _wake_stopped_at
    if reason != "user":
        return False
    with _lock:
        if playing():
            return True
        if _paused_track is None:
            return False
        browser_exe = _browser()
        if browser_exe is None:
            return False
        url, title, saved_settings = _paused_track
        _proc = _open_tab(url, browser_exe, _profile_dir(saved_settings))
        _current = (url, title, saved_settings)
        _paused_track = None
        _wake_stopped_at = 0.0
        return True


def run(arguments: dict, settings: dict) -> str:
    global _proc, _current, _paused_track, _wake_stopped_at
    mode = str(arguments.get("mode") or "").strip()
    query = str(arguments.get("query") or "").strip()

    if mode == "stop":
        with _lock:
            _paused_track = None
            stopped = stop() or (time.monotonic() - _wake_stopped_at < 20)
            _wake_stopped_at = 0.0
        return "已關閉 YouTube 播放分頁。" if stopped else "目前沒有在播放音樂。"
    if mode == "pause":
        return "已暫停並關閉 YouTube 播放分頁。" if pause("user") else "目前沒有在播放音樂。"
    if mode == "resume":
        if resume("user"):
            title = _current[1] if _current else "音樂"
            return f"已重新開啟瀏覽器播放分頁：{title}"
        return "目前沒有暫停中的音樂。"
    if mode not in ("song", "artist") or not query:
        return "沒有說要播放哪首歌或哪位歌手。"

    browser_exe = _browser()
    if browser_exe is None:
        return "找不到可以開啟 YouTube 的瀏覽器（需要 Microsoft Edge 或 Chrome）。"

    timeout = float(settings.get("timeout", 15))
    try:
        hit = _search_youtube(query, timeout=timeout)
    except Exception as e:
        return f"搜尋 YouTube 失敗：{e}"
    if hit is None:
        return f"在 YouTube 找不到「{query}」。"

    vid, title = hit
    url = f"https://www.youtube.com/watch?v={vid}"
    with _lock:
        stop()
        _paused_track = None
        _wake_stopped_at = 0.0
        _proc = _open_tab(url, browser_exe, _profile_dir(settings))
        _current = (url, title, dict(settings))
    return f"已透過瀏覽器在後台開啟播放：{title}"
