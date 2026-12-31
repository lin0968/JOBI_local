"""程式設定。要對比模型時，只改 MODEL 這一行再重開程式即可。"""

APP_NAME = "九嗶"
APP_VERSION = "0.1.0"
JOBS_BRAND = "SSUN AI"
JOBS_CANVAS = (1280, 892)

MODEL = "2b"

SPEC_TYPE = "auto"
SPEC_DRAFT_N_MAX = 1
DRAFT_MODEL = "0.8b"

BACKEND = "auto"
CONTEXT = 8192
TEMPERATURE = 0.7
MAX_TOKENS = 1024
FORCE_TRADITIONAL = True

WEB_SEARCH = True
SEARCH_REGION = "tw-tzh"
SEARCH_TIMEOUT = 5
SEARCH_RESULTS = 5

DEFAULT_SYSTEM_PROMPT = (
    "你是「{name}」（英文名 JOBI），一個在使用者電腦上運作的語音助理。"
    "一律使用繁體中文、口語化地回答，內容簡短扼要，適合直接唸出來；"
    "不要使用表情符號、Markdown 標記或條列符號。"
)

_HF = "https://huggingface.co/{repo}/resolve/main/{file}"

MODELS = {
    "2b": {
        "label": "Qwen3.5-2B",
        "spec": ("draft-mtp", 1),
        "files": [
            (
                _HF.format(repo="unsloth/Qwen3.5-2B-MTP-GGUF", file="Qwen3.5-2B-Q4_K_M.gguf"),
                "llm-2b/Qwen3.5-2B-Q4_K_M.gguf",
                1329851808,
                "18c92228fc1498a02506f64593f7cc8cc02f406f732a217c6ba99ad1254d4f0b",
            ),
            (
                _HF.format(repo="unsloth/Qwen3.5-2B-MTP-GGUF", file="mmproj-F16.gguf"),
                "llm-2b/mmproj-F16.gguf",
                668227136,
                "6385ece50b2c6898e417170867b5a05fb8a0bb1c205f2e7e4e0698e51c0b65c8",
            ),
        ],
    },
    "4b": {
        "label": "Qwen3.5-4B",
        "spec": ("draft-mtp", 1),
        "files": [
            (
                _HF.format(repo="unsloth/Qwen3.5-4B-MTP-GGUF", file="Qwen3.5-4B-Q4_K_M.gguf"),
                "llm-4b/Qwen3.5-4B-Q4_K_M.gguf",
                2834975040,
                "3874209241c9a397e2f62cd3f70f80fd2dfbf0dfccb6838416bdb48a714e8630",
            ),
            (
                _HF.format(repo="unsloth/Qwen3.5-4B-MTP-GGUF", file="mmproj-F16.gguf"),
                "llm-4b/mmproj-F16.gguf",
                672423488,
                "d63b1a847fe9cd52e8e1525008cd33703821299f5a9eae40b2865426208767e7",
            ),
        ],
    },
    "0.8b": {
        "label": "Qwen3.5-0.8B",
        "spec": ("none", 0),
        "files": [
            (
                _HF.format(repo="unsloth/Qwen3.5-0.8B-MTP-GGUF", file="Qwen3.5-0.8B-Q4_K_M.gguf"),
                "llm-0.8b/Qwen3.5-0.8B-Q4_K_M.gguf",
                549698976,
                "ac7c9d7a1b3e3695bb3bd50f8ceaa97f9c93e99ccc3d3d1a620301b6dd6d3d86",
            ),
            (
                _HF.format(repo="unsloth/Qwen3.5-0.8B-MTP-GGUF", file="mmproj-F16.gguf"),
                "llm-0.8b/mmproj-F16.gguf",
                204987104,
                "ea8519d0c6240e465a0265d6912f73d750a17ca7d42150281b778b8b59f05798",
            ),
        ],
    },
}

# 語音辨識。SenseVoice 在 R3（Ryzen 3 5400U）上一句約 0.1 秒，whisper small 約 7 秒；
# 合成語音 447 句實測，指令判斷 SenseVoice 184/198（設定名稱沿用 whisper_model，選 sensevoice 就是用 SenseVoice）。
WHISPER_MODEL = "sensevoice"
SENSEVOICE_DIR = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"
WHISPER_MODELS = {
    "sensevoice": {
        "label": "SenseVoice（最快，CPU 一句約 0.1 秒）",
        "name": "SenseVoice",
        "archive": True,
        "file": (
            f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{SENSEVOICE_DIR}.tar.bz2",
            f"stt/{SENSEVOICE_DIR}.tar.bz2",
            165783878,
            "7305f7905bfcf77fa0b39388a313f3da35c68d971661a65475b56fb2162c8e63",
        ),
    },
    "small": {
        "label": "whisper small（488 MB，準確率較高）",
        "name": "whisper small",
        "file": (
            _HF.format(repo="ggerganov/whisper.cpp", file="ggml-small.bin"),
            "whisper/ggml-small.bin",
            487601967,
            "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b",
        ),
    },
    "base": {
        "label": "whisper base（148 MB，載入較快）",
        "name": "whisper base",
        "file": (
            _HF.format(repo="ggerganov/whisper.cpp", file="ggml-base.bin"),
            "whisper/ggml-base.bin",
            147951465,
            "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe",
        ),
    },
}
WHISPER_FILE = WHISPER_MODELS["small"]["file"]

TTS_DIR = "vits-melo-tts-zh_en"
TTS_ARCHIVE = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2",
    "tts/vits-melo-tts-zh_en.tar.bz2",
    # 上游在 2026-12-22 重新上傳過（只多了程式沒用到的使用者字典），大小與雜湊要跟著換。
    167218472,
    "826530766943389dad1512371db97997f51676922039268178105d79b5db8217",
)

# 預設喚醒詞。前面用「嗨」是因為合成語音實測「嗨九嗶」10/10 聽得到，「嘿九嗶」只有 7/10。
WAKE_WORD = "嗨九嗶"
_SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"

KWS_DIR = "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
KWS_MODEL = "epoch-13-avg-2-chunk-16-left-64"
KWS_ARCHIVE = (
    _SHERPA + f"kws-models/{KWS_DIR}.tar.bz2",
    f"wake/{KWS_DIR}.tar.bz2",
    32885699,
    "68447f4fbc67e70eee3a93961f36e81e98f47aef73ce7e7ca00885c6cd3616a6",
)

SPEAKER_FILE = (
    _SHERPA + "speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
    "wake/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
    28281165,
    "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b",
)

VAD_FILE = (
    _SHERPA + "asr-models/silero_vad.onnx",
    "wake/silero_vad.onnx",
    643854,
    "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6",
)

# 模型的第二來源：上面的主要來源連不上、檔案被換掉或驗證不過時，downloader 自動改用這裡的。
# 值是網址 → 內容與主要來源完全相同的檔案；值是清單 → 主要來源是壓縮檔，這裡是裡面用得到的檔案，
# 逐一列出（網址, 檔名, 大小, SHA256）。Hugging Face 的網址固定在某個版本（commit），不會被改掉。
_MS = "https://modelscope.cn/models/{repo}/resolve/master/{file}"
_HF_AT = "https://huggingface.co/{repo}/resolve/{commit}/{file}"


def _mirror_url(url: str) -> str:
    """unsloth 的 GGUF 在 ModelScope 有同名倉庫。"""
    repo, file = url.removeprefix("https://huggingface.co/").split("/resolve/main/")
    return _MS.format(repo=repo, file=file)


def _hf_files(repo: str, commit: str, files) -> list:
    return [(_HF_AT.format(repo=repo, commit=commit, file=name), name, size, sha) for name, size, sha in files]


_KWS_MS = "pkufool/icefall-kws-zipformer-zh-en-3M-2025-12-20"

MIRRORS = {f[0]: _mirror_url(f[0]) for m in MODELS.values() for f in m["files"]}
MIRRORS.update({
    WHISPER_MODELS["small"]["file"][0]: _MS.format(repo="cjc1887415157/whisper.cpp", file="ggml-small.bin"),
    WHISPER_MODELS["base"]["file"][0]: _MS.format(repo="cjc1887415157/whisper.cpp", file="ggml-base.bin"),
    WHISPER_MODELS["sensevoice"]["file"][0]: _hf_files(
        f"csukuangfj/{SENSEVOICE_DIR}", "355f4d4884d8afd08aef04b9007a8556d7b463b2", [
            ("model.int8.onnx", 237115547, "12ca1a2ae7ecf3e0019ef2822307ee0b5cadc9196569e379b4c4026f8205276d"),
            ("tokens.txt", 315894, "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc"),
        ]),
    TTS_ARCHIVE[0]: _hf_files(
        f"csukuangfj/{TTS_DIR}", "a0d5c6a264c0ef92d70d8661d8cc502d79627cd6", [
            ("model.onnx", 170429550, "bf30582eb1b012250a35b1a4a80e7dfbcf8485e7bb9de0d95efbbeef0e4ad86d"),
            ("lexicon.txt", 6837671, "7236884b02435ac5d10cf69b4be40a61b45aa676b5300f0e412f185748fee528"),
            ("tokens.txt", 655, "d18664a7e12bd7ea1022ddaf951e534e136815016c5a809d6b64156bffb4369d"),
            ("date.fst", 59154, "eb8aa079ae3cb81d8f4404992f39d61a0cb990947512b5b8d1e54d1f6980e718"),
            ("number.fst", 64482, "743f402181fcfebf76cc2f0546b71fa26476e626fbe4e460fb7b4c3a7a8bd5bd"),
            ("phone.fst", 88630, "1ac2b6fa56b1442320c4de7db08353bab8963a2b57f365eebcdd3a2d3562f8d7"),
            ("LICENSE", 1053, "88a50e5a02bbc2a5c2f084dc19da751aa97b1690f5fda76cd8005c8634d1ca70"),
        ]),
    KWS_ARCHIVE[0]: [
        (_MS.format(repo=_KWS_MS, file=f"onnx/encoder-{KWS_MODEL}.int8.onnx"), f"encoder-{KWS_MODEL}.int8.onnx",
         4599656, "408bbd740838c42d5bf6d1c5b80b3c88b616c7860b92d980328b5b068c76ae48"),
        (_MS.format(repo=_KWS_MS, file=f"onnx/decoder-{KWS_MODEL}.onnx"), f"decoder-{KWS_MODEL}.onnx",
         759829, "63a22dd60f40fff082ac3e09afa507f6787da36df76ded2fbe145fa233e22c21"),
        (_MS.format(repo=_KWS_MS, file=f"onnx/joiner-{KWS_MODEL}.int8.onnx"), f"joiner-{KWS_MODEL}.int8.onnx",
         86629, "190d4067b4cc20b72a42a1916e69d92052000fb7051a427ebb1bc72a69207dc1"),
        (_MS.format(repo=_KWS_MS, file="data/lang_phone/tokens.txt"), "tokens.txt",
         1928, "2d3f32311f9b692b964da3c90e830258d3e78e013cb0c992dbfb15cd5a1a71b0"),
        (_HF_AT.format(repo="openEuler/sherpa-kws", commit="b73da3087e40072f6251351acd5f54a8c563bd11",
                       file="assets/en.phone"), "en.phone",
         3330061, "f7000ec3a90544c0c7c16090d8951779c2b322e14dad5006290f498567d439ea"),
    ],
    SPEAKER_FILE[0]: _HF_AT.format(
        repo="csukuangfj/speaker-embedding-models", commit="7829dca2f727a909e19d85983779c16db91a8f98",
        file="3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"),
    VAD_FILE[0]: _MS.format(repo="xnnehang/k2-fsa-silero-vad", file="silero_vad.onnx"),
})

# 說完話後停頓多久（秒）算講完。原本 0.6；太短會把句中換氣當成講完。
VAD_SILENCE = 0.45

# 朗讀斷句：短於 TTS_MIN_CHARS 個字的句子併到下一句；回覆的第一段累積到 TTS_FIRST_CHARS 個字遇到逗號就先唸，讓聲音早點出來。
TTS_MIN_CHARS = 6
TTS_FIRST_CHARS = 10
# 朗讀音量：MeloTTS 一般句子峰值約 0.13～0.26，固定乘這個倍率（會爆音時才往下壓），句子之間音量一致。
TTS_GAIN = 3.5

# 把語音延遲計時寫到 data/voice-timing.log（辨識耗時、合成耗時、播放空檔）。
VOICE_TIMING_LOG = True
