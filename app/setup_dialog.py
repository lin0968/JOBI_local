"""首次啟動：列出要下載的檔案，按下開始後顯示進度。"""
import time

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout

import config
from .paths import MODELS
from .workers import DownloadWorker


def _size(n: int) -> str:
    return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


class SetupDialog(QDialog):
    def __init__(self, items):
        super().__init__()
        self.items = items
        self.worker = None
        self.setWindowTitle(f"{config.APP_NAME}　首次設定")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        total = sum(i.size for i in items)
        lay.addWidget(QLabel(f"第一次使用需要下載開源模型，共 {_size(total)}："))
        for i in items:
            row = QLabel(f"　•　{i.label}　{_size(i.size)}")
            row.setObjectName("info")
            lay.addWidget(row)
        where = QLabel(f"下載位置：{MODELS}")
        where.setObjectName("hint")
        where.setWordWrap(True)
        lay.addWidget(where)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        self.status = QLabel("下載中斷後再開啟程式會從中斷處接續。")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.go = QPushButton("開始下載")
        self.go.setDefault(True)
        self.go.clicked.connect(self.start)
        self.quit = QPushButton("離開")
        self.quit.clicked.connect(self.reject)
        buttons.addWidget(self.go)
        buttons.addWidget(self.quit)
        lay.addLayout(buttons)

    def start(self):
        self.go.setEnabled(False)
        self.quit.setText("取消")
        self.t0, self.b0 = time.monotonic(), None
        self.worker = DownloadWorker(self.items, self)
        self.worker.progress.connect(self.on_progress)
        self.worker.finished_ok.connect(self.accept)
        self.worker.failed.connect(self.on_failed)
        self.worker.start()

    def on_progress(self, done: int, total: int, label: str):
        if self.b0 is None:
            self.b0 = done
        self.bar.setValue(int(1000 * done / total))
        secs = time.monotonic() - self.t0
        speed = (done - self.b0) / secs if secs > 1 else 0
        left = f"　剩餘約 {max(1, round((total - done) / speed / 60))} 分鐘" if speed > 0 else ""
        self.status.setText(f"{label}　{_size(done)} / {_size(total)}　{speed / 1e6:.1f} MB/s{left}")

    def on_failed(self, message: str):
        self.status.setText(message + "　已下載的部分會保留，可再按一次繼續。")
        self.go.setText("重試")
        self.go.setEnabled(True)
        self.quit.setText("離開")
        self._fit()

    def _fit(self):
        """文字換行變多行時，視窗跟著長高（不然後面的字會被切掉）。"""
        lay = self.layout()
        lay.activate()
        need = lay.totalHeightForWidth(self.width()) if lay.hasHeightForWidth() else lay.sizeHint().height()
        if need > self.height():
            self.resize(self.width(), need)

    def reject(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancelled = True
            self.worker.wait(5000)
        super().reject()
