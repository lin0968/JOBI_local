"""啟動背景程序的共用工具（llama-server、whisper-server、技能的腳本）。"""
import ctypes
import socket
import subprocess
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

_job = None


ctypes.windll.kernel32.SetErrorMode(32769)


def _kill_on_exit_job():
    """建立 Job Object：本程式結束（包含當掉）時，系統會一併結束子程序。"""
    global _job
    if _job is not None:
        return _job
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]

    class BASIC(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

    class EXTENDED(ctypes.Structure):
        _fields_ = [
            ("Basic", BASIC), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    job = k32.CreateJobObjectW(None, None)
    info = EXTENDED()
    info.Basic.LimitFlags = 8192
    k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    _job = (k32, job)
    return _job


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def spawn(args: list[str], log: Path, cwd: Path) -> subprocess.Popen:
    """不開視窗啟動程序，輸出寫到 log 檔。

    cwd 設成模型資料夾、參數裡用相對路徑，這樣即使程式放在含中文的路徑下，
    傳給伺服器的參數仍然全是英數字。
    """
    log.parent.mkdir(parents=True, exist_ok=True)
    out = open(log, "wb")
    p = subprocess.Popen(
        args,
        stdout=out,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        cwd=str(cwd),
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    out.close()
    adopt(p)
    return p


def adopt(p: subprocess.Popen):
    """把子程序（和它之後啟動的子程序）綁在本程式上：本程式結束時一併結束。"""
    try:
        k32, job = _kill_on_exit_job()
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject(job, int(p._handle))
    except Exception:
        pass


def descendants(pid: int, skip: tuple = ("conhost.exe",)) -> list[int]:
    """pid 底下所有子孫程序的 pid（不含 skip 列出的程式，例如主控台視窗的 conhost）。"""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class ENTRY(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ENTRY)]
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    children, names = {}, {}
    try:
        e = ENTRY()
        e.dwSize = ctypes.sizeof(ENTRY)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            children.setdefault(e.th32ParentProcessID, []).append(e.th32ProcessID)
            names[e.th32ProcessID] = e.szExeFile.lower()
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(wintypes.HANDLE(snap))
    found, todo = [], [pid]
    while todo:
        for child in children.get(todo.pop(), []):
            if child not in found and child != pid:
                found.append(child)
                todo.append(child)
    return [p for p in found if names.get(p) not in skip]


def suspend(pids: list[int], on: bool):
    """暫停（on=True）或繼續執行這些程序，例如喚醒時先讓音樂停下來。"""
    nt = ctypes.WinDLL("ntdll")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    call = nt.NtSuspendProcess if on else nt.NtResumeProcess
    for pid in pids:
        handle = k32.OpenProcess(2048, False, pid)
        if handle:
            call(wintypes.HANDLE(handle))
            k32.CloseHandle(wintypes.HANDLE(handle))


def kill_tree(p: subprocess.Popen | None):
    """結束程序和它啟動的所有子程序。"""
    if p is None or p.poll() is not None:
        return
    subprocess.run(
        ["taskkill", "/PID", str(p.pid), "/T", "/F"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        p.wait(3)
    except subprocess.TimeoutExpired:
        p.kill()


def wait_http(url: str, proc: subprocess.Popen, timeout: float) -> bool:
    """等到 url 回 200；程序先結束或逾時就回 False。"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def stop(proc: subprocess.Popen | None):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(3)
    except subprocess.TimeoutExpired:
        proc.kill()


def tail(log: Path, n: int = 600) -> str:
    try:
        return log.read_bytes()[-n:].decode("utf-8", "replace")
    except OSError:
        return ""
