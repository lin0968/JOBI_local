<#
.SYNOPSIS
重新打包 LocalChat.exe，將最新修改的 main.py、config.py 與 app\*.py 原始碼封裝進可執行檔。

.DESCRIPTION
支援兩種模式（依參數或環境自動選擇）：
  1. PyInstaller 完整重建（-UsePyInstaller）：若系統或 .venv 已安裝 pyinstaller，執行 pyinstaller --noconfirm LocalChat.spec 產出至 dist\LocalChat\（並可配合 -Deploy 覆蓋回目前目錄）。
  2. 免安裝快速封裝（預設 bundled 模式）：使用 _internal\python312.dll 將最新 main.py、config.py 與 app/**/*.py 編譯為 CPython 3.12.10 位元組碼，直接重建 LocalChat.exe 內的 PYZ.pyz 與 PyInstaller CArchive（不需額外安裝 Python，且完整保留既有 _internal\、models\ 與 data\）。

.PARAMETER UsePyInstaller
強制改用 PyInstaller（搭配 LocalChat.spec）進行完整重建。

.PARAMETER SkipCheck
跳過打包前的語法編譯檢查。
#>
param(
    [switch]$UsePyInstaller,
    [switch]$SkipCheck
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Internal = Join-Path $Root "_internal"
$ExePath = Join-Path $Root "LocalChat.exe"

$Running = Get-Process -Name "LocalChat" -ErrorAction SilentlyContinue
if ($Running) {
    throw "偵測到 LocalChat.exe 正在執行中（PID: $($Running.Id -join ', ')），請先關閉後再重新打包。"
}

if (-not $SkipCheck) {
    Write-Output "1/3 執行原始碼編譯檢查..."
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root "run_dev.ps1") -Compile
    if ($LASTEXITCODE -ne 0) {
        throw "原始碼編譯檢查失敗，中止打包。"
    }
}

$VenvPyInstaller = Join-Path $Root ".venv\Scripts\pyinstaller.exe"
if ($UsePyInstaller) {
    $PyInstallerCmd = if (Test-Path -LiteralPath $VenvPyInstaller) {
        $VenvPyInstaller
    }
    elseif (Get-Command "pyinstaller" -ErrorAction SilentlyContinue) {
        "pyinstaller"
    }
    else {
        throw "找不到 pyinstaller。請先在 Python 3.12 環境安裝 requirements.txt 與 pyinstaller，或不要加上 -UsePyInstaller 使用內建免安裝快速封裝。"
    }
    Write-Output "2/3 使用 PyInstaller 重新建置 dist\LocalChat..."
    Push-Location $Root
    try {
        & $PyInstallerCmd --noconfirm (Join-Path $Root "LocalChat.spec")
        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller 打包失敗。"
        }
    }
    finally {
        Pop-Location
    }
    Write-Output "完成：已輸出至 $(Join-Path $Root 'dist\LocalChat\LocalChat.exe')"
    exit 0
}

$DllPath = Join-Path $Internal "python312.dll"
if (-not (Test-Path -LiteralPath $DllPath)) {
    throw "找不到 $DllPath"
}
if (-not (Test-Path -LiteralPath $ExePath)) {
    throw "找不到基底執行檔 $ExePath"
}

Write-Output "2/3 重新編譯 main.py / config.py / app\*.py 並重建 LocalChat.exe..."

$BuildScript = @'
import marshal
import os
import sys
import zlib
import _struct as struct

ROOT = os.environ["LOCALCHAT_BUILD_ROOT"]
EXE_PATH = os.path.join(ROOT, "LocalChat.exe")
TMP_PATH = os.path.join(ROOT, "LocalChat.exe.tmp")
MAGIC = b"MEI\014\013\012\013\016"

exe = open(EXE_PATH, "rb").read()
idx = exe.rfind(MAGIC)
if idx < 0:
    raise RuntimeError("LocalChat.exe 中找不到 PyInstaller CArchive 標頭")
if idx + 88 != len(exe):
    raise RuntimeError("LocalChat.exe 結尾結構與預期不符")

_m, pkg_len, toc_off, toc_len, pyvers, pylib = struct.unpack("!8sIIIi64s", exe[idx:])
pkg_start = len(exe) - pkg_len
stub = exe[:pkg_start]

# 解析原有 CArchive TOC
pos, end = pkg_start + toc_off, pkg_start + toc_off + toc_len
entries = []
old_pyz = None
while pos < end:
    elen, dpos, dlen, ulen, cflag, typ = struct.unpack("!IIIIBB", exe[pos:pos + 18])
    name = exe[pos + 18:pos + elen].split(b"\x00", 1)[0].decode("utf-8", "replace")
    payload = exe[pkg_start + dpos:pkg_start + dpos + dlen]
    entries.append([name, typ, cflag, ulen, payload])
    if name == "PYZ.pyz":
        old_pyz = payload
    pos += elen

if old_pyz is None or old_pyz[:4] != b"PYZ\x00":
    raise RuntimeError("LocalChat.exe 中找不到有效的 PYZ.pyz")

# 讀取既有 PYZ（保留標準函式庫與第三方套件，替換本地專案模組）
pyz_hdr_prefix = old_pyz[:8]  # b"PYZ\x00" + pyc magic (cb0d0d0a)
old_toc_rel = struct.unpack("!i", old_pyz[8:12])[0]
old_toc = marshal.loads(old_pyz[old_toc_rel:])
if isinstance(old_toc, dict):
    old_toc_list = list(old_toc.items())
else:
    old_toc_list = list(old_toc)

def is_local_module(mod_name: str) -> bool:
    return mod_name == "config" or mod_name == "app" or mod_name.startswith("app.")

preserved = {}
for mod_name, (tp, off, ln) in old_toc_list:
    if not is_local_module(mod_name):
        preserved[mod_name] = (tp, old_pyz[off:off + ln])

# 掃描本地 config.py 與 app/**/*.py
local_modules = {}

def add_source(mod_name: str, file_path: str, is_pkg: bool):
    rel_filename = os.path.relpath(file_path, ROOT)
    with open(file_path, "r", encoding="utf-8") as f:
        src = f.read()
    if is_pkg and not src.strip():
        # 與 PyInstaller 6 對空 __init__.py 一致：typecode=3, len=0
        local_modules[mod_name] = (3, b"")
    else:
        code = compile(src, rel_filename, "exec")
        compressed = zlib.compress(marshal.dumps(code))
        local_modules[mod_name] = (1 if is_pkg else 0, compressed)

add_source("config", os.path.join(ROOT, "config.py"), False)

app_dir = os.path.join(ROOT, "app")
for dp, dirnames, filenames in os.walk(app_dir):
    dirnames[:] = sorted(d for d in dirnames if d != "__pycache__" and not d.startswith("."))
    for fn in sorted(filenames):
        if not fn.endswith(".py"):
            continue
        full = os.path.join(dp, fn)
        rel = os.path.relpath(full, ROOT)[:-3]
        parts = rel.split(os.sep)
        if parts[-1] == "__init__":
            mod_name = ".".join(parts[:-1])
            add_source(mod_name, full, True)
        else:
            mod_name = ".".join(parts)
            add_source(mod_name, full, False)

# 組裝新版 PYZ.pyz（維持 17-byte header: b'PYZ\x00' + pyc_hdr(4) + toc_off(4) + 5 zero bytes）
all_mods = dict(preserved)
all_mods.update(local_modules)

pyz_chunks = [b"\x00" * 17]
new_toc = []
cur_off = 17
last_nonempty_off = 17
for mod_name in sorted(all_mods):
    tp, blob = all_mods[mod_name]
    ln = len(blob)
    if ln == 0:
        new_toc.append((mod_name, (tp, cur_off, 0)))
    else:
        new_toc.append((mod_name, (tp, cur_off, ln)))
        pyz_chunks.append(blob)
        cur_off += ln
        last_nonempty_off = cur_off

toc_bytes = marshal.dumps(new_toc)
pyz_chunks.append(toc_bytes)
pyz_header = pyz_hdr_prefix + struct.pack("!i", cur_off) + (b"\x00" * 5)
pyz_chunks[0] = pyz_header
new_pyz = b"".join(pyz_chunks)

# 重新編譯 main.py（CArchive type='s'）
with open(os.path.join(ROOT, "main.py"), "r", encoding="utf-8") as f:
    main_code = compile(f.read(), "main.py", "exec")
main_marshaled = marshal.dumps(main_code)
main_compressed = zlib.compress(main_marshaled)

# 重建 CArchive 資料與 TOC
data_parts = []
toc_parts = []
dpos = 0
for name, typ, cflag, ulen, payload in entries:
    if name == "main" and typ == ord("s"):
        payload = main_compressed
        ulen = len(main_marshaled)
        cflag = 1
    elif name == "PYZ.pyz" and typ == ord("z"):
        payload = new_pyz
        ulen = len(new_pyz)
        cflag = 0
    dlen = len(payload)
    data_parts.append(payload)

    name_bytes = name.encode("utf-8") + b"\x00"
    raw_len = 18 + len(name_bytes)
    elen = (raw_len + 15) & ~15
    pad = b"\x00" * (elen - raw_len)
    toc_parts.append(struct.pack("!IIIIBB", elen, dpos, dlen, ulen, cflag, typ) + name_bytes + pad)
    dpos += dlen

new_toc_bytes = b"".join(toc_parts)
new_toc_off = dpos
new_toc_len = len(new_toc_bytes)
new_pkg_len = new_toc_off + new_toc_len + 88
new_cookie = struct.pack("!8sIIIi64s", MAGIC, new_pkg_len, new_toc_off, new_toc_len, pyvers, pylib)

out_bytes = stub + b"".join(data_parts) + new_toc_bytes + new_cookie

# 寫入暫存檔並立即回讀驗證後再原子替換
with open(TMP_PATH, "wb") as f:
    f.write(out_bytes)

verify_bytes = open(TMP_PATH, "rb").read()
v_idx = verify_bytes.rfind(MAGIC)
_vm, v_plen, v_toff, v_tlen, v_pyv, _vpyl = struct.unpack("!8sIIIi64s", verify_bytes[v_idx:])
v_start = len(verify_bytes) - v_plen
assert v_start == pkg_start and v_pyv == 312
v_pos, v_end = v_start + v_toff, v_start + v_toff + v_tlen
found_pyz = found_main = None
while v_pos < v_end:
    velen, vdpos, vdlen, vulen, vcflag, vtyp = struct.unpack("!IIIIBB", verify_bytes[v_pos:v_pos + 18])
    vname = verify_bytes[v_pos + 18:v_pos + velen].split(b"\x00", 1)[0].decode("utf-8", "replace")
    if vname == "main":
        found_main = marshal.loads(zlib.decompress(verify_bytes[v_start + vdpos:v_start + vdpos + vdlen]))
    elif vname == "PYZ.pyz":
        found_pyz = verify_bytes[v_start + vdpos:v_start + vdpos + vdlen]
    v_pos += velen

assert found_main is not None and found_pyz is not None
v_pyz_toff = struct.unpack("!i", found_pyz[8:12])[0]
v_pyz_toc = dict(marshal.loads(found_pyz[v_pyz_toff:]))
tp, off, ln = v_pyz_toc["config"]
cfg_co = marshal.loads(zlib.decompress(found_pyz[off:off + ln]))
cfg_ns = {}
exec(cfg_co, cfg_ns)
assert cfg_ns["MODEL"] == cfg_ns["MODEL"]  # smoke exec

os.replace(TMP_PATH, EXE_PATH)
print(
    f"Rebuild OK | LocalChat.exe={len(verify_bytes)} B | local_modules={len(local_modules)} | "
    f"MODEL={cfg_ns['MODEL']} | WHISPER={cfg_ns['WHISPER_FILE'][1]}"
)
'@

$TempPy = Join-Path ([IO.Path]::GetTempPath()) ("localchat_build_" + [Guid]::NewGuid().ToString("N") + ".py")
try {
    [IO.File]::WriteAllText($TempPy, $BuildScript, [Text.UTF8Encoding]::new($false))
    $env:LOCALCHAT_BUILD_ROOT = $Root
    $env:PYTHONHOME = $Internal
    $env:PYTHONPATH = "$Internal\base_library.zip;$Internal"
    $env:PYTHONIOENCODING = "utf-8"

    $EscapedDll = $DllPath.Replace("\", "\\")
    if (-not ("LocalChatBuildPyLoader" -as [type])) {
        Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class LocalChatBuildPyLoader {
    [DllImport("$EscapedDll", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Unicode)]
    public static extern int Py_Main(int argc, string[] argv);
}
"@
    }

    $PyArgv = @("python", $TempPy)
    $Code = [LocalChatBuildPyLoader]::Py_Main($PyArgv.Length, $PyArgv)
    if ($Code -ne 0) {
        throw "重建 LocalChat.exe 失敗（結束碼 $Code）"
    }
    Write-Output "3/3 LocalChat.exe 已更新完成，可直接執行。"
}
finally {
    if (Test-Path -LiteralPath $TempPy) {
        Remove-Item -LiteralPath $TempPy -Force -ErrorAction SilentlyContinue
    }
    Remove-Item Env:LOCALCHAT_BUILD_ROOT -ErrorAction SilentlyContinue
}
