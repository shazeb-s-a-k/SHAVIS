"""
plugins/_whiteboard_ui.py — Premium Interactive Whiteboard Component
"""
import sys
import json
from pathlib import Path
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QGraphicsView, QGraphicsScene, 
    QVBoxLayout, QHBoxLayout, QWidget, QPushButton, QLabel, QFrame
)
from PyQt6.QtGui import (
    QPainter, QPen, QColor, QFont, QPainterPath, QPixmap
)
from PyQt6.QtCore import Qt, QTimer, QPointF, QRectF

STATE_FILE = Path(__file__).parent / "whiteboard_state.json"

class PremiumCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("""
            PremiumCard {
                background: rgba(5, 18, 28, 0.75);
                border: 1px solid rgba(13, 51, 71, 0.8);
                border-radius: 12px;
            }
        """)

class VerticalCanvas(QGraphicsView):
    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setStyleSheet("""
            QGraphicsView {
                background-color: #040d14; 
                border: none;
                border-radius: 12px;
            }
            QScrollBar:vertical {
                background: transparent; width: 10px; border: none; margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: rgba(13, 51, 71, 0.8); border-radius: 5px; min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background: #00d4ff;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
            
            QScrollBar:horizontal {
                height: 0px; width: 0px;
            }
        """)
        # Disable horizontal scrolling
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

class Whiteboard(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SHAVIS — Premium Interactive Whiteboard")
        self.resize(1600, 900)
        self.setStyleSheet("""
            QMainWindow {
                background: qradialgradient(cx:0.5, cy:0.0, radius: 1.0, fx:0.5, fy:0.0, stop:0 #051421, stop:1 #00060a);
            }
        """)

        # Calculate screen width to make it fit exactly horizontally, but extremely long vertically
        screen = QApplication.primaryScreen()
        screen_width = screen.size().width()
        if screen_width < 1000:
            screen_width = 1920
            
        self.scene = QGraphicsScene(0, 0, screen_width - 100, 15000) # Very long height
        self.view = VerticalCanvas(self.scene)

        # Drawing state
        self.drawing = False
        self.last_point = None
        self.current_path = None
        self.current_color = QColor("#00d4ff")
        self.current_width = 3
        self.eraser_mode = False

        self.view.setDragMode(QGraphicsView.DragMode.NoDrag)

        self.view.mousePressEvent = self._mouse_press
        self.view.mouseMoveEvent = self._mouse_move
        self.view.mouseReleaseEvent = self._mouse_release

        self.init_ui()

        self.drawn_count = 0
        self.timer = QTimer()
        self.timer.timeout.connect(self.poll_state)
        self.timer.start(200)

    def init_ui(self):
        cw = QWidget()
        lay = QVBoxLayout(cw)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(15)
        
        toolbar_card = PremiumCard()
        toolbar_lay = QHBoxLayout(toolbar_card)
        toolbar_lay.setContentsMargins(15, 10, 15, 10)
        toolbar_lay.setSpacing(10)
        
        title = QLabel("◈ SHAVIS WHITEBOARD")
        title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        title.setStyleSheet("color: #00d4ff; letter-spacing: 2px; background: transparent; border: none;")
        toolbar_lay.addWidget(title)
        
        toolbar_lay.addStretch(1)
        
        tools_lbl = QLabel("TOOLS:")
        tools_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        tools_lbl.setStyleSheet("color: #007a99; background: transparent; border: none;")
        toolbar_lay.addWidget(tools_lbl)
        
        colors = [("#00d4ff", "Cyan"), ("#00ff88", "Green"), ("#ffaa00", "Yellow"), 
                  ("#ff3366", "Pink"), ("#ffffff", "White")]
        for hex_code, name in colors:
            btn = QPushButton()
            btn.setFixedSize(25, 25)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(name)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: {hex_code}; border-radius: 12px; border: 2px solid #000;
                }}
                QPushButton:hover {{ border: 2px solid #fff; }}
            """)
            btn.clicked.connect(lambda checked, h=hex_code: self.set_pen_color(h))
            toolbar_lay.addWidget(btn)
            
        toolbar_lay.addSpacing(15)
        
        btn_thin = QPushButton("Thin")
        btn_med = QPushButton("Med")
        btn_thick = QPushButton("Thick")
        
        for idx, btn in enumerate([btn_thin, btn_med, btn_thick]):
            width = [2, 5, 10][idx]
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._style_tool_btn(btn)
            btn.clicked.connect(lambda checked, w=width: self.set_pen_width(w))
            toolbar_lay.addWidget(btn)

        toolbar_lay.addSpacing(15)
        
        self.btn_eraser = QPushButton("Eraser")
        self.btn_eraser.setCursor(Qt.CursorShape.PointingHandCursor)
        self._style_tool_btn(self.btn_eraser, is_toggle=True)
        self.btn_eraser.clicked.connect(self.toggle_eraser)
        toolbar_lay.addWidget(self.btn_eraser)
        
        toolbar_lay.addSpacing(15)
        
        btn_clear = QPushButton("🗑 CLEAR")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.setStyleSheet("""
            QPushButton {
                color: #ff3366; background: rgba(50, 0, 0, 0.4); 
                border: 1px solid #660000; border-radius: 8px; padding: 6px 15px;
                font-family: 'Segoe UI'; font-weight: bold;
            }
            QPushButton:hover { background: #660000; color: #fff; border-color: #ff3366; }
        """)
        btn_clear.clicked.connect(self.clear_all)
        toolbar_lay.addWidget(btn_clear)
        
        lay.addWidget(toolbar_card)
        lay.addWidget(self.view, 1)
        self.setCentralWidget(cw)
        
        # Make sure view starts exactly at the top left corner (0,0)
        self.view.ensureVisible(0, 0, 10, 10)

    def _style_tool_btn(self, btn, is_toggle=False):
        btn.setStyleSheet("""
            QPushButton {
                color: #8ffcff; background: rgba(1, 21, 32, 0.9); 
                border: 1px solid #0d3347; border-radius: 8px; padding: 6px 12px;
                font-family: 'Segoe UI'; font-weight: bold;
            }
            QPushButton:hover { background: #00364d; border-color: #00d4ff; color: #fff; }
        """)
        if is_toggle:
            btn.setCheckable(True)

    def set_pen_color(self, hex_code):
        self.current_color = QColor(hex_code)
        self.eraser_mode = False
        self.btn_eraser.setChecked(False)

    def set_pen_width(self, width):
        self.current_width = width
        self.eraser_mode = False
        self.btn_eraser.setChecked(False)

    def toggle_eraser(self):
        self.eraser_mode = self.btn_eraser.isChecked()

    def _mouse_press(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drawing = True
            pos = self.view.mapToScene(event.pos())
            self.last_point = pos
            self.current_path = QPainterPath(pos)
        else:
            super(VerticalCanvas, self.view).mousePressEvent(event)

    def _mouse_move(self, event):
        if self.drawing and self.last_point:
            pos = self.view.mapToScene(event.pos())
            self.current_path.lineTo(pos)
            
            if self.eraser_mode:
                pen = QPen(QColor("#040d14"), self.current_width * 5)
            else:
                pen = QPen(self.current_color, self.current_width)
                
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            self.scene.addLine(self.last_point.x(), self.last_point.y(), pos.x(), pos.y(), pen)
            self.last_point = pos
        else:
            super(VerticalCanvas, self.view).mouseMoveEvent(event)

    def save_snapshot(self):
        rect = self.scene.itemsBoundingRect()
        if rect.isNull() or rect.width() == 0:
            rect = QRectF(0, 0, 1000, 700)
            
        padding = 50
        rect = rect.adjusted(-padding, -padding, padding, padding)
        
        pixmap = QPixmap(int(rect.width()), int(rect.height()))
        pixmap.fill(QColor("#040d14"))
        
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        target_rect = QRectF(0, 0, rect.width(), rect.height())
        self.scene.render(painter, target_rect, rect)
        
        painter.end()
        pixmap.save(str(STATE_FILE.with_name("whiteboard_snapshot.jpg")), "JPG")

    def _mouse_release(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drawing = False
            self.save_snapshot()
        else:
            super(VerticalCanvas, self.view).mouseReleaseEvent(event)

    def clear_all(self):
        self.scene.clear()
        self.drawn_count = 0
        if STATE_FILE.exists():
            STATE_FILE.write_text("[]")
        self.save_snapshot()

    def poll_state(self):
        if not STATE_FILE.exists():
            return
        try:
            text = STATE_FILE.read_text(encoding="utf-8")
            if not text.strip():
                return
            data = json.loads(text)
            
            # Allow full reset if the board was cleared externally
            if len(data) < self.drawn_count:
                self.scene.clear()
                self.drawn_count = 0
                self.last_text_y = 50 # Start from the top left
            
            changed = len(data) > self.drawn_count
            for item in data[self.drawn_count:]:
                self.render_item(item)
            self.drawn_count = len(data)
            if changed:
                self.save_snapshot()
        except Exception as e:
            pass

    def render_item(self, item):
        pen = QPen(QColor(item.get("color", "#00d4ff")), 3)
        if item["type"] == "shape":
            s = item["shape"]
            # Coordinates are strictly top-left absolute now (no offset)
            if s == "rectangle":
                x, y, w, h = item["x1"], item["y1"], item["x2"] - item["x1"], item["y2"] - item["y1"]
                self.scene.addRect(x, y, w, h, pen)
            elif s == "circle":
                r = item["x2"]
                x, y = item["x1"] - r, item["y1"] - r
                self.scene.addEllipse(x, y, r*2, r*2, pen)
            elif s == "line":
                self.scene.addLine(item["x1"], item["y1"], item["x2"], item["y2"], pen)
        elif item["type"] == "text":
            txt = self.scene.addText(item["text"], QFont("Courier New", item.get("size", 24), QFont.Weight.Bold))
            txt.setDefaultTextColor(QColor(item.get("color", "#00d4ff")))
            
            # Start writing directly from Top-Left (50, 50) and flow downwards
            x = item.get("x", 50)
            y = item.get("y", 0)
            current_y = getattr(self, "last_text_y", 50)
            
            if y < current_y:
                y = current_y
                
            txt.setPos(x, y)
            self.last_text_y = y + txt.boundingRect().height() + 10

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    w = Whiteboard()
    w.show()
    sys.exit(app.exec())
