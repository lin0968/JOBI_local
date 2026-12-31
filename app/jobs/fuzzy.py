"""語音辨識糾錯：把聽錯的同音、近音字換回指令詞，讓規則意圖仍能命中，不必交給模型慢慢想。

只在規則比對失敗、而且句子夠短（像指令）時才用（見 intents.match）。
比對不分聲調的拼音，並把口齒不清、台灣口音常混的音視為相同：
  聲母 zh/ch/z/c、sh/s、n/l/r、f/h；韻母 in/ing、en/eng、an/ang、uo/o。
多音字的每種讀音都算。
  兩個字的詞：每個音都要對上。
  三個字以上的詞：可容許一個音只對上聲母或韻母（「回書畫面」→「回主畫面」）。
  完全不同的音一律不算，避免「打開進音」被改成「打開聲音」。
"""
from functools import lru_cache

MAX_LEN = 14

_INITIALS = ("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h",
             "j", "q", "x", "r", "z", "c", "s", "y", "w")
_FOLD_INITIAL = {"zh": "z", "ch": "z", "c": "z", "sh": "s", "l": "n", "r": "n", "h": "f"}
_FOLD_FINAL = (("ing", "in"), ("eng", "en"), ("ang", "an"), ("uo", "o"))


def _is_han(c: str) -> bool:
    return "一" <= c <= "鿿"


def _fold(syllable: str) -> tuple[str, str]:
    """不分聲調的拼音 → (歸併後的聲母, 歸併後的韻母)。"""
    s = syllable.replace("ü", "v")
    initial, final = "", s
    for i in _INITIALS:
        if s.startswith(i) and len(s) > len(i):
            initial, final = i, s[len(i):]
            break
    initial = _FOLD_INITIAL.get(initial, initial)
    for a, b in _FOLD_FINAL:
        if final.endswith(a):
            final = final[: -len(a)] + b
            break
    return initial, final


@lru_cache(maxsize=4096)
def _char_sounds(char: str) -> frozenset:
    """一個字所有讀音（歸併後）。"""
    from pypinyin import Style, pinyin

    readings = pinyin(char, style=Style.NORMAL, heteronym=True, errors="ignore")
    return frozenset(_fold(r) for r in (readings[0] if readings else []))


@lru_cache(maxsize=None)
def _vocab(words: tuple) -> list[tuple[str, list]]:
    """指令詞與它的讀音（依整個詞判斷多音字），長的在前。只收兩個字以上的純中文詞。"""
    from pypinyin import lazy_pinyin

    out = []
    for w in sorted(set(words), key=len, reverse=True):
        if len(w) < 2 or not all(_is_han(c) for c in w):
            continue
        sounds = lazy_pinyin(w)
        if len(sounds) == len(w):
            out.append((w, [_fold(s) for s in sounds]))
    return out


def _close(target: list, got: list) -> bool:
    exact = [t in g for t, g in zip(target, got)]
    miss = exact.count(False)
    if miss == 0:
        return True
    if miss > 1 or len(target) == 2:
        return False
    k = exact.index(False)
    t = target[k]
    return any(t[0] == g[0] or t[1] == g[1] for g in got[k])


def correct(text: str, words: tuple) -> str:
    """把 text 裡跟指令詞讀音相近的片段換成指令詞。沒有可換的就原樣回傳。"""
    if not text or len(text) > MAX_LEN:
        return text
    vocab = _vocab(words)
    sounds = [_char_sounds(c) if _is_han(c) else None for c in text]
    # 本來就說對的詞要保留：只有「完整包住它、而且同位置字也一樣」的長詞才能蓋過去
    # （例如「智會管家」裡的「管家」是對的，可以被「智慧管家」蓋過）。
    exact = []
    for word, _ in vocab:
        start = text.find(word)
        while start != -1:
            exact.append((start, start + len(word)))
            start = text.find(word, start + 1)

    def keeps_exact(i: int, word: str) -> bool:
        j = i + len(word)
        return all(
            e <= i or s >= j or (i <= s and e <= j and text[s:e] == word[s - i:e - i])
            for s, e in exact
        )

    taken = [False] * len(text)
    spans = []
    for word, target in vocab:
        n = len(word)
        for i in range(len(text) - n + 1):
            got = sounds[i:i + n]
            if text[i:i + n] == word or any(taken[i:i + n]) or None in got or not all(got):
                continue
            if not keeps_exact(i, word):
                continue
            if _close(target, got):
                spans.append((i, n, word))
                taken[i:i + n] = [True] * n
    if not spans:
        return text
    out, pos = [], 0
    for i, n, word in sorted(spans):
        out.append(text[pos:i])
        out.append(word)
        pos = i + n
    out.append(text[pos:])
    return "".join(out)
