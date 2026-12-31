"""開發時與打包後共用的路徑：一律以程式所在資料夾為根，整個資料夾可以直接搬走。"""
import os
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent.parent

ENGINE = ROOT / "engine"
MODELS = ROOT / "models"
DATA = ROOT / "data"

for _d in (MODELS, DATA):
    _d.mkdir(parents=True, exist_ok=True)

_cwd_lock = threading.Lock()
_log_lock = threading.Lock()


def voice_log(message: str):
    """語音延遲計時，寫到 data/voice-timing.log（config.VOICE_TIMING_LOG 為 False 時不寫）。"""
    import time

    import config

    if not getattr(config, "VOICE_TIMING_LOG", False):
        return
    try:
        with _log_lock, open(DATA / "voice-timing.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d}  {message}\n")
    except OSError:
        pass


@contextmanager
def inside(folder: Path):
    """sherpa-onnx 開不了含中文的路徑：載入模型時暫時把工作目錄切到模型資料夾，檔名一律用相對路徑。
    工作目錄是整個程式共用的，所以各執行緒輪流使用；模型在建立時就讀進記憶體，之後不再需要這個目錄。"""
    with _cwd_lock:
        old = os.getcwd()
        os.chdir(folder)
        try:
            yield
        finally:
            os.chdir(old)
