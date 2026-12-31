"""錄音（按住說話）與播放（朗讀），都走 QtMultimedia。"""
import io
import time
import wave
from collections import deque

import numpy as np
from PySide6.QtCore import QBuffer, QIODevice, QObject, QTimer, Signal
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QAudioSource

from .paths import voice_log

RATE = 16000

_DTYPES = {
    QAudioFormat.SampleFormat.UInt8: (np.uint8, lambda a: (a.astype(np.float32) - 128) / 128),
    QAudioFormat.SampleFormat.Int16: (np.int16, lambda a: a.astype(np.float32) / 32768),
    QAudioFormat.SampleFormat.Int32: (np.int32, lambda a: a.astype(np.float32) / 2147483648),
    QAudioFormat.SampleFormat.Float: (np.float32, lambda a: a),
}


def _format(rate: int, channels: int = 1, sample=QAudioFormat.SampleFormat.Int16) -> QAudioFormat:
    f = QAudioFormat()
    f.setSampleRate(rate)
    f.setChannelCount(channels)
    f.setSampleFormat(sample)
    return f


def _resample(mono: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or len(mono) == 0:
        return mono
    if src % dst == 0:
        k = src // dst
        n = len(mono) // k * k
        return mono[:n].reshape(-1, k).mean(axis=1)
    x = np.linspace(0, len(mono) - 1, int(len(mono) * dst / src))
    return np.interp(x, np.arange(len(mono)), mono).astype(np.float32)


def to_wav(mono: np.ndarray, rate: int = RATE) -> bytes:
    """float32 單聲道 → 16-bit WAV 位元組。"""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(mono, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


class Recorder(QObject):
    """start() 開始錄，stop() 回傳 16kHz 單聲道 float32 陣列。"""
    level = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.source = None
        self.chunks = []

    def start(self, device) -> bool:
        self.stop()
        fmt = _format(RATE)
        if not device.isFormatSupported(fmt):
            fmt = device.preferredFormat()
        if fmt.sampleFormat() not in _DTYPES:
            return False
        self.fmt = fmt
        self.chunks = []
        self.source = QAudioSource(device, fmt, self)
        self.io = self.source.start()
        if self.io is None:
            self.source = None
            return False
        self.io.readyRead.connect(self._read)
        return True

    def _read(self):
        data = self.io.readAll().data()
        if data:
            self.chunks.append(data)
            dtype, norm = _DTYPES[self.fmt.sampleFormat()]
            size = np.dtype(dtype).itemsize
            samples = norm(np.frombuffer(data[: len(data) // size * size], dtype=dtype))
            if len(samples):
                self.level.emit(float(np.sqrt(np.mean(samples * samples))))

    def stop(self) -> np.ndarray:
        if self.source is None:
            return np.zeros(0, np.float32)
        self._read()
        self.source.stop()
        self.source.deleteLater()
        self.source = None
        dtype, norm = _DTYPES[self.fmt.sampleFormat()]
        raw = b"".join(self.chunks)
        ch = self.fmt.channelCount()
        frame = np.dtype(dtype).itemsize * ch
        a = norm(np.frombuffer(raw[: len(raw) // frame * frame], dtype=dtype)).reshape(-1, ch).mean(axis=1)
        return _resample(a, self.fmt.sampleRate(), RATE).astype(np.float32)


class _Resampler:
    """串流用的降頻：每段聲音接著上一段算，段與段之間不會出現接縫。"""

    def __init__(self, src: int, dst: int):
        self.step = src / dst
        self.buf = np.zeros(0, np.float32)
        self.pos = 0.0

    def __call__(self, x: np.ndarray) -> np.ndarray:
        if self.step == 1:
            return x
        buf = np.concatenate([self.buf, x])
        if self.step.is_integer():
            k = int(self.step)
            n = len(buf) // k * k
            self.buf = buf[n:]
            return buf[:n].reshape(-1, k).mean(axis=1).astype(np.float32)
        if len(buf) < 2:
            self.buf = buf
            return np.zeros(0, np.float32)
        count = int((len(buf) - 1 - self.pos) // self.step) + 1
        idx = self.pos + np.arange(count) * self.step
        out = np.interp(idx, np.arange(len(buf)), buf).astype(np.float32)
        keep = int(idx[-1])
        self.pos = idx[-1] + self.step - keep
        self.buf = buf[keep:]
        return out


class MicStream(QObject):
    """持續收音（喚醒詞用）：約每 0.1 秒發出一段 16kHz 單聲道 float32 陣列。"""
    samples = Signal(object)
    CHUNK = RATE // 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.source = None
        self.device_name = ""

    @property
    def active(self) -> bool:
        return self.source is not None

    def start(self, device) -> bool:
        self.stop()
        fmt = _format(RATE)
        if not device.isFormatSupported(fmt):
            fmt = device.preferredFormat()
        if fmt.sampleFormat() not in _DTYPES:
            return False
        self.fmt = fmt
        self.dtype, self.norm = _DTYPES[fmt.sampleFormat()]
        self.frame = np.dtype(self.dtype).itemsize * fmt.channelCount()
        self.rest = b""
        self.pending, self.pending_len = [], 0
        self.resample = _Resampler(fmt.sampleRate(), RATE)
        self.source = QAudioSource(device, fmt, self)
        self.source.setBufferSize(fmt.bytesForDuration(200000))
        self.io = self.source.start()
        if self.io is None:
            self.source = None
            return False
        self.io.readyRead.connect(self._read)
        self.device_name = device.description()
        return True

    def _read(self):
        data = self.rest + self.io.readAll().data()
        n = len(data) // self.frame * self.frame
        self.rest = data[n:]
        if n:
            ch = self.fmt.channelCount()
            mono = self.norm(np.frombuffer(data[:n], dtype=self.dtype)).reshape(-1, ch).mean(axis=1)
            out = self.resample(mono.astype(np.float32))
            self.pending.append(out)
            self.pending_len += len(out)
            if self.pending_len >= self.CHUNK:
                self.samples.emit(np.concatenate(self.pending))
                self.pending, self.pending_len = [], 0

    def stop(self):
        if self.source is not None:
            self.source.stop()
            self.source.deleteLater()
            self.source = None
            self.device_name = ""


def trim_silence(mono: np.ndarray, rate: int, head: float = 0.03, tail: float = 0.12,
                 threshold: float = 0.01) -> np.ndarray:
    """修掉朗讀聲音頭尾的靜音，頭留 head 秒、尾留 tail 秒（句子之間自然停頓，但不拖）。"""
    loud = np.flatnonzero(np.abs(mono) > threshold)
    if len(loud) == 0:
        return mono
    start = max(0, loud[0] - int(head * rate))
    end = min(len(mono), loud[-1] + 1 + int(tail * rate))
    return mono[start:end]


class Player(QObject):
    """依序播放多段聲音。每段開始播時發出 started(tag)，全部播完時發出 idle。

    所有段落寫進同一條持續開著的音訊串流（QAudioSink push 模式），段落之間不再停掉、重開輸出裝置，
    避免每句之間多出裝置清空與重啟的空白。只有格式（取樣率、聲道）改變時才在前一段播完後重開。
    """
    idle = Signal()
    started = Signal(object)

    TICK_MS = 15          # 多久補一次資料
    BUFFER_SECONDS = 0.3  # 裝置緩衝：UI 執行緒偶爾忙一下也不會斷音
    STALL_SECONDS = 0.4   # 裝置閒置且進度停住這麼久，就當作播完（保險用）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.device = None
        self.queue = deque()      # (pcm bytes, QAudioFormat, tag)
        self.sink = None
        self.io = None
        self.gain = 1.0
        self.active = False
        self.pending = b""        # 目前這段還沒寫進串流的部分
        self.marks = deque()      # (起始 frame, tag, 秒數)：還沒發出 started 的段落
        self.written = 0          # 這條串流已寫入的 frame 數
        self.last_processed, self.last_change = -1, 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(self.TICK_MS)
        self.timer.timeout.connect(self._pump)

    def set_device(self, device):
        self.stop()
        self._close()
        self.device = device

    @property
    def playing(self) -> bool:
        return self.active

    def play(self, mono: np.ndarray, rate: int, tag=None):
        """排入一段 float32 單聲道聲音。tag 會在這段開始播時隨 started 發出（例如這句話的文字）。"""
        if self.device is None:
            return
        if self.gain != 1.0:
            mono = mono * self.gain
        fmt = _format(rate)
        if not self.device.isFormatSupported(fmt):
            pref = self.device.preferredFormat()
            mono = _resample(mono, rate, pref.sampleRate())
            fmt = _format(pref.sampleRate(), pref.channelCount())
        pcm = (np.clip(mono, -1, 1) * 32767).astype("<i2")
        if fmt.channelCount() > 1:
            pcm = np.repeat(pcm[:, None], fmt.channelCount(), axis=1)
        self.queue.append((pcm.tobytes(), fmt, tag))
        if not self.active:
            self.active = True
            self.timer.start()
        self._pump()

    def _frame_bytes(self) -> int:
        return 2 * self.sink.format().channelCount()

    def _processed(self) -> int:
        """裝置已經吃掉的 frame 數。"""
        return int(self.sink.processedUSecs() * self.sink.format().sampleRate() / 1_000_000)

    def _drained(self) -> bool:
        if self.io is None:
            return True
        processed = self._processed()
        if processed >= self.written:
            return True
        now = time.monotonic()
        if processed != self.last_processed:
            self.last_processed, self.last_change = processed, now
            return False
        return self.sink.state() == QAudio.State.IdleState and now - self.last_change > self.STALL_SECONDS

    def _open(self, fmt: QAudioFormat):
        self._close()
        self.sink = QAudioSink(self.device, fmt, self)
        self.sink.setBufferSize(int(fmt.sampleRate() * 2 * fmt.channelCount() * self.BUFFER_SECONDS))
        self.io = self.sink.start()
        self.written = 0
        self.last_processed, self.last_change = -1, time.monotonic()

    def _close(self):
        if self.sink is not None:
            self.sink.stop()
            self.sink.deleteLater()
        self.sink = self.io = None

    def _pump(self):
        if not self.active:
            return
        while True:
            if not self.pending:
                if not self.queue:
                    break
                pcm, fmt, tag = self.queue[0]
                if self.io is None or self.sink.format() != fmt:
                    if not self._drained():
                        break                       # 格式不同：等前面的播完再換
                    self._open(fmt)
                    if self.io is None:             # 開不了裝置：丟掉這段
                        self.queue.popleft()
                        continue
                self.queue.popleft()
                fb = self._frame_bytes()
                self.marks.append((self.written, tag, len(pcm) / fb / fmt.sampleRate()))
                self.pending = pcm
            free = self.sink.bytesFree()
            fb = self._frame_bytes()
            n = min(free, len(self.pending)) // fb * fb
            if n <= 0:
                break
            wrote = self.io.write(self.pending[:n])
            if wrote <= 0:
                break
            wrote -= wrote % fb
            self.pending = self.pending[wrote:]
            self.written += wrote // fb
        if self.sink is not None:
            processed = self._processed()
            while self.marks and self.marks[0][0] <= processed:
                start, tag, seconds = self.marks.popleft()
                behind = (processed - start) / self.sink.format().sampleRate()
                if tag is not None:
                    voice_log(f"播放  開始 {seconds:.2f}s 段落（落後 {behind * 1000:.0f}ms）：{str(tag)[:20]}")
                self.started.emit(tag)
        if not self.queue and not self.pending and not self.marks and self._drained():
            self.active = False
            self.timer.stop()
            self.idle.emit()

    def stop(self):
        self.queue.clear()
        self.marks.clear()
        self.pending = b""
        self.timer.stop()
        if self.active:
            self._close()            # 中途打斷：立刻停掉，丟掉裝置裡還沒播的聲音
        self.active = False
