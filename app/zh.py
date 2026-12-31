"""繁簡轉換（用 Windows 內建的 LCMapStringEx，不需額外套件）與朗讀前的文字清理。"""
import ctypes
import re

_TRADITIONAL = 67108864
_SIMPLIFIED = 33554432

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.LCMapStringEx.argtypes = [
    ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_int,
    ctypes.c_wchar_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
]
_k32.LCMapStringEx.restype = ctypes.c_int


def _map(text: str, flag: int) -> str:
    if not text:
        return text
    n = _k32.LCMapStringEx("zh-TW", flag, text, len(text), None, 0, None, None, None)
    if n == 0:
        return text
    buf = ctypes.create_unicode_buffer(n)
    if _k32.LCMapStringEx("zh-TW", flag, text, len(text), buf, n, None, None, None) == 0:
        return text
    return buf[:n]


def to_traditional(text: str) -> str:
    return _map(text, _TRADITIONAL)


def to_simplified(text: str) -> str:
    return _map(text, _SIMPLIFIED)


def _in_big5(char: str) -> bool:
    try:
        char.encode("cp950")
        return True
    except UnicodeEncodeError:
        return False


def ensure_traditional(text: str) -> str:
    """只把純簡體字（Big5 沒有的字）轉成繁體，本來就是繁體的字（例如「台」）不動。"""
    try:
        text.encode("cp950")
        return text
    except UnicodeEncodeError:
        return "".join(c if _in_big5(c) else to_traditional(c) for c in text)


_S2TW = None


def _s2tw_table():
    global _S2TW
    if _S2TW is None:
        import base64
        import zlib

        from .s2tw_data import DATA
        text = zlib.decompress(base64.b85decode(DATA)).decode("utf-8")
        table = dict(line.split("\t", 1) for line in text.split("\n"))
        _S2TW = table, max(map(len, table))
    return _S2TW


def s2tw(text: str) -> str:
    """簡體轉繁體（台灣字形），以詞為單位、最長的詞優先（OpenCC 的做法）。

    給 SenseVoice 的辨識結果用：它輸出簡體字，逐字轉換會出錯或轉不到，
    例如「头发」→「頭發」、「起牀」（鬧鐘指令就比對不到）、「什么」「准不准」原樣留著。
    合成語音 447 句實測：逐字補轉時指令判斷 140/198，改用這個 181/198。
    """
    if not text:
        return text
    table, longest = _s2tw_table()
    out, i, n = [], 0, len(text)
    while i < n:
        for size in range(min(longest, n - i), 0, -1):
            hit = table.get(text[i:i + size])
            if hit is not None:
                out.append(hit)
                i += size
                break
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


_SENTENCE_END = re.compile(r"[。！？!?；;\n]+|\.(?=\s)")
_NOT_SPEAKABLE = re.compile(r"[*_#`>|~\[\]{}<>\\^=]+|[\U0001F000-\U0001FAFF☀-➿️]")


_CLAUSE_END = re.compile(r"[，、：]|[,:](?!\d)")


def _chars(text: str) -> int:
    """可以唸出來的字數（不算標點與空白）。"""
    return len(re.sub(r"[\W_]+", "", text))


def split_sentences(buffer: str, first: bool = False) -> tuple[list[str], str]:
    """把已收到的文字切成要朗讀的段落，回傳 (段落清單, 還沒講完的尾巴)。

    - 只在句號類標點切；太短的句子（例如「好。」）留在尾巴，跟下一句一起唸，避免一個字一段造成停頓。
    - first=True（這次回覆還沒唸過任何一段）時，沒有完整句子也可以在逗號切出夠長的第一段，讓聲音早點出來。
    """
    import config

    min_chars = getattr(config, "TTS_MIN_CHARS", 1)
    first_chars = getattr(config, "TTS_FIRST_CHARS", 12)
    out, start = [], 0
    for m in _SENTENCE_END.finditer(buffer):
        s = buffer[start:m.end()].strip()
        if not s:
            start = m.end()
        elif _chars(s) >= min_chars:
            out.append(s)
            start = m.end()
    if first and not out:
        for m in _CLAUSE_END.finditer(buffer, start):
            s = buffer[start:m.end()].strip()
            if _chars(s) >= first_chars:
                out.append(s)
                start = m.end()
                break
    return out, buffer[start:]


def speakable(text: str) -> str:
    """去掉 Markdown 符號與表情符號，只留可以唸的字。"""
    return re.sub(r"\s+", " ", _NOT_SPEAKABLE.sub(" ", text)).strip()
