"""首次啟動下載：兩個來源、續傳、SHA256 驗證、已存在就跳過。這個檔案不依賴 Qt。"""
import hashlib
import http.client
import shutil
import tarfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import config
from . import net
from .paths import MODELS


@dataclass
class Item:
    label: str
    url: str
    dest: Path
    size: int
    sha256: str
    extract_to: Path | None = None
    check: str = "model.onnx"
    keep: tuple = ()

    def present(self) -> bool:
        if self.extract_to is not None:
            return (self.extract_to / self.check).exists()
        return self.dest.exists() and self.dest.stat().st_size == self.size


def tts_dir() -> Path:
    return MODELS / "tts" / config.TTS_DIR


def whisper_spec(key: str | None = None) -> tuple[str, dict]:
    models = getattr(config, "WHISPER_MODELS", None)
    if models:
        picked = key if key in models else config.WHISPER_MODEL
        return picked, models[picked]
    return "small", {"label": "whisper small", "file": config.WHISPER_FILE}


def sensevoice_dir() -> Path:
    return MODELS / "stt" / config.SENSEVOICE_DIR


def whisper_item(key: str | None = None) -> Item:
    picked, spec = whisper_spec(key)
    url, rel, size, sha = spec["file"]
    if spec.get("archive"):            # SenseVoice：壓縮檔，只留模型與字表
        return Item(f"語音辨識模型（{spec.get('name', picked)}）", url, MODELS / rel, size, sha,
                    extract_to=sensevoice_dir(), check="model.int8.onnx", keep=("model.int8.onnx", "tokens.txt"))
    return Item(f"語音辨識模型（{picked}）", url, MODELS / rel, size, sha)


def required() -> list[Item]:
    """依目前 config 列出執行所需的全部檔案。"""
    from .store import Settings

    keys = [config.MODEL]
    spec = config.MODELS[config.MODEL]["spec"][0] if config.SPEC_TYPE == "auto" else config.SPEC_TYPE
    if spec == "draft-simple" and config.DRAFT_MODEL not in keys:
        keys.append(config.DRAFT_MODEL)
    items = []
    for key in keys:
        m = config.MODELS[key]
        names = ["語言模型", "影像模組"] if key == config.MODEL else ["草稿模型", "草稿影像模組"]
        files = m["files"] if key == config.MODEL else m["files"][:1]
        for (url, rel, size, sha), name in zip(files, names):
            items.append(Item(f"{m['label']} {name}", url, MODELS / rel, size, sha))
    items.append(whisper_item(Settings()["whisper_model"]))
    url, rel, size, sha = config.TTS_ARCHIVE
    items.append(Item("朗讀語音模型", url, MODELS / rel, size, sha, extract_to=tts_dir()))
    url, rel, size, sha = config.KWS_ARCHIVE
    items.append(Item(
        "喚醒詞模型",
        url,
        MODELS / rel,
        size,
        sha,
        extract_to=MODELS / "wake" / config.KWS_DIR,
        check=f"encoder-{config.KWS_MODEL}.int8.onnx",
        keep=(
            f"{config.KWS_MODEL}.int8.onnx",
            f"decoder-{config.KWS_MODEL}.onnx",
            "tokens.txt",
            "en.phone",
        ),
    ))
    for label, (url, rel, size, sha) in (("聲紋模型", config.SPEAKER_FILE), ("語音偵測模型", config.VAD_FILE)):
        items.append(Item(label, url, MODELS / rel, size, sha))
    return items


def missing() -> list[Item]:
    return [i for i in required() if not i.present()]


class Cancelled(Exception):
    pass


def _sha256(path: Path, cancelled) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1048576):
            if cancelled():
                raise Cancelled()
            h.update(chunk)
    return h.hexdigest()


class SourceError(Exception):
    """這個來源不能用（訊息是原因），該換另一個來源。"""


def _remote_size(r) -> int | None:
    """伺服器說整個檔案有多大；沒說就回 None。"""
    text = r.headers.get("Content-Range", "").rpartition("/")[2] if r.status == 206 else r.headers.get("Content-Length")
    return int(text) if text and text.isdigit() else None


def _download(url: str, part: Path, size: int, sha256: str, progress, cancelled):
    """從一個來源下載到 part 並驗證。失敗丟出 SourceError；已下載的部分會留著，下次或另一個來源可以接續。"""
    reason, best, stuck = "", 0, 0
    while stuck < 3:                    # 連續 3 次都沒有進度才放棄；大檔案中途斷幾次很正常，有前進就繼續接
        stuck += 1
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            part.unlink()
            have = 0
        best = max(best, have)
        if have < size:
            req = urllib.request.Request(url, headers={"User-Agent": "LocalChat"})
            if have:
                req.add_header("Range", f"bytes={have}-")
            try:
                with net.urlopen(req, timeout=20) as r:
                    if have and r.status != 206:
                        have = 0
                    if _remote_size(r) not in (None, size):
                        raise SourceError("來源的檔案已被更換")
                    with open(part, "ab" if have else "wb") as f:
                        while chunk := r.read(262144):
                            if cancelled():
                                raise Cancelled()
                            f.write(chunk)
                            have += len(chunk)
                            if have >= best + 1048576:
                                best, stuck = have, 0
                            progress(have)
            except urllib.error.HTTPError as e:
                reason = f"HTTP {e.code}"
                if e.code < 500 and e.code not in (408, 429):
                    break
                continue
            except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                reason = net.explain(e)
                continue
            if have < size:
                reason = "連線中斷"
                continue
        if not sha256 or _sha256(part, cancelled) == sha256:
            return
        part.unlink(missing_ok=True)
        reason = "檔案驗證失敗"
        break
    raise SourceError(reason)


def _download_files(item: Item, files, progress, cancelled):
    """第二來源沒有壓縮檔時：把用得到的檔案逐一下載，湊成跟解壓縮後一樣的資料夾。"""
    tmp = item.extract_to.with_name(item.extract_to.name + ".files")
    tmp.mkdir(parents=True, exist_ok=True)
    total, done = sum(f[2] for f in files), 0
    for url, name, size, sha in files:
        dest = tmp / name
        if not (dest.exists() and dest.stat().st_size == size):
            part = tmp / (name + ".part")
            _download(url, part, size, sha, lambda n, b=done: progress(item.size * (b + n) // total), cancelled)
            part.replace(dest)
        done += size
    shutil.rmtree(item.extract_to, ignore_errors=True)
    tmp.replace(item.extract_to)


def fetch(item: Item, progress, cancelled=lambda: False):
    """下載一個模型，主要來源不行就改用 config.MIRRORS 的第二來源。
    progress(已下載位元組) 會被反覆呼叫。兩個來源都失敗才丟出 RuntimeError。"""
    item.dest.parent.mkdir(parents=True, exist_ok=True)
    part = item.dest.with_name(item.dest.name + ".part")
    mirror = config.MIRRORS.get(item.url)
    try:
        _download(item.url, part, item.size, item.sha256, progress, cancelled)
    except SourceError as first:
        if mirror is None:
            raise RuntimeError(f"{item.label} 下載失敗：{first}") from first
        try:
            if isinstance(mirror, str):
                _download(mirror, part, item.size, item.sha256, progress, cancelled)
            else:
                _download_files(item, mirror, progress, cancelled)
                part.unlink(missing_ok=True)
                progress(item.size)
                return
        except SourceError as second:
            raise RuntimeError(f"{item.label} 下載失敗，兩個來源都不行（主要來源：{first}；第二來源：{second}）。") from second
    progress(item.size)
    if item.extract_to is None:
        part.replace(item.dest)
        return
    tmp = item.extract_to.with_name(item.extract_to.name + ".extracting")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with tarfile.open(part, "r:bz2") as tar:
        members = [
            m for m in tar.getmembers()
            if not item.keep or (m.isfile() and any(k in Path(m.name).name for k in item.keep))
        ]
        tar.extractall(tmp, members=members, filter="data")
    inner = tmp / item.extract_to.name
    shutil.rmtree(item.extract_to, ignore_errors=True)
    (inner if inner.is_dir() else tmp).replace(item.extract_to)
    shutil.rmtree(tmp, ignore_errors=True)
    part.unlink(missing_ok=True)
