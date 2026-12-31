"""背景執行緒：一般工作、模型對話串流、朗讀合成。"""
import queue
import socket
import threading
import time

import numpy as np
from PySide6.QtCore import QThread, Signal

import config
from . import downloader
from .audio import trim_silence
from .paths import inside, voice_log
from .search import with_reference
from .skills import with_result
from .zh import speakable, to_simplified


class Task(QThread):
    """在背景跑一個函式，結束時發出 ok(結果) 或 failed(訊息)。"""
    ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, parent=None):
        super().__init__(parent)
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.ok.emit(self.fn(*self.args))
        except Exception as e:
            self.failed.emit(str(e) or type(e).__name__)


class ChatWorker(QThread):
    text = Signal(str)
    done = Signal(dict)
    failed = Signal(str)
    tool = Signal(str, object)

    def __init__(self, engine, messages, search=None, question="", parent=None, skills=None):
        super().__init__(parent)
        self.engine, self.messages = engine, messages
        self.search, self.question = search, question
        self.skills = skills
        self.holder = []
        self.cancelled = False

    def run(self):
        try:
            messages = self.messages
            used_tool = False
            if self.skills is not None:
                picked = self.skills.decide(self.engine, messages, self.question, self.holder)
                if self.cancelled:
                    return
                if picked:
                    skill, arguments = picked
                    self.tool.emit(skill.title, "")
                    result = skill.run(arguments)
                    self.tool.emit(skill.title, result)
                    if self.cancelled:
                        return
                    if isinstance(result, dict) and result.get("handoff"):
                        return
                    messages = messages[:-1] + [with_result(messages[-1], skill, result)]
                    used_tool = True
            if self.search is not None and not used_tool:
                results = self.search.lookup(self.engine, messages, self.question, self.holder)
                if self.cancelled:
                    return
                if results:
                    messages = messages[:-1] + [with_reference(messages[-1], results)]
            for kind, value in self.engine.chat(messages, holder=self.holder):
                if self.cancelled:
                    return
                (self.text if kind == "text" else self.done).emit(value)
        except Exception as e:
            if not self.cancelled:
                self.failed.emit(str(e) or type(e).__name__)

    def cancel(self):
        self.cancelled = True
        for conn in self.holder:
            try:
                conn.sock.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                pass


class TtsWorker(QThread):
    """載入 sherpa-onnx 朗讀模型，逐句合成。"""
    ready = Signal()
    failed = Signal(str)
    audio = Signal(object, int, int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.jobs = queue.Queue()
        self.round = 0
        self.speed = 1.0
        self._lock = threading.Lock()
        self._busy = False
        self._in_flight = 0

    @property
    def pending(self) -> bool:
        with self._lock:
            return self._busy or self._in_flight > 0 or not self.jobs.empty()

    def ack(self):
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)

    def say(self, text: str):
        text = speakable(text)
        if text:
            self.jobs.put((self.round, text))

    def cancel(self):
        self.round += 1

    def shutdown(self):
        self.round += 1
        self.jobs.put(None)

    def run(self):
        try:
            import sherpa_onnx
            d = downloader.tts_dir()
            fsts = [name for name in ("date.fst", "number.fst", "phone.fst") if (d / name).exists()]
            vits_cfg = sherpa_onnx.OfflineTtsVitsModelConfig(
                model="model.onnx", lexicon="lexicon.txt", tokens="tokens.txt",
            )
            with inside(d):
                tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
                    model=sherpa_onnx.OfflineTtsModelConfig(vits=vits_cfg, num_threads=4, provider="cpu"),
                    rule_fsts=",".join(fsts), max_num_sentences=1,
                ))
        except Exception as e:
            self.failed.emit(f"朗讀模型載入失敗：{e}")
            return
        self.ready.emit()
        while (job := self.jobs.get()) is not None:
            rnd, text = job
            if rnd != self.round:
                continue
            with self._lock:
                self._busy = True
            try:
                t0 = time.perf_counter()
                out = tts.generate(to_simplified(text), sid=0, speed=self.speed)
                took = time.perf_counter() - t0
                if rnd == self.round and len(out.samples):
                    samples = np.asarray(out.samples, dtype=np.float32)
                    peak = float(np.abs(samples).max())
                    # 固定音量倍率（不再每句各自拉到同樣峰值，那會讓「好的。」這種短句被放大 8 倍、忽大忽小）；
                    # 只在會爆音時往下壓。
                    gain = getattr(config, "TTS_GAIN", 3.5)
                    g = min(gain, 0.95 / peak) if peak > 0 else gain
                    samples = trim_silence(samples * g, out.sample_rate)
                    voice_log(f"合成  {len(text)} 字，耗時 {took:.2f}s，聲音 {len(samples) / out.sample_rate:.2f}s：{text[:20]}")
                    with self._lock:
                        self._in_flight += 1
                    self.audio.emit(samples, out.sample_rate, rnd, text)
            except Exception as e:
                self.failed.emit(f"朗讀失敗：{e}")
            finally:
                with self._lock:
                    self._busy = False


class DownloadWorker(QThread):
    progress = Signal(object, object, str)
    finished_ok = Signal()
    failed = Signal(str)

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.items = items
        self.cancelled = False

    def run(self):
        total = sum(i.size for i in self.items)
        base = 0
        try:
            for item in self.items:
                downloader.fetch(
                    item,
                    lambda n, b=base, i=item: self.progress.emit(b + n, total, i.label),
                    lambda: self.cancelled,
                )
                base += item.size
            self.finished_ok.emit()
        except downloader.Cancelled:
            return
        except Exception as e:
            self.failed.emit(str(e))


def model_label() -> str:
    return config.MODELS[config.MODEL]["label"]
