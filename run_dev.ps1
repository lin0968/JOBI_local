<#
.SYNOPSIS
LocalChat（九嗶 JOBI）二次開發啟動與測試腳本。

.DESCRIPTION
支援兩種執行環境（依序自動偵測，或用 -Runtime 指定）：
  1. venv / 系統 Python 3.12：使用專案內 .venv\Scripts\python.exe（若存在）直接執行原始碼。
  2. 內建執行環境（預設免安裝）：呼叫 _internal\python312.dll，搭配 LocalChat.exe 內嵌的
     標準函式庫/第三方套件位元組碼與 _internal C 擴充模組，同時優先載入本地重建的 *.py 原始碼。

.PARAMETER Classic
啟動傳統 Qt 分頁視窗（相當於 main.py --classic）。

.PARAMETER Compile
使用 py_compile / compileall 檢查所有原始碼語法與編譯正確性。

.PARAMETER Smoke
執行免 GPU/模型的離線冒煙測試（匯入檢查、意圖解析、中文時間解析、模擬家電、鬧鐘、技能、JOBI HTTP/SSE 伺服器）。

.PARAMETER Runtime
指定執行環境：auto（預設）、bundled（強制使用 _internal\python312.dll）、venv（使用 .venv）。

.PARAMETER AppArgs
轉傳給 main.py 的其餘參數（例如 --classic 或 --uninstall）。
#>
param(
    [switch]$Classic,
    [switch]$Compile,
    [switch]$Smoke,
    [ValidateSet("auto", "bundled", "venv")]
    [string]$Runtime = "auto",
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$AppArgs
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Internal = Join-Path $Root "_internal"
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"

if ($Runtime -eq "auto") {
    if (Test-Path -LiteralPath $VenvPython) {
        $Runtime = "venv"
    }
    elseif (Test-Path -LiteralPath (Join-Path $Internal "python312.dll")) {
        $Runtime = "bundled"
    }
    else {
        throw "找不到 .venv\Scripts\python.exe，也找不到 _internal\python312.dll。"
    }
}

$TargetArgs = @()
if ($Classic) { $TargetArgs += "--classic" }
if ($AppArgs) { $TargetArgs += $AppArgs }

function Invoke-BundledPython {
    param([string[]]$PythonArgv)

    $DllPath = (Join-Path $Internal "python312.dll")
    if (-not (Test-Path -LiteralPath $DllPath)) {
        throw "找不到 $DllPath"
    }
    $ExePath = (Join-Path $Root "LocalChat.exe")
    if (-not (Test-Path -LiteralPath $ExePath)) {
        throw "找不到 $ExePath（內建模式需從中讀取標準函式庫與第三方套件 PYZ 索引）"
    }

    $env:PYTHONHOME = $Internal
    $env:PYTHONPATH = "$Root;$Internal\base_library.zip;$Internal"
    $env:PYTHONIOENCODING = "utf-8"

    $EscapedDll = $DllPath.Replace("\", "\\")
    if (-not ("LocalChatDevPyLoader" -as [type])) {
        Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class LocalChatDevPyLoader {
    [DllImport("$EscapedDll", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Unicode)]
    public static extern int Py_Main(int argc, string[] argv);
}
"@
    }

    $FullArgv = @("python") + $PythonArgv
    $ExitCode = [LocalChatDevPyLoader]::Py_Main($FullArgv.Length, $FullArgv)
    if ($ExitCode -ne 0) {
        exit $ExitCode
    }
}

$BootFile = Join-Path ([IO.Path]::GetTempPath()) ("localchat_dev_" + [Guid]::NewGuid().ToString("N") + ".py")

$BootstrapCode = @'
import marshal
import os
import sys
import zlib
import _struct as struct
import _thread
from _frozen_importlib import ModuleSpec

ROOT = os.environ["LOCALCHAT_DEV_ROOT"]
MODE = os.environ.get("LOCALCHAT_DEV_MODE", "run")


def setup_bundled():
    internal = os.path.join(ROOT, "_internal")
    exe_file = os.path.join(ROOT, "LocalChat.exe")
    if os.path.isfile(exe_file) and os.path.isdir(internal):
        with open(exe_file, "rb") as f:
            exe = f.read()
        magic = b"MEI\014\013\012\013\016"
        idx = exe.rfind(magic)
        if idx < 0:
            raise RuntimeError("LocalChat.exe 中找不到 PyInstaller CArchive 標頭")
        _m, pkg_len, toc_off, toc_len, _pyv, _pyl = struct.unpack("!8sIIIi64s", exe[idx:idx + 88])
        pkg_start = idx + 88 - pkg_len
        pos, end = pkg_start + toc_off, pkg_start + toc_off + toc_len
        carch = {}
        pyz_off = None
        while pos < end:
            elen, dpos, dlen, _ulen, cflag, typ = struct.unpack("!IIIIBB", exe[pos:pos + 18])
            name = exe[pos + 18:pos + elen].split(b"\x00", 1)[0].decode("utf-8", "replace")
            if typ == ord("m"):
                carch[name] = (pkg_start + dpos, dlen, cflag)
            elif name == "PYZ.pyz":
                pyz_off = pkg_start + dpos
            pos += elen
        if pyz_off is None:
            raise RuntimeError("LocalChat.exe 中找不到 PYZ.pyz")

        class _BundleFinder:
            def __init__(self):
                self._fp = open(exe_file, "rb")
                self._lock = _thread.allocate_lock()
                self._fp.seek(pyz_off + 8)
                toc_rel = struct.unpack("!i", self._fp.read(4))[0]
                self._fp.seek(pyz_off + toc_rel)
                toc = marshal.load(self._fp)
                self.toc = dict(toc) if isinstance(toc, list) else toc

            def find_spec(self, fullname, path, target=None):
                top = fullname.split(".", 1)[0]
                if top in ("app", "config", "main"):
                    return None
                if fullname in carch:
                    return ModuleSpec(fullname, self, is_package=False)
                if fullname not in self.toc:
                    return None
                ispkg, _off, _ln = self.toc[fullname]
                spec = ModuleSpec(fullname, self, is_package=bool(ispkg))
                if ispkg:
                    spec.submodule_search_locations = [os.path.join(internal, *fullname.split("."))]
                return spec

            def create_module(self, spec):
                return None

            def exec_module(self, module):
                name = module.__name__
                if name in carch:
                    off, ln, cflag = carch[name]
                    with self._lock:
                        self._fp.seek(off)
                        raw = self._fp.read(ln)
                    if cflag:
                        raw = zlib.decompress(raw)
                    code = marshal.loads(raw)
                    origin = os.path.join(internal, name + ".py")
                else:
                    ispkg, off, ln = self.toc[name]
                    if ln == 0:
                        code = compile("", "<namespace:" + name + ">", "exec")
                    else:
                        with self._lock:
                            self._fp.seek(pyz_off + off)
                            raw = self._fp.read(ln)
                        code = marshal.loads(zlib.decompress(raw))
                    parts = name.split(".")
                    if ispkg:
                        pkg_dir = os.path.join(internal, *parts)
                        module.__path__ = [pkg_dir]
                        origin = os.path.join(pkg_dir, "__init__.py")
                    else:
                        origin = os.path.join(internal, *parts) + ".py"
                module.__file__ = origin
                exec(code, module.__dict__)

        for d in (
            internal,
            os.path.join(internal, "PySide6"),
            os.path.join(internal, "shiboken6"),
            os.path.join(internal, "sherpa_onnx", "lib"),
            os.path.join(internal, "numpy.libs"),
        ):
            if os.path.isdir(d):
                os.add_dll_directory(d)

        os.environ["PATH"] = ";".join(
            p for p in (
                os.path.join(internal, "PySide6"),
                os.path.join(internal, "shiboken6"),
                os.path.join(internal, "sherpa_onnx", "lib"),
                internal,
            )
        ) + ";" + os.environ.get("PATH", "")
        os.environ["QT_PLUGIN_PATH"] = os.path.join(internal, "PySide6", "plugins")
        sys.meta_path.insert(2, _BundleFinder())


if os.environ.get("LOCALCHAT_DEV_RUNTIME") == "bundled":
    setup_bundled()

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)

if MODE == "compile":
    files = [os.path.join(ROOT, "config.py"), os.path.join(ROOT, "main.py")]
    for sub in ("app", "skills"):
        top = os.path.join(ROOT, sub)
        if os.path.isdir(top):
            for dp, _, fns in os.walk(top):
                for fn in sorted(fns):
                    if fn.endswith(".py"):
                        files.append(os.path.join(dp, fn))
    checked = 0
    for fp in sorted(set(files)):
        with open(fp, "r", encoding="utf-8") as f:
            compile(f.read(), fp, "exec")
        checked += 1
    print(f"Compile check PASS ({checked} files)")
    sys.exit(0)

elif MODE == "smoke":
    import importlib
    import json
    import pathlib
    import tempfile
    import urllib.error
    import urllib.request
    from datetime import datetime
    import numpy as np
    import pypinyin
    import sherpa_onnx
    from PySide6 import QtCore, QtWidgets
    import config
    import main
    from app import (
        audio, camera, chat_view, downloader, engine, enroll_dialog, installinfo,
        net, paths, proc, profiles, search, setup_dialog, skills, store, stt,
        style, talk_button, uninstall, wake, window, workers, zh,
    )
    from app.jobs import alarms, browser, home, host, intents, report, server, timeparse, tools, weather

    assert paths.ROOT.resolve() == pathlib.Path(ROOT).resolve(), f"Unexpected paths.ROOT: {paths.ROOT}"
    assert net.CA_FILE.is_file(), f"Missing CA bundle: {net.CA_FILE}"
    assert len(downloader.required()) > 0
    assert store.Settings.DEFAULTS["whisper_model"] == "sensevoice"
    assert downloader.whisper_item("sensevoice").present(), "Missing SenseVoice model"
    assert stt.WhisperEngine("sensevoice").fast and not stt.WhisperEngine("small").fast
    assert zh.s2tw("明天早上七点叫我起牀") == "明天早上七點叫我起床" and zh.s2tw("什么准不准") == "什麼準不準"
    assert stt.fix_names("害酒幣今天天氣", "嗨九嗶") == "嗨九嗶今天天氣"
    assert stt.fix_names("九比一領先", "九嗶") == "九比一領先"
    assert downloader.whisper_item("small").present() and downloader.whisper_item("base").present()
    assert stt.WhisperEngine("small").model == "small" and stt.WhisperEngine("base").model == "base"
    assert (paths.ENGINE / "llama-cpu" / "llama-server.exe").is_file()
    assert (paths.ENGINE / "whisper" / "whisper-server.exe").is_file()

    assert intents.match("明天早上七點叫我起床").kind == "alarm"
    assert intents.match("把客廳冷氣調到25度").args == {"kind": "ac", "room": "客廳", "action": "set", "value": 25}
    assert intents.match("打開智慧管家").args == {"page": "butler"}
    for said in ("回主畫面", "回儲畫面", "回到住畫面", "回書畫面", "揮出畫面"):
        assert intents.match(said).args == {"page": "home"}, said
    assert intents.match("打開雲間視器").args == {"page": "monitor"}
    assert intents.match("打開智會管家").args == {"page": "butler"}
    assert intents.match("把客聽冷器打開").args == {"kind": "ac", "room": "客廳", "action": "on"}
    assert intents.match("打開進音").args == {"dir": "mute"}
    assert intents.match("明天會不會下魚").kind == "weather"
    for said in ("今天心情不好", "你覺得人生的意義是什麼", "幫我寫一首詩"):
        assert intents.match(said) is None, said
    assert intents.match("撥放周杰倫的稻香").args == {"mode": "song", "query": "周杰倫 稻香"}
    assert intents.match("打開 YouTube 播放晴天").args == {"mode": "song", "query": "晴天"}
    assert intents.match("把音樂關掉").args == {"mode": "stop", "query": ""}
    assert intents.match("暫停播放").args == {"mode": "pause", "query": ""}
    assert intents.match("繼續播放").args == {"mode": "resume", "query": ""}
    assert intents.match("晴天是誰唱的") is None
    now = datetime(2026, 12, 1, 10, 0)
    w = timeparse.parse("十分鐘後", now)
    assert w is not None and w.at == datetime(2026, 12, 1, 10, 10)
    assert timeparse.spoken(w.at, now, relative=True) == "十分鐘後"
    assert pypinyin.lazy_pinyin("嗨九嗶") == ["hai", "jiu", "bi"]
    lex = wake.Lexicon(wake.kws_dir())
    assert config.WAKE_WORD == "嗨九嗶"
    for said in (config.WAKE_WORD, "Hey JOBI", "九嗶", "JOBI", "燈"):
        assert lex.encode(said), said
    for said in ("嗨九嗶，打開智慧管家", "九嗶打開智慧管家", "Hey JOBI 打開智慧管家", "JOBI，打開智慧管家"):
        assert intents.match(said).args == {"page": "butler"}, said
    q_off, q_alarm = "確定要關閉所有家電嗎？", "確定要取消全部 3 個鬧鐘和提醒嗎？"
    for said in ("確定", "確認。", "好", "好啊", "對，確定", "可以", "嗯，關掉", "確定關閉所有家電", "嗨九嗶，確定"):
        assert intents.answer(said, q_off) == "confirm", said
    for said in ("取消", "不要", "不用了", "算了", "先不要", "不要關", "好，取消", "確定取消"):
        assert intents.answer(said, q_off) == "cancel", said
    assert intents.answer("確定取消", q_alarm) == "confirm" and intents.answer("不要取消", q_alarm) == "cancel"
    for said in ("確定嗎", q_off, q_alarm, "要不要吃飯", "好吃", "可以幫我開電視嗎", "今天天氣很好", "打開客廳燈", "不確定", ""):
        assert intents.answer(said, q_off) is None, said
    assert zh.speakable("**測試** 😊！").strip() == "測試 ！"
    assert zh.split_sentences("好。今天天氣很好，適合出門。還") == (["好。今天天氣很好，適合出門。"], "還")
    assert zh.split_sentences("今天台北的天氣晴朗溫暖舒適，氣溫大約") == ([], "今天台北的天氣晴朗溫暖舒適，氣溫大約")
    assert zh.split_sentences("今天台北的天氣晴朗溫暖舒適，氣溫大約", first=True) == (["今天台北的天氣晴朗溫暖舒適，"], "氣溫大約")
    assert zh.split_sentences("好的，", first=True) == ([], "好的，")
    assert zh.split_sentences("價格是 1,000 元左右的那一款喔", first=True)[0] == []
    _t = audio.trim_silence(np.concatenate([np.zeros(16000), np.full(1600, 0.5), np.zeros(16000)]).astype(np.float32), 16000)
    assert abs(len(_t) - (1600 + 480 + 1920)) <= 2, len(_t)

    qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["localchat-smoke", "-platform", "offscreen"])
    qapp.setStyleSheet(style.STYLE)
    cv = chat_view.ChatView(config.APP_NAME)
    cv.add_user("你好")
    cv.add_ai("測試")
    tb = talk_button.TalkButton()
    assert tb.text() == talk_button.TalkButton.IDLE_TEXT
    tw = workers.TtsWorker()
    assert not tw.pending
    tw.say("你好。")
    assert tw.pending
    tw._in_flight = 1
    tw.ack()
    assert tw._in_flight == 0
    ww = wake.WakeWorker()
    ww.set_mode(wake.WakeWorker.COMMAND, flush=True)
    assert ww._flush_command is True

    with tempfile.TemporaryDirectory() as tmp:
        td = pathlib.Path(tmp)
        h = home.Home(td / "home.json")
        res = h.apply("ac", "客廳", "set", 24)
        assert res.device["temp"] == 24 and res.device["power"] is True
        a = alarms.Alarms(td / "alarms.json")
        a.add(datetime(2026, 12, 1, 9, 55), "喝水", "reminder")
        assert len(a.due(datetime(2026, 12, 1, 10, 0))) == 1

    sk = skills.Skills()
    assert sk.check() == [], f"Skill check problems: {sk.check()}"
    actions = []
    srv = server.Server(pathlib.Path(ROOT) / "web", on_action=actions.append)
    srv.start()
    try:
        srv.hub.publish("state", {"page": "home", "overlay": None, "brand": config.JOBS_BRAND})
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/?demo=ui-01", timeout=5) as r:
            assert r.status == 200 and "text/html" in r.headers.get("Content-Type", "")
            assert 'id="stage"' in r.read().decode("utf-8")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/api/state", timeout=5)
            raise AssertionError("Expected 403 without token")
        except urllib.error.HTTPError as e:
            assert e.code == 403
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/api/state?t={srv.token}", timeout=5) as r:
            assert r.status == 200
            st = json.loads(r.read().decode("utf-8"))
            assert st["page"] == "home" and st["brand"] == config.JOBS_BRAND
        req = urllib.request.Request(
            f"http://127.0.0.1:{srv.port}/api/action?t={srv.token}",
            data=json.dumps({"action": "tap", "target": "butler"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
        assert actions == [{"action": "tap", "target": "butler"}]
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/events?t={srv.token}", timeout=5) as r:
            first_event = r.readline().decode("utf-8").strip()
            assert first_event == "event: state"
    finally:
        srv.stop()

    missing_models = [i.label for i in downloader.missing()]
    print(
        f"Smoke PASS | Python={sys.version.split()[0]} | PySide6/Qt={QtCore.qVersion()} | "
        f"numpy={np.__version__} | pypinyin={pypinyin.__version__} | sherpa_onnx=ok | "
        f"skills={len(sk.items)} | tools={len(tools.TOOLS)} | missing_models={len(missing_models)}"
    )
    sys.exit(0)

else:
    main_py = os.path.join(ROOT, "main.py")
    sys.argv = [main_py] + sys.argv[1:]
    with open(main_py, "r", encoding="utf-8") as f:
        code = compile(f.read(), main_py, "exec")
    ns = {"__name__": "__main__", "__file__": main_py}
    exec(code, ns, ns)
'@

try {
    [IO.File]::WriteAllText($BootFile, $BootstrapCode, [Text.UTF8Encoding]::new($false))
    $env:LOCALCHAT_DEV_ROOT = $Root
    $env:LOCALCHAT_DEV_RUNTIME = $Runtime
    if ($Compile) {
        $env:LOCALCHAT_DEV_MODE = "compile"
    }
    elseif ($Smoke) {
        $env:LOCALCHAT_DEV_MODE = "smoke"
    }
    else {
        $env:LOCALCHAT_DEV_MODE = "run"
    }

    if ($Runtime -eq "venv") {
        & $VenvPython $BootFile @TargetArgs
        exit $LASTEXITCODE
    }
    else {
        Invoke-BundledPython -PythonArgv (@($BootFile) + $TargetArgs)
    }
}
finally {
    if (Test-Path -LiteralPath $BootFile) {
        Remove-Item -LiteralPath $BootFile -Force -ErrorAction SilentlyContinue
    }
    Remove-Item Env:LOCALCHAT_DEV_ROOT -ErrorAction SilentlyContinue
    Remove-Item Env:LOCALCHAT_DEV_RUNTIME -ErrorAction SilentlyContinue
    Remove-Item Env:LOCALCHAT_DEV_MODE -ErrorAction SilentlyContinue
}
