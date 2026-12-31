"""腳本意圖：常見的固定說法直接用規則解析，不經模型（4B 解析時間、數字、設備容易出錯，而且慢）。

match(text, ctx) 回傳 Intent 或 None；None 代表交給模型（工具路由或一般聊天）。
順序：畫面情境（確認中、失敗中、響鈴中）→ 介面操作 → 家電 → 鬧鐘提醒 → 天氣 → 報告／會議紀錄 → 換頁。
"""
import re
from dataclasses import dataclass, field

from . import fuzzy, timeparse
from .weather import DAYS, find_city

PAGES = {
    "monitor": ["雲監視器", "監視器", "監控畫面", "監控", "攝影機", "鏡頭", "監視畫面"],
    # 應碟／音碟：SenseVoice 對台灣用語「硬碟」不熟，合成語音測試時每次都聽成這兩個
    "drive": ["雲端硬碟", "雲端應碟", "雲端音碟", "雲端", "硬碟", "相簿", "照片", "相片"],
    "docs": ["文書處理", "文書", "文件"],
    "butler": ["智慧管家", "管家", "智慧家庭", "家電控制", "控制家電", "家電頁"],
    "home": ["主畫面", "首頁", "主選單", "主頁", "主頁面"],   # 同音、近音誤聽由 fuzzy.correct 處理
    "standby": ["待機畫面", "待機", "休眠"],
}
PAGE_NAMES = {
    "monitor": "雲監視器", "drive": "雲端硬碟", "docs": "文書處理", "butler": "智慧管家",
    "home": "主畫面", "standby": "待機畫面",
}
DEVICES = {"冷氣機": "ac", "冷氣": "ac", "空調": "ac", "電燈": "light", "燈光": "light", "燈": "light", "電視": "tv",
           "電風扇": "fan", "風扇": "fan", "除濕機": "dehumidifier", "空氣清淨機": "purifier", "清淨機": "purifier"}
ROOMS = {"客廳": "客廳", "臥室": "臥室", "主臥": "臥室", "房間": "臥室", "睡房": "臥室", "書房": "書房", "廚房": "廚房"}
MODES = {"冷房": "cool", "冷氣模式": "cool", "除濕": "dry", "送風": "fan", "暖氣": "heat", "暖房": "heat", "自動模式": "auto"}
N = timeparse.NUM

WAKE = re.compile(r"^(?:嘿|黑|哈囉|嗨|喂|hey)?[，,\s]*(?:九嗶|jobi)[，,。！!\s]*", re.I)
CALL = re.compile(r"^(?:嘿|黑|哈囉|嗨|喂)[，,。！!\s]*")
PUNCT = re.compile(r"[，,。．.！!？?、～~…\s「」『』\"']+")
POLITE_HEAD = re.compile(r"^(?:請你|請|麻煩你|麻煩|可以幫我|能不能幫我|可不可以幫我|你可以幫我|幫我|替我|給我|那就|那|好(?=..)|嗯(?=..))+")
POLITE_TAIL = re.compile(r"(?:好嗎|好不好|可以嗎|行嗎|吧|喔|哦|啦|呢|唷|謝謝|謝啦)+$")


@dataclass
class Intent:
    kind: str
    args: dict = field(default_factory=dict)


@dataclass
class Context:
    awaiting: str | None = None
    task_running: bool = False
    last_device: tuple | None = None
    default_city: str = "高雄"
    now: object = None


def clean(text: str) -> str:
    """去掉喚醒詞、標點與客套話，留下核心指令。"""
    text = WAKE.sub("", text.strip())
    text = PUNCT.sub("", text)
    for _ in range(2):
        text = POLITE_HEAD.sub("", text)
        text = POLITE_TAIL.sub("", text)
    return text


def _has(text: str, words) -> bool:
    return any(w in text for w in words)


YES = re.compile(r"^(確認|確定|好的?|好啊|對|是的?|沒錯|可以|執行|沒問題|ok|嗯|要)", re.I)
NO = re.compile(r"^(取消|不要|不用|算了|不|否|先不要|等一下|別)")
RETRY = re.compile(r"(再試|重試|重新嘗試|重新試|再一次|再來一次|好的?$|好啊|要)")
STOP_RING = re.compile(r"(關掉|關閉|停止|停|知道了|起來了|起床了|好了|好的?$|閉嘴|別響)")
SNOOZE = re.compile(r"(貪睡|再睡|晚點再叫|等一下再叫|五分鐘後再叫|再五分鐘)")


_YES = r"(?:確認|確定|執行|沒錯|沒問題|可以|好的?|對|是的?|嗯|要|ok)"
_ALL = r"(?:全部|所有)?的?(?:家電|電器|鬧鐘和提醒|鬧鐘|提醒|工作)?"
_END = r"(?:吧|啊|喔|哦|啦|呀)*"
ANSWER_YES = re.compile(rf"{_YES}+(?:(?:全部|全都|都)?(?:關閉|關掉|關){_ALL})?{_END}", re.I)
ANSWER_NO = re.compile(
    r"(?:嗯|那)?(?:先不要|不要|不用|不是|不對|不行|不可以|不好|不|否|算了|取消|別|先等一下|等一下)+"
    rf"(?:(?:關閉|關掉|關|取消){_ALL})?了?{_END}"
)
ANSWER_CANCEL = re.compile(rf"{_YES}+取消{_ALL}{_END}", re.I)


def answer(text: str, question: str = "") -> str | None:
    """反問「確定要…嗎？」之後，沒喊喚醒詞說的話是不是回答："confirm"、"cancel" 或 None（不是回答）。

    這時旁邊的人聲、電視、喇叭的回音都會聽到，所以整句都要是回答才算；
    YES／NO 只看開頭，會把「確定嗎」「要不要吃飯」也當成確定。
    """
    text = PUNCT.sub("", WAKE.sub("", text.strip()))
    if ANSWER_CANCEL.fullmatch(text):     # 「確定取消」：問的就是要不要取消時代表同意，否則是不要做
        return "confirm" if "取消" in question else "cancel"
    if ANSWER_NO.fullmatch(text):
        return "cancel"
    if ANSWER_YES.fullmatch(text):
        return "confirm"
    return None


def _context(core: str, ctx: Context) -> Intent | None:
    if ctx.awaiting == "ring":
        if SNOOZE.search(core):
            return Intent("snooze")
        if STOP_RING.search(core):
            return Intent("stop_ring")
    short = len(core) <= 6
    if ctx.awaiting == "confirm" and short:
        if NO.match(core):
            return Intent("cancel")
        if YES.match(core):
            return Intent("confirm")
    if ctx.awaiting == "error" and short:
        if NO.match(core):
            return Intent("cancel")
        if RETRY.search(core):
            return Intent("retry")
    return None


def _interface(core: str, ctx: Context) -> Intent | None:
    if re.fullmatch(r"(沒事[了咯囉啦]?|沒有了|不用了|結束(對話)?|好了|謝謝你?|掰掰|再見|拜拜|就這樣)", core):
        return Intent("end")
    if re.fullmatch(r"(安靜|安靜一點|停止說話|停一下|別說了|不要說了|閉嘴|先停|停)", core):
        return Intent("stop_speaking")
    if re.search(r"(打開|開啟|進入|開)設定", core):
        return Intent("settings", {"open": True})
    if re.search(r"(關閉|關掉|離開)設定", core):
        return Intent("settings", {"open": False})
    if re.search(r"(取消靜音|恢復聲音|打開聲音)", core):
        return Intent("volume", {"dir": "unmute"})
    if re.search(r"靜音", core):
        return Intent("volume", {"dir": "mute"})
    if re.search(r"(大聲|音量(調|開|加)?大|聲音(調|開)?大|音量(調|加)?高|調大聲|聽不(太)?清楚)", core):
        return Intent("volume", {"dir": "up"})
    if re.search(r"(小聲|音量(調|關)?小|聲音(調|關)?小|音量(調)?低|調小聲|太吵)", core):
        return Intent("volume", {"dir": "down"})
    if re.fullmatch(r"(返回|上一頁|回上一頁|退出|離開|回去|上一層)", core):
        return Intent("back")
    if ctx.task_running and re.search(r"(做到哪|進度|還要多久|完成了沒|好了沒|做好了沒|多久會好|好了嗎|完成了嗎|寫好了嗎)", core):
        return Intent("progress")
    if ctx.task_running and re.fullmatch(r"(取消|停止|中止)(報告|研究報告|工作|任務)?(製作)?", core):
        return Intent("cancel_task")
    return None


SET_TEMP = re.compile(rf"(?:調到|調成|調為|設定成|設定為|設定到|設成|設為|設定|開到|調|設|開)\s*(?P<n>{N})\s*度")
TEMP_ONLY = re.compile(rf"^(?P<n>{N})\s*度$")
UP = re.compile(rf"(?:調高|升高|提高|增加|加|升|往上調|再高)\s*(?P<n>{N})?\s*度?")
DOWN = re.compile(rf"(?:調低|降低|降|減|減少|往下調|再低)\s*(?P<n>{N})?\s*度?")
ALL_OFF = re.compile(r"(關閉|關掉|關上|關)(家裡)?(所有|全部)的?(家電|電器|設備|電源)|(所有|全部)(的)?(家電|電器|設備)(都)?(關閉|關掉|關)|全部關掉")
ON = re.compile(r"(打開|開啟|啟動|開一下|開)")
OFF = re.compile(r"(關掉|關閉|關上|關一下|熄掉|熄了|熄滅|熄|關)")


def _device(core: str, ctx: Context) -> Intent | None:
    if ALL_OFF.search(core):
        return Intent("all_off")
    kind = next((k for w, k in DEVICES.items() if w in core), None)
    room = next((r for w, r in ROOMS.items() if w in core), None)
    temp_words = "度" in core or bool(re.search(r"(冷一點|涼一點|熱一點|暖一點|太冷|太熱)", core))
    if kind is None:
        if not temp_words or not ctx.last_device or ctx.last_device[0] != "ac":
            return None
        kind, room = "ac", room or ctx.last_device[1]
    args = {"kind": kind, "room": room}
    m = SET_TEMP.search(core) or TEMP_ONLY.search(core)
    if m and kind == "ac":
        value = timeparse.number(m.group("n"))
        return Intent("device", {**args, "action": "set", "value": value}) if value is not None else None
    if kind == "ac" and re.search(r"(冷一點|涼一點|太熱)", core):
        return Intent("device", {**args, "action": "down", "value": 1})
    if kind == "ac" and re.search(r"(熱一點|暖一點|太冷)", core):
        return Intent("device", {**args, "action": "up", "value": 1})
    for pattern, action in ((UP, "up"), (DOWN, "down")):
        m = pattern.search(core)
        if m and kind == "ac" and ("度" in core or "溫度" in core or m.group("n")):
            value = timeparse.number(m.group("n")) if m.group("n") else 1
            return Intent("device", {**args, "action": action, "value": value or 1})
    if kind == "ac":
        mode = next((v for w, v in MODES.items() if w in core), None)
        if mode:
            return Intent("device", {**args, "action": "mode", "value": mode})
        fan = ("high" if re.search(r"(強風|風量(調)?(大|強))", core) else
               "low" if re.search(r"(弱風|風量(調)?(小|弱))", core) else
               "auto" if re.search(r"(自動風|風量自動)", core) else None)
        if fan:
            return Intent("device", {**args, "action": "fan", "value": fan})
    if re.search(r"(狀態|幾度|開著嗎|關了嗎|有沒有開|有沒有關|開了沒|關了沒|是開|是關)", core):
        return Intent("device_status", args)
    off = OFF.search(core)
    on = ON.search(core)
    if off and (not on or off.start() <= on.start()):
        return Intent("device", {**args, "action": "off"})
    if on:
        return Intent("device", {**args, "action": "on"})
    return None


ALARM_WORDS = ("鬧鐘", "叫我", "叫醒", "鬧鈴", "提醒", "跟我說一聲", "到時候跟我說", "到時候告訴我", "通知我")
TELL_ME = re.compile(r"(到時候)?(跟我說一聲|跟我說|告訴我一聲|告訴我|通知我)")
TIME_BITS = re.compile(
    r"(大後天|後天|明天|明日|明早|明晚|今天|今晚|今早|下個?(?:星期|禮拜|週|周)[一二三四五六日天]|(?:星期|禮拜|週|周)[一二三四五六日天]|凌晨|清晨|早上|上午|中午|下午|傍晚|晚上|半夜|夜裡|\d{1,2}[:：]\d{2}|"
    rf"{N}\s*(?:點鐘|點|時)(?:半|一刻|三刻|{N}分?)?|(?:{N}"
    r"|半)\s*個?\s*半?\s*(?:小時|鐘頭|分鐘|分)\s*(?:之後|以後|後)?)"
)


def _alarm(core: str, ctx: Context) -> Intent | None:
    if re.search(r"(取消|刪除|刪掉|關掉|清除)(所有|全部)?的?(鬧鐘|提醒)", core):
        return Intent("alarm_cancel")
    if re.search(r"(有哪些|有什麼|有幾個|查看|看一下|列出)(鬧鐘|提醒)|(鬧鐘|提醒)(有哪些|設了什麼|是幾點)", core):
        return Intent("alarm_list")
    if not _has(core, ALARM_WORDS):
        return None
    when = timeparse.parse(core, ctx.now)
    if when is None:
        return Intent("alarm_need_time") if re.search(r"(設定?|定個?|叫我|叫醒|提醒我|幫我|響)", core) else None
    kind = "reminder" if "提醒" in core or TELL_ME.search(core) else "alarm"
    label = ""
    m = re.search(r"提醒(?:我|一下)?(.*)", core)
    if m:
        label = TIME_BITS.sub("", m.group(1))
        label = re.sub(r"^(要|去|該|記得)", "", label).strip()
    elif TELL_ME.search(core):
        label = TIME_BITS.sub("", TELL_ME.sub("", core))
        label = re.sub(r"(等等|等一下|待會|等會兒?|晚點)", "", label)
        label = re.sub(r"^(我)?(要|得|該|會)", "", label).strip()
    elif "起床" in core:
        label = "起床"
    if kind == "reminder" and not label:
        label = "提醒"
    return Intent("alarm", {"at": when.at, "label": label, "kind": kind, "relative": when.relative})


WEATHER = re.compile(
    r"(天氣|氣溫|會不會(很|太)?(下雨|熱|冷)|會下雨嗎|下不下雨|在下雨|降雨|要不要帶(傘|外套)|帶傘|冷不冷|熱不熱|幾度(?!.*冷氣))"
)
WEATHER_TALK = re.compile(r"(準不準|為什麼|為何|是什麼|怎麼看|怎麼預測|原理|預報員|形成)")
NOT_PLACE = ("今天", "明天", "後天", "大後天", "現在", "外面", "外頭", "這裡", "我們這", "這邊", "那邊",
             "的", "會", "看", "查", "我想知道", "想知道", "請問", "去", "在", "要不要帶", "帶")


MUSIC_TALK = re.compile(r"(誰唱|是什麼|什麼是|什麼意思|怎麼用|如何|為什麼|為何|推薦|介紹|哪首|哪裡|好聽嗎|會唱嗎|自己唱|投影片|簡報)")
MUSIC_STOP = re.compile(
    r"(?:把|將)?(?:音樂|歌|歌曲|youtube)(?:關掉|關閉|停止|停掉|關了|關)|"
    r"(?:停止|停掉|關掉|關閉|別放|不要放|不要播)(?:音樂|歌|歌曲|播放|撥放|youtube)了?",
    re.I,
)
MUSIC_PAUSE = re.compile(
    r"(?:把|將)?(?:音樂|歌|歌曲|youtube)?(?:先)?暫停(?:一下|播放|撥放|音樂|吧)?|暫停(?:播放|撥放|音樂|歌曲|一下)",
    re.I,
)
MUSIC_RESUME = re.compile(r"(?:繼續|接著)(?:播放|撥放|放|聽)(?:音樂|歌曲|吧)?|繼續音樂", re.I)
MUSIC_PLAY = re.compile(
    r"^(?:(?:請你?|麻煩你?|可以幫我|能不能幫我|可不可以幫我|你可以幫我|幫我|替我|給我|我想|我要|再)\s*)*"
    r"(?:(?:打開|開啟|開|用)\s*youtube\s*(?:來|去)?\s*)?"
    r"(?:播放|撥放|放一?首|放點|放個|放些|播一?首|播個|來一?首|來點|想聽|聽一?下|聽首)\s*(.+)$",
    re.I,
)


def _music(core: str, raw: str) -> Intent | None:
    if MUSIC_TALK.search(core) or re.search(r"[？?]$", raw.strip()):
        return None
    if MUSIC_STOP.fullmatch(core):
        return Intent("music", {"mode": "stop", "query": ""})
    if MUSIC_PAUSE.fullmatch(core):
        return Intent("music", {"mode": "pause", "query": ""})
    if MUSIC_RESUME.fullmatch(core):
        return Intent("music", {"mode": "resume", "query": ""})
    text = WAKE.sub("", raw.strip())
    text = re.sub(r"[，,。．.！!？?、～~…「」『』\"']+", " ", text).strip()
    m = MUSIC_PLAY.match(text)
    if not m:
        return None
    query = m.group(1).strip()
    if any(w in query for w in ("投影片", "簡報", "清單", "怎麼", "如何", "什麼")):
        return None
    query = re.sub(r"\s*(?:的歌|這首歌|一下|給我|好嗎|好不好|吧|喔|哦|啦|呢|謝謝)+$", "", query).strip()
    query = re.sub(r"^youtube\s*", "", query, flags=re.I).strip()
    query = re.sub(r"([^\s])的([^\s])", r"\1 \2", query)
    query = re.sub(r"\s+", " ", query).strip()
    if not query or query in ("歌", "歌曲", "音樂", "一首歌", "音樂來聽"):
        query = "流行音樂"
    return Intent("music", {"mode": "song", "query": query})


def _weather(core: str, ctx: Context) -> Intent | None:
    if not WEATHER.search(core) or _has(core, DEVICES) or WEATHER_TALK.search(core):
        return None
    day = 0
    for word, d in sorted(DAYS.items(), key=lambda kv: -len(kv[0])):
        if word in core:
            day = d
            break
    if "明早" in core or "明晚" in core:
        day = 1
    place = find_city(core)
    if not place:
        m = re.match(
            r"^(?:查一?下|查查|看一?下|告訴我|說一下)?(?P<p>.+?)(?:今天|明天|後天|大後天)?的?(?:天氣|氣溫|會不會|下不下|在下雨|降雨|冷不冷|熱不熱|幾度|要不要帶)",
            core,
        )
        cand = m.group("p") if m else ""
        for w in NOT_PLACE:
            cand = cand.replace(w, "")
        place = cand if 2 <= len(cand) <= 8 else None
    return Intent("weather", {"place": place or ctx.default_city, "day": day})


def _documents(core: str) -> Intent | None:
    if re.search(r"(打開|開啟|看一下|看看|給我看)(剛剛|剛才|那份|上一份)?的?(研究)?報告", core):
        return Intent("report_open")
    if re.search(r"(整理|做|寫|彙整|摘要|產生)(一下)?(一份)?的?(會議紀錄|會議記錄|會議重點|會議摘要)", core):
        return Intent("minutes")

    if re.search(r"(做|寫|製作|撰寫|產生|準備|整理).*報告", core) and not re.search(r"(嗎|呢|沒|了沒|技巧|方法|怎麼|如何)", core):
        if re.fullmatch(r"(做|寫|製作|撰寫|產生|準備)(一下)?(一|兩)?(份|篇|個)?(研究|分析)?報告(給我)?", core):
            return Intent("report_need_topic")
        m = (re.search(r"(?:關於|有關)(?P<t>[^，,。的]{2,20})的?(?:研究|分析)?報告", core)
             or re.search(r"^(?:做|寫|製作|撰寫|準備)(?:一|兩)?(?:份|篇|個)(?P<t>[^，,。]{2,20}?)的(?:研究|分析)?報告(?:給我)?$", core))
        if m:
            return Intent("report", {"topic": m.group("t").strip()})
    return None


NAV_VERB = r"(?:打開|開啟|進入|切到|切換到|切換|去|到|回到|回|揮|恢|顯示|看看|看一下|看|開|找)"   # 揮／恢：SenseVoice 把「回」聽成同音字


def _navigate(core: str) -> Intent | None:
    if re.search(r"看(看|一下)?(客廳|家裡|門口|臥室|房間|廚房|寶寶|小孩|狗|貓|監視)", core):
        return Intent("nav", {"page": "monitor"})
    if re.search(r"(找|搜尋|看)(一下)?(照片|相片|相簿)", core):
        return Intent("nav", {"page": "drive"})
    if re.search(r"(寫|打)(一份)?(文件|信)|打字", core) and "報告" not in core:
        return Intent("nav", {"page": "docs"})
    for page, words in PAGES.items():
        for w in words:
            if (core == w or re.fullmatch(rf"{NAV_VERB}{w}(?:畫面|頁面|頁|功能)?", core)
                    or re.fullmatch(rf"{w}(?:畫面|頁面|頁)", core)):
                return Intent("nav", {"page": page})
    return None


# 語音辨識聽錯時，拿來比對讀音、糾正回來的指令詞（見 fuzzy.py）。新增規則用到的關鍵詞請一併加進來。
FUZZY_WORDS = tuple(
    [w for words in PAGES.values() for w in words] + list(PAGE_NAMES.values())
    + list(DEVICES) + list(ROOMS) + list(MODES) + list(ALARM_WORDS)
    + [
        # 介面
        "設定", "靜音", "取消靜音", "恢復聲音", "打開聲音", "音量", "大聲", "小聲", "聽不清楚", "太吵",
        "返回", "上一頁", "回上一頁", "上一層", "退出", "安靜", "停止說話", "閉嘴", "掰掰", "再見", "結束對話",
        "進度", "還要多久",
        # 換頁與開關
        "打開", "開啟", "進入", "切換", "切換到", "回到", "顯示", "關掉", "關閉", "啟動",
        # 家電
        "溫度", "調高", "調低", "冷一點", "熱一點", "強風", "弱風", "風量", "所有家電", "全部關掉",
        # 鬧鐘、天氣、音樂、報告
        "鬧鐘", "提醒我", "起床", "天氣", "氣溫", "下雨", "帶傘",
        "播放", "暫停", "繼續播放", "音樂",
        "報告", "研究報告", "會議紀錄",
    ]
)


def match(text: str, ctx: Context | None = None) -> Intent | None:
    """規則比對；比不到時把同音、近音誤聽糾正後再比一次（只限短句）。"""
    ctx = ctx or Context()
    intent = _match(text, ctx)
    if intent is not None:
        return intent
    light = PUNCT.sub("", WAKE.sub("", text.strip()))
    fixed = fuzzy.correct(light, FUZZY_WORDS)
    return _match(fixed, ctx) if fixed != light else None


def _match(text: str, ctx: Context) -> Intent | None:
    core = clean(text)
    light = PUNCT.sub("", WAKE.sub("", text.strip()))
    if not core and not light:
        return None
    for step in (lambda: _context(light, ctx), lambda: _interface(core, ctx), lambda: _device(core, ctx),
                 lambda: _alarm(core, ctx), lambda: _music(core, text), lambda: _weather(core, ctx),
                 lambda: _documents(core), lambda: _navigate(core)):
        intent = step()
        if intent:
            return intent
    return None
