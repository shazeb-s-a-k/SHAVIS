"""
Cyberpunk Neural Focus Floating HUD Widget for SHAVIS.
"""

import sys
import json
import time
from pathlib import Path
from PyQt6.QtWidgets import QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QColor

STATE_FILE = Path(__file__).resolve().parent / "focus_state.json"

class FocusHUD(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SHAVIS — Neural Focus HUD")
        self.resize(320, 180)
        self.setWindowFlags(Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)

        self.setStyleSheet("""
            QWidget {
                background-color: #010a12;
                border: 2px solid #00d4ff;
                border-radius: 8px;
                color: #cceeff;
                font-family: 'Courier New', monospace;
            }
            QLabel {
                border: none;
                background: transparent;
            }
            QPushButton {
                background-color: #021a29;
                color: #00d4ff;
                border: 1px solid #0f4060;
                border-radius: 4px;
                padding: 4px 8px;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #003652;
                border-color: #00d4ff;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        self.title_lbl = QLabel("◈ NEURAL FOCUS SPRINT")
        self.title_lbl.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet("color: #00d4ff;")
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title_lbl)

        self.timer_lbl = QLabel("25:00")
        self.timer_lbl.setFont(QFont("Courier New", 28, QFont.Weight.Bold))
        self.timer_lbl.setStyleSheet("color: #ffffff; margin: 4px 0;")
        self.timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.timer_lbl)

        self.status_lbl = QLabel("STATUS: LOCKED IN · ZERO DISTRACTIONS")
        self.status_lbl.setFont(QFont("Courier New", 7))
        self.status_lbl.setStyleSheet("color: #00ff88;")
        self.status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        self.btn_toggle = QPushButton("PAUSE")
        self.btn_toggle.clicked.connect(self.toggle_timer)
        btn_row.addWidget(self.btn_toggle)

        self.btn_stop = QPushButton("END SPRINT")
        self.btn_stop.clicked.connect(self.stop_sprint)
        btn_row.addWidget(self.btn_stop)

        layout.addLayout(btn_row)

        self.paused = False
        self.qtimer = QTimer(self)
        self.qtimer.timeout.connect(self.update_display)
        self.qtimer.start(1000)
        self.update_display()

    def load_state(self) -> dict:
        if STATE_FILE.exists():
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"active": True, "start_time": time.time(), "duration_sec": 1500}

    def update_display(self):
        if self.paused:
            return
        state = self.load_state()
        if not state.get("active"):
            self.timer_lbl.setText("00:00")
            self.status_lbl.setText("SPRINT COMPLETE")
            self.status_lbl.setStyleSheet("color: #ffaa00;")
            return

        elapsed = time.time() - state.get("start_time", time.time())
        rem = max(0, state.get("duration_sec", 1500) - elapsed)
        
        m = int(rem // 60)
        s = int(rem % 60)
        self.timer_lbl.setText(f"{m:02d}:{s:02d}")

        if rem <= 0:
            self.status_lbl.setText("SPRINT COMPLETED! EXCELLENT WORK.")
            self.status_lbl.setStyleSheet("color: #00ff88;")

    def toggle_timer(self):
        self.paused = not self.paused
        self.btn_toggle.setText("RESUME" if self.paused else "PAUSE")

    def stop_sprint(self):
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump({"active": False, "start_time": 0, "duration_sec": 1500}, f)
        except Exception:
            pass
        self.close()

def main():
    app = QApplication(sys.argv)
    hud = FocusHUD()
    hud.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
