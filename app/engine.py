"""llama.cpp 的 llama-server：啟動、Vulkan→CPU 後備、串流對話。這個檔案不依賴 Qt。"""
import http.client
import json
import re
import subprocess

import config
from . import proc
from .paths import DATA, ENGINE, MODELS


def model_paths(key: str):
    """回傳 (主模型, 影像投影檔) 的完整路徑。"""
    files = config.MODELS[key]["files"]
    return MODELS / files[0][1], MODELS / files[1][1]


def vulkan_devices() -> list[str]:
    """列出 Vulkan 版看得到的顯示卡；沒有 Vulkan 或程式起不來就回空清單。"""
    exe = ENGINE / "llama-vulkan" / "llama-server.exe"
    try:
        out = subprocess.run(
            [str(exe), "--list-devices"],
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return []
    names = re.findall(r"^\s*Vulkan\d+:\s*(.+)$", out, re.M)
    return [re.sub(r"\s*\(\d+ MiB.*\)\s*$", "", n).strip() for n in names]


class LlamaEngine:
    def __init__(self, model=None, spec_type=None, backend=None, n_max=None, draft=None):
        self.model = model or config.MODEL
        self.spec_type = config.SPEC_TYPE if spec_type is None else spec_type
        self.n_max = n_max or config.SPEC_DRAFT_N_MAX
        if self.spec_type == "auto":
            self.spec_type, self.n_max = config.MODELS[self.model]["spec"]
        self.want_backend = backend or config.BACKEND
        self.draft = draft or config.DRAFT_MODEL
        self.backend = ""
        self.device = ""
        self.port = 0
        self.proc = None
        self.log = DATA / "llama-server.log"

    def _args(self, backend: str) -> list[str]:
        files = config.MODELS[self.model]["files"]
        a = [
            str(ENGINE / f"llama-{backend}" / "llama-server.exe"),
            "-m", files[0][1], "--mmproj", files[1][1],
            "--host", "127.0.0.1", "--port", str(self.port),
            "-c", str(config.CONTEXT), "-np", "1", "--reasoning", "off",
        ]
        if backend == "vulkan":
            a += ["-ngl", "all"]
        if self.spec_type and self.spec_type != "none":
            a += ["--spec-type", self.spec_type, "--spec-draft-n-max", str(self.n_max)]
            if self.spec_type == "draft-simple":
                a += ["-md", config.MODELS[self.draft]["files"][0][1]]
                if backend == "vulkan":
                    a += ["-ngld", "all"]
        return a

    def start(self, timeout: float = 240):
        """啟動伺服器並等模型載入完成。失敗時丟出 RuntimeError。"""
        if self.want_backend == "cpu":
            order = ["cpu"]
        else:
            devices = vulkan_devices()
            self.device = devices[0] if devices else ""
            order = (["vulkan"] if devices else []) + ([] if self.want_backend == "vulkan" else ["cpu"])
        if not order:
            raise RuntimeError("找不到可用的 Vulkan 顯示卡。")
        for backend in order:
            self.port = proc.free_port()
            self.proc = proc.spawn(self._args(backend), self.log, cwd=MODELS)
            if proc.wait_http(f"http://127.0.0.1:{self.port}/health", self.proc, timeout):
                self.backend = backend
                if backend == "cpu":
                    self.device = ""
                try:
                    list(self.chat([{"role": "user", "content": "你好"}], temperature=0, max_tokens=2))
                except Exception:
                    pass
                return
            proc.stop(self.proc)
        raise RuntimeError("模型伺服器啟動失敗：\n" + proc.tail(self.log))

    def stop(self):
        proc.stop(self.proc)
        self.proc = None

    def ask_json(self, messages: list[dict], schema: dict, max_tokens: int = 80, holder: list | None = None) -> dict:
        """要模型輸出符合 schema 的 JSON（不串流）。給程式內部的小判斷用，例如「要不要上網搜尋」。

        輸出格式由伺服器強制，所以小模型也一定會回合法的 JSON。
        """
        body = json.dumps({
            "messages": messages,
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}},
        }).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        if holder is not None:
            holder.append(conn)
        try:
            conn.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
            resp = conn.getresponse()
            data = resp.read()
            if resp.status != 200:
                raise RuntimeError(f"模型伺服器回應 {resp.status}")
            return json.loads(json.loads(data)["choices"][0]["message"]["content"])
        finally:
            conn.close()

    def chat(self, messages: list[dict], temperature=None, max_tokens=None, holder: list | None = None):
        """串流對話。逐段 yield ("text", 文字)，最後 yield ("done", timings 字典)。

        holder 若給一個 list，會放進連線物件，別的執行緒可以關掉它來中斷生成。
        """
        body = json.dumps({
            "messages": messages,
            "stream": True,
            "temperature": config.TEMPERATURE if temperature is None else temperature,
            "max_tokens": max_tokens or config.MAX_TOKENS,
        }).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=600)
        if holder is not None:
            holder.append(conn)
        try:
            conn.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
            resp = conn.getresponse()
            if resp.status != 200:
                raise RuntimeError(f"模型伺服器回應 {resp.status}：{resp.read(500).decode('utf-8', 'replace')}")
            timings = {}
            for raw in resp:
                line = raw.strip()
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                obj = json.loads(data)
                if obj.get("timings"):
                    timings = obj["timings"]
                for choice in obj.get("choices", []):
                    text = (choice.get("delta") or {}).get("content")
                    if text:
                        yield ("text", text)
            yield ("done", timings)
        finally:
            conn.close()
