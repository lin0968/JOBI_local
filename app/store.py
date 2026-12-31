"""設定與記憶：存成 data/ 下的 JSON 檔。"""
import json
import re
import time

import config
from .paths import DATA


def _load(path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def _save(path, value):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(path)


class Settings:
    DEFAULTS = {
        "system_prompt": config.DEFAULT_SYSTEM_PROMPT.format(name=config.APP_NAME),
        "speak": True,
        "speed": 1.0,
        "camera": "",
        "microphone": "",
        "speaker": "",
        "wake": False,
        "wake_sensitivity": 4,
        "voice_threshold": 0.5,
        "ui": "jobs",
        "city": "高雄",
        "fullscreen": False,
        "standby_after": 60,
        "followup_seconds": 8,
        "sim_offline": False,
        "whisper_model": config.WHISPER_MODEL,
    }

    def __init__(self):
        self.path = DATA / "settings.json"
        self.values = {**self.DEFAULTS, **_load(self.path, {})}

    def __getitem__(self, key):
        return self.values[key]

    def __setitem__(self, key, value):
        if self.values.get(key) != value:
            self.values[key] = value
            _save(self.path, {k: v for k, v in self.values.items() if v != self.DEFAULTS.get(k)})


_REMEMBER = re.compile(r"^\s*(?:請|麻煩|幫我)?\s*(?:記住|記得|記下|記一下)[，,：:\s]*(.+)$", re.S)


class Memory:
    def __init__(self):
        self.path = DATA / "memory.json"
        self.items = _load(self.path, [])

    def add(self, text: str):
        text = text.strip()
        if text and all(m["text"] != text for m in self.items):
            self.items.append({"text": text, "time": time.strftime("%Y-%m-%d %H:%M")})
            _save(self.path, self.items)

    def remove(self, index: int):
        if 0 <= index < len(self.items):
            del self.items[index]
            _save(self.path, self.items)

    def capture(self, message: str, who: str = "") -> bool:
        """使用者說「記住……」時把內容存起來。有存就回 True。
        who：知道是誰說的（用喚醒詞觸發）就記成「小明：我住台中」，多人共用時才不會搞混「我」是誰。"""
        m = _REMEMBER.match(message)
        if not m:
            return False
        text = m.group(1).rstrip("。.！! ")
        self.add(f"{who}：{text}" if who else text)
        return True

    def prompt(self) -> str:
        if not self.items:
            return ""
        return "\n\n以下是使用者要你記住的事：\n" + "\n".join(f"- {m['text']}" for m in self.items)
