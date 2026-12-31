"""語音轉文字。這個檔案不依賴 Qt。

兩種引擎，對外介面相同（start／stop／transcribe），由設定「whisper_model」決定：
- "sensevoice"：SenseVoice（sherpa-onnx，在程式裡直接執行）。非自回歸、只計算實際說話的長度，
  R3（Ryzen 3 5400U）上一句約 0.1 秒。輸出簡體字，辨識完轉成台灣繁體並修正喚醒詞的同音字。
- "small"／"base"：whisper.cpp 的 whisper-server。不管句子多短都把聲音補到 30 秒再算，
  R3 上 small 一句約 7 秒（再加上即時字幕排隊會到 11 秒）。
"""
import io
import json
import os
import re
import threading
import time
import urllib.request
import uuid
import wave

import numpy as np

import config
from . import downloader, proc
from .paths import DATA, ENGINE, MODELS, inside, voice_log
from .zh import ensure_traditional, s2tw

SENSEVOICE = "sensevoice"
PAD = 0.3            # SenseVoice 前後補的靜音秒數：一開口就說話的錄音，第一個字常被吃掉（「沒事了」→「事了」）
FAST_ENOUGH = 0.8    # 平均辨識秒數低於這個才做即時字幕


class WhisperEngine:
    """語音辨識（類別名稱沿用 whisper；model 為 "sensevoice" 時改用 SenseVoice）。"""

    def __init__(self, model: str | None = None):
        self.model, _ = downloader.whisper_spec(model)
        self.port = 0
        self.proc = None
        self.recognizer = None
        self.lock = threading.Lock()
        self.avg = None              # 最近幾次辨識的平均秒數
        self.log = DATA / "whisper-server.log"

    @property
    def name(self) -> str:
        return downloader.whisper_spec(self.model)[1].get("name", f"whisper {self.model}")

    @property
    def fast(self) -> bool:
        """夠快才做即時字幕。辨識慢的時候，說話中每秒送一次字幕會讓說完後的正式辨識排隊
        （R3 上 whisper small：關字幕 7.0 秒、開字幕 11.1 秒）。"""
        if self.model == SENSEVOICE:
            return True
        return self.avg is not None and self.avg < FAST_ENOUGH

    def start(self, timeout: float = 120):
        self.model, spec = downloader.whisper_spec(self.model)
        self.avg = None
        if self.model == SENSEVOICE:
            import sherpa_onnx

            threads = max(1, min(4, (os.cpu_count() or 4) // 2))
            with inside(downloader.sensevoice_dir()):
                self.recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                    model="model.int8.onnx", tokens="tokens.txt", num_threads=threads,
                    use_itn=True, language="auto")
            s2tw("暖")               # 先把繁簡對照表解壓好，第一句才不會慢
            return
        self.port = proc.free_port()
        threads = max(1, min(8, (os.cpu_count() or 4) // 2))
        self.proc = proc.spawn(
            [
                str(ENGINE / "whisper" / "whisper-server.exe"),
                "-m",
                spec["file"][1],
                "-l",
                "zh",
                "-t",
                str(threads),
                "-nt",
                "-sns",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
            ],
            self.log,
            cwd=MODELS,
        )
        if not proc.wait_http(f"http://127.0.0.1:{self.port}/", self.proc, timeout):
            proc.stop(self.proc)
            raise RuntimeError("語音辨識啟動失敗：\n" + proc.tail(self.log))

    def stop(self):
        with self.lock:
            self.recognizer = None
        proc.stop(self.proc)
        self.proc = None

    def transcribe(self, wav: bytes, hint: str = "", names: str = "") -> str:
        """送一段 16kHz 單聲道 WAV，回傳繁體中文文字。

        hint：這時候使用者可能會說的指令（例如音樂播放中時的「停止播放、暫停」）。
        放進提示句可以讓短指令辨識得比較準；平常不給，因為會讓人名、歌名比較容易聽錯。
        names：喚醒詞（JOBI 介面的跟續對話中，使用者常會先叫一聲名字；不給的話
        名字常被聽成同音的別的字，實測給了之後 9 次全對、其他句子不受影響）。
        whisper 把這兩個放進提示句；SenseVoice 不能給提示，改成辨識完把名字的同音字換回來。
        """
        t0 = time.perf_counter()
        if self.model == SENSEVOICE:
            text = self._sensevoice(wav, names)
        else:
            text = self._whisper(wav, hint, names)
        took = time.perf_counter() - t0
        self.avg = took if self.avg is None else self.avg * 0.7 + took * 0.3
        voice_log(f"辨識  聲音 {(len(wav) - 44) / 32000:.1f}s，耗時 {took:.2f}s：{text[:20]}")
        if any("一" <= c <= "鿿" for c in text):
            text = text.translate(str.maketrans({",": "，", "?": "？", "!": "！"}))
        return text

    def _sensevoice(self, wav: bytes, names: str) -> str:
        with wave.open(io.BytesIO(wav), "rb") as w:
            rate = w.getframerate()
            audio = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0
        pad = np.zeros(int(PAD * rate), np.float32)
        with self.lock:
            if self.recognizer is None:
                raise RuntimeError("語音辨識還沒準備好")
            stream = self.recognizer.create_stream()
            stream.accept_waveform(rate, np.concatenate([pad, audio, pad]))
            self.recognizer.decode_stream(stream)
            text = stream.result.text
        return fix_names(s2tw(" ".join(text.split())), names)

    def _whisper(self, wav: bytes, hint: str, names: str) -> str:
        boundary = uuid.uuid4().hex
        parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
            + wav
            + b"\r\n"
        ]
        prompt = "以下是繁體中文的句子"
        if names:
            prompt += f"，可能會先叫語音助理的名字「{names}」"
        if hint:
            prompt += f"，可能是對語音助理說的話，例如：{hint}"
        prompt += "。"
        for name, value in (("response_format", "json"), ("temperature", "0.0"), ("prompt", prompt)):
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
            )
        parts.append(f"--{boundary}--\r\n".encode())
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/inference",
            data=b"".join(parts),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            text = json.loads(r.read().decode("utf-8", "replace")).get("text", "")
        return ensure_traditional(" ".join(text.split()))


def fix_names(text: str, names: str) -> str:
    """把跟名字（喚醒詞）同音的字換回名字，例如「害酒幣」→「嗨九嗶」。

    比對不分聲調的拼音。四個字以上的名字容許第一個字聽錯（實測常見），
    其他情況要完全同音才換，避免把一般句子改掉（例如名字「小美同學」不會把「小美同事」改掉）。
    兩個字以下的名字不換：同音的一般用詞太多（例如名字「九嗶」會把「九比一」改掉）。
    """
    words = sorted({w.strip() for w in re.split(r"[、,，\s]+", names or "") if len(w.strip()) >= 3},
                   key=len, reverse=True)
    if not text or not words:
        return text
    from pypinyin import lazy_pinyin

    for word in words:
        target = lazy_pinyin(word)
        n = len(word)
        if len(target) != n or not all("一" <= c <= "鿿" for c in word):
            continue
        sounds = [lazy_pinyin(c)[0] if "一" <= c <= "鿿" else None for c in text]
        out, i = [], 0
        while i < len(text):
            seg = text[i:i + n]
            got = sounds[i:i + n]
            diff = [k for k, (a, b) in enumerate(zip(got, target)) if a != b] if None not in got else None
            if len(seg) == n and seg != word and diff is not None and (not diff or (n >= 4 and diff == [0])):
                out.append(word)
                i += n
            else:
                out.append(text[i])
                i += 1
        text = "".join(out)
    return text
