"""「按住說話」按鈕：錄音時在按鈕上畫出跟著音量跳動的波形。"""
import math
from collections import deque

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QPushButton

BAR, GAP = 3, 2
QUIET_DB, LOUD_DB = -55, -12


class TalkButton(QPushButton):
    IDLE_TEXT = "按住說話"
    RECORDING_TEXT = "放開送出"

    def __init__(self):
        super().__init__(self.IDLE_TEXT)
        self.setObjectName("talk")
        self.recording = False
        self.label = self.RECORDING_TEXT
        self.levels = deque(maxlen=600)
        self.peak = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)

    def set_recording(self, on: bool, label: str = RECORDING_TEXT):
        """label：錄音時波形左邊的文字（喚醒後收音時顯示「聆聽中」）。"""
        self.recording = on
        self.label = label
        self.levels.clear()
        self.peak = 0.0
        self.setText("" if on else self.IDLE_TEXT)
        self.setProperty("recording", on)
        self.style().unpolish(self)
        self.style().polish(self)
        if on:
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def push_level(self, rms: float):
        """錄音器每收到一小段聲音就呼叫一次（rms 為 0~1 的音量）。"""
        self.peak = max(self.peak, rms)

    def _tick(self):
        db = 20 * math.log10(max(self.peak, 1e-6))
        self.levels.append(min(1.0, max(0.0, (db - QUIET_DB) / (LOUD_DB - QUIET_DB))))
        self.peak *= 0.6
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.recording:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = self.rect().adjusted(14, 4, -14, -4)
        label_w = self.fontMetrics().horizontalAdvance(self.label) + 16
        p.setPen(QColor("#ffffff"))
        p.drawText(
            area.adjusted(0, 0, label_w - area.width(), 0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self.label,
        )
        left, right = area.left() + label_w, area.right()
        middle, full = area.center().y() + 0.5, area.height()
        p.setPen(Qt.PenStyle.NoPen)
        recent = reversed(self.levels)
        x = right - BAR
        while x >= left:
            level = next(recent, None)
            if level is None:
                p.setBrush(QColor(255, 255, 255, 60))
                h = 2.0
            else:
                p.setBrush(QColor(255, 255, 255, 235))
                h = max(2.0, level * full)
            p.drawRoundedRect(QRectF(x, middle - h / 2, BAR, h), 1.5, 1.5)
            x -= BAR + GAP
