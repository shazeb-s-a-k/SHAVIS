"""
plugins/_effective_learning_ui.py — Premium Standalone PyQt6 UI with Native Hardware Scanning
"""
import sys
import os
import json
import tempfile
import threading
import subprocess
from pathlib import Path
import fitz  # PyMuPDF

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QGraphicsView, QGraphicsScene, QFileDialog,
    QFrame, QSplitter, QTextEdit, QGraphicsRectItem, QGraphicsDropShadowEffect
)
from PyQt6.QtGui import (
    QPainter, QPen, QColor, QFont, QPixmap, QImage, QBrush
)
from PyQt6.QtCore import Qt, QRectF, QPointF, pyqtSignal

STATE_FILE = Path(__file__).resolve().parent / "learning_state.json"

class PremiumPDFCanvas(QGraphicsView):
    text_extracted = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setStyleSheet("""
            QGraphicsView {
                background-color: #040d14; 
                border: none;
                border-radius: 12px;
            }
        """)
        
        self.doc = None
        self.current_page = 0
        self.zoom_factor = 2.0  # High DPI render
        
        self.pixmap_item = None
        self.sel_rect_item = None
        self.start_pos = QPointF()
        self.is_selecting = False

    def load_pdf(self, path: str):
        self.doc = fitz.open(path)
        self.current_page = 0
        self.render_page()

    def render_page(self):
        if not self.doc: return
        self.scene.clear()
        self.sel_rect_item = None
        
        page = self.doc.load_page(self.current_page)
        
        mat = fitz.Matrix(self.zoom_factor, self.zoom_factor)
        pix = page.get_pixmap(matrix=mat)
        
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
        self.pixmap_item = self.scene.addPixmap(QPixmap.fromImage(img))
        
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(20)
        shadow.setColor(QColor(0, 0, 0, 150))
        shadow.setOffset(0, 5)
        self.pixmap_item.setGraphicsEffect(shadow)
        
        self.setSceneRect(self.pixmap_item.boundingRect())
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_pos = self.mapToScene(event.pos())
            self.is_selecting = True
            
            if self.sel_rect_item is None:
                self.sel_rect_item = QGraphicsRectItem()
                self.sel_rect_item.setBrush(QBrush(QColor(0, 212, 255, 60)))
                self.sel_rect_item.setPen(QPen(QColor(0, 212, 255, 255), 2, Qt.PenStyle.SolidLine))
                self.scene.addItem(self.sel_rect_item)
            
            self.sel_rect_item.setRect(QRectF(self.start_pos, self.start_pos))
            self.sel_rect_item.show()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.is_selecting and self.sel_rect_item:
            current_pos = self.mapToScene(event.pos())
            rect = QRectF(self.start_pos, current_pos).normalized()
            self.sel_rect_item.setRect(rect)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.is_selecting:
            self.is_selecting = False
            self.extract_text()
        super().mouseReleaseEvent(event)

    def extract_text(self):
        if not self.doc or not self.sel_rect_item: return
        
        rect = self.sel_rect_item.rect()
        if rect.width() < 10 or rect.height() < 10:
            self.sel_rect_item.hide()
            return
            
        page = self.doc.load_page(self.current_page)
        
        fx0 = rect.left() / self.zoom_factor
        fy0 = rect.top() / self.zoom_factor
        fx1 = rect.right() / self.zoom_factor
        fy1 = rect.bottom() / self.zoom_factor
        
        fitz_rect = fitz.Rect(fx0, fy0, fx1, fy1)
        text = page.get_text("text", clip=fitz_rect).strip()
        
        if text:
            self.text_extracted.emit(text)

class PremiumCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("""
            PremiumCard {
                background: rgba(5, 18, 28, 0.75);
                border: 1px solid rgba(13, 51, 71, 0.8);
                border-radius: 14px;
            }
        """)

class LearningDashboard(QMainWindow):
    scan_finished = pyqtSignal(bool, str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("SHAVIS — Effective Learning & Lab Mode")
        self.resize(1600, 900)
        self.current_selection = ""
        
        self.setStyleSheet("""
            QMainWindow { 
                background: qradialgradient(cx:0.5, cy:0.0, radius: 1.0, fx:0.5, fy:0.0, stop:0 #051421, stop:1 #00060a);
            }
            QLabel { 
                color: #d8f8ff; 
                font-family: 'Segoe UI', sans-serif; 
            }
            QTextEdit { 
                background: rgba(0, 6, 10, 0.6); 
                color: #8ffcff; 
                border: 1px solid #0d3347; 
                border-radius: 8px; 
                padding: 12px; 
                font-family: 'Courier New', monospace; 
                font-size: 13px;
                selection-background-color: #007a99;
            }
            QTextEdit:focus {
                border: 1px solid #00d4ff;
            }
            QPushButton { 
                background: rgba(1, 21, 32, 0.9); 
                color: #00d4ff; 
                border: 1px solid #0d3347; 
                border-radius: 8px; 
                padding: 10px; 
                font-weight: bold;
                font-family: 'Segoe UI', sans-serif;
                font-size: 12px;
                letter-spacing: 1px;
            }
            QPushButton:hover { 
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #00364d, stop:1 #002233); 
                border-color: #00d4ff; 
                color: #ffffff; 
            }
            QPushButton:pressed {
                background: #001a26;
            }
            QScrollBar:vertical {
                background: transparent; width: 8px; border: none; margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: #0d3347; border-radius: 4px; min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background: #00d4ff;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px; border: none;
            }
            QSplitter::handle {
                background: transparent; width: 10px;
            }
        """)
        
        self.scan_finished.connect(self.on_scan_finished)
        self.init_ui()

    def init_ui(self):
        cw = QWidget()
        self.setCentralWidget(cw)
        main_lay = QVBoxLayout(cw)
        main_lay.setContentsMargins(20, 20, 20, 20)
        main_lay.setSpacing(15)

        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_main = QLabel("SHAVIS — EFFECTIVE LEARNING MODE")
        title_main.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        title_main.setStyleSheet("color: #00d4ff; letter-spacing: 2px;")
        title_sub = QLabel("AI TEACHING DASHBOARD BY SHAZEB ANWAR KHAN")
        title_sub.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        title_sub.setStyleSheet("color: #007a99; letter-spacing: 1px;")
        
        title_box.addWidget(title_main)
        title_box.addWidget(title_sub)
        hdr.addLayout(title_box)
        hdr.addStretch()

        nav_controls = QHBoxLayout()
        nav_controls.setSpacing(10)
        
        self.btn_bg = QPushButton("Background")
        self.btn_scan = QPushButton("Scanning")
        self.btn_wb = QPushButton("Whiteboard")
        
        self.btn_bg.clicked.connect(self.showMinimized)
        self.btn_scan.clicked.connect(self.trigger_hardware_scan)
        self.btn_wb.clicked.connect(self.open_whiteboard)

        for btn in (self.btn_bg, self.btn_scan, self.btn_wb):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedWidth(120)
            btn.setFixedHeight(35)
            nav_controls.addWidget(btn)

        hdr.addLayout(nav_controls)
        main_lay.addLayout(hdr)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        main_lay.addWidget(splitter, 1)

        left_card = PremiumCard()
        left_lay = QVBoxLayout(left_card)
        left_lay.setContentsMargins(20, 24, 20, 24)
        left_lay.setSpacing(16)
        
        lbl_ingest = QLabel("◈ MATERIAL INGESTION")
        lbl_ingest.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        lbl_ingest.setStyleSheet("color: #00d4ff;")
        left_lay.addWidget(lbl_ingest)
        
        btn_upload = QPushButton("⇧  LOAD PDF TEXTBOOK")
        btn_upload.clicked.connect(self.load_pdf)
        btn_upload.setCursor(Qt.CursorShape.PointingHandCursor)
        left_lay.addWidget(btn_upload)

        btn_hw_scan = QPushButton("🖨  HARDWARE SCAN")
        btn_hw_scan.setStyleSheet("""
            QPushButton { background: rgba(30, 20, 0, 0.7); color: #ffaa00; border: 1px solid #664400; }
            QPushButton:hover { background: #332200; border-color: #ffaa00; color: #fff; }
        """)
        btn_hw_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_hw_scan.clicked.connect(self.trigger_hardware_scan)
        left_lay.addWidget(btn_hw_scan)

        left_lay.addSpacing(15)
        
        lbl_sel = QLabel("◈ ACTIVE EXTRACTION")
        lbl_sel.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        lbl_sel.setStyleSheet("color: #00ff88;")
        left_lay.addWidget(lbl_sel)

        self.selection_box = QTextEdit()
        self.selection_box.setReadOnly(True)
        self.selection_box.setPlaceholderText("Draw a box over text or formulas on the PDF to extract them securely here...")
        left_lay.addWidget(self.selection_box, 1)

        btn_explain = QPushButton("💬 SEND TO SHAVIS AI")
        btn_explain.setStyleSheet("""
            QPushButton { 
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #007a99, stop:1 #00d4ff); 
                color: #000; border: none; font-size: 13px; font-weight: 900;
            }
            QPushButton:hover { background: #00e5ff; color: #000; border: 1px solid #fff; }
        """)
        btn_explain.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_explain.clicked.connect(self.send_to_shavis)
        btn_explain.setFixedHeight(45)
        left_lay.addWidget(btn_explain)

        # -- NEW SEND IMAGE BUTTON --
        btn_send_img = QPushButton("🖼 SEND IMAGE TO SHAVIS AI")
        btn_send_img.setStyleSheet("""
            QPushButton { 
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #99007a, stop:1 #ff00d4); 
                color: #fff; border: none; font-size: 13px; font-weight: 900;
            }
            QPushButton:hover { background: #ff00e5; color: #fff; border: 1px solid #fff; }
        """)
        btn_send_img.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_send_img.clicked.connect(self.send_image_to_shavis)
        btn_send_img.setFixedHeight(45)
        left_lay.addWidget(btn_send_img)


        splitter.addWidget(left_card)

        center_card = PremiumCard()
        center_lay = QVBoxLayout(center_card)
        center_lay.setContentsMargins(15, 15, 15, 15)
        
        self.canvas = PremiumPDFCanvas()
        self.canvas.text_extracted.connect(self.on_text_extracted)
        center_lay.addWidget(self.canvas, 1)
        
        nav_frame = QFrame()
        nav_frame.setStyleSheet("background: rgba(0, 0, 0, 0.4); border-radius: 8px;")
        nav_lay = QHBoxLayout(nav_frame)
        nav_lay.setContentsMargins(15, 8, 15, 8)
        
        self.btn_prev = QPushButton("◄ PREV")
        self.btn_prev.setFixedWidth(100)
        self.btn_next = QPushButton("NEXT ►")
        self.btn_next.setFixedWidth(100)
        self.page_lbl = QLabel("Page: 0 / 0")
        self.page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_lbl.setStyleSheet("font-weight: bold; font-size: 13px; color: #00d4ff;")
        
        self.btn_prev.clicked.connect(self.prev_pg)
        self.btn_next.clicked.connect(self.next_pg)
        
        self.btn_remove_pg = QPushButton("🗑 REMOVE")
        self.btn_remove_pg.setFixedWidth(100)
        self.btn_remove_pg.setStyleSheet("""
            QPushButton { background: rgba(80, 10, 10, 0.8); color: #ff5555; border: 1px solid #772222; }
            QPushButton:hover { background: #aa2222; color: #ffffff; border-color: #ff5555; }
        """)
        self.btn_remove_pg.clicked.connect(self.remove_current_page)
        
        nav_lay.addWidget(self.btn_prev)
        nav_lay.addWidget(self.page_lbl, 1)
        nav_lay.addWidget(self.btn_remove_pg)
        nav_lay.addWidget(self.btn_next)
        
        center_lay.addWidget(nav_frame)
        splitter.addWidget(center_card)

        right_card = PremiumCard()
        right_lay = QVBoxLayout(right_card)
        right_lay.setContentsMargins(20, 24, 20, 24)
        right_lay.setSpacing(16)
        
        lbl_ai = QLabel("◈ AI TEACHING ENGINE")
        lbl_ai.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        lbl_ai.setStyleSheet("color: #00d4ff;")
        right_lay.addWidget(lbl_ai)
        
        self.analytics = QTextEdit()
        self.analytics.setReadOnly(True)
        self.analytics.setPlaceholderText("SHAVIS system logs, extraction statuses, and teaching analytics will appear here...")
        right_lay.addWidget(self.analytics, 1)
        
        splitter.addWidget(right_card)
        splitter.setSizes([350, 850, 350])

    def trigger_hardware_scan(self):
        self.analytics.append("[SYS] Initializing hardware scanner... Please check your screen for the Windows Scan Dialog.")
        threading.Thread(target=self._hardware_scan_worker, daemon=True).start()

    def _hardware_scan_worker(self):
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            
            wia = win32com.client.Dispatch("WIA.CommonDialog")
            # FormatID for JPEG: {B96B3CAE-0728-11D3-9D7B-0000F81EF32E}
            image = wia.ShowAcquireImage(1, 1, 1, "{B96B3CAE-0728-11D3-9D7B-0000F81EF32E}", False, True, False)
            
            if image:
                save_path = os.path.join(tempfile.gettempdir(), "shavis_hardware_scan.jpg")
                if os.path.exists(save_path):
                    os.remove(save_path)
                image.SaveFile(save_path)
                self.scan_finished.emit(True, save_path)
            else:
                self.scan_finished.emit(False, "Scan cancelled or no image acquired.")
                
        except ImportError:
            self.scan_finished.emit(False, "Missing required library. Run: pip install pywin32")
        except Exception as e:
            self.scan_finished.emit(False, f"Scanner communication error: {str(e)}")
        finally:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

    def on_scan_finished(self, success: bool, result: str):
        if success:
            self.analytics.append("[SYS] Hardware scan successful! Processing image...")
            try:
                img_doc = fitz.open(result)
                pdf_bytes = img_doc.convert_to_pdf()
                new_pdf = fitz.open("pdf", pdf_bytes)
                
                if self.canvas.doc:
                    self.canvas.doc.insert_pdf(new_pdf)
                    self.canvas.current_page = len(self.canvas.doc) - 1
                    self.canvas.render_page()
                else:
                    self.canvas.doc = new_pdf
                    self.canvas.current_page = 0
                    self.canvas.render_page()
                
                self.update_nav()
                self.analytics.append(f"[SYS] Scanned page {self.canvas.current_page + 1} appended successfully. You can now extract from it.")
                self.save_state()
            except Exception as e:
                self.analytics.append(f"[ERR] Failed to append scan: {e}")
        else:
            self.analytics.append(f"[ERR] Hardware scan failed: {result}")

    def open_whiteboard(self):
        wb_script = Path(__file__).resolve().parent / "_whiteboard_ui.py"
        if wb_script.exists():
            flags = 0x00000008 if sys.platform == "win32" else 0
            subprocess.Popen([sys.executable, str(wb_script)], creationflags=flags)
            self.analytics.append("[SYS] Interactive Whiteboard launched successfully.")
        else:
            self.analytics.append("[ERR] _whiteboard_ui.py not found in the plugins folder.")

    def load_pdf(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Material", str(Path.home()), "PDF Files (*.pdf)")
        if path:
            self.canvas.load_pdf(path)
            self.update_nav()
            self.analytics.append(f"[SYS] Loaded: {Path(path).name}\n\nYou can now drag to highlight text.")
            self.save_state()

    def prev_pg(self):
        if self.canvas.doc and self.canvas.current_page > 0:
            self.canvas.current_page -= 1
            self.canvas.render_page()
            self.update_nav()

    def next_pg(self):
        if self.canvas.doc and self.canvas.current_page < len(self.canvas.doc) - 1:
            self.canvas.current_page += 1
            self.canvas.render_page()
            self.update_nav()

    def update_nav(self):
        if self.canvas.doc:
            self.page_lbl.setText(f"Page: {self.canvas.current_page + 1} / {len(self.canvas.doc)}")
            self.save_state()

    def remove_current_page(self):
        if not self.canvas.doc:
            return
            
        try:
            total_pages = len(self.canvas.doc)
            if total_pages == 1:
                self.canvas.scene.clear()
                self.canvas.doc.close()
                self.canvas.doc = None
                self.canvas.current_page = 0
                self.page_lbl.setText("Page: 0 / 0")
                self.analytics.append("[SYS] Final page removed. Document cleared.")
            else:
                self.canvas.doc.delete_page(self.canvas.current_page)
                if self.canvas.current_page >= len(self.canvas.doc):
                    self.canvas.current_page = len(self.canvas.doc) - 1
                
                self.canvas.render_page()
                self.update_nav()
                self.analytics.append("[SYS] Page removed successfully.")
            self.save_state()
        except Exception as e:
            self.analytics.append(f"[ERR] Failed to remove page: {e}")

    def on_text_extracted(self, text: str):
        self.current_selection = text
        self.selection_box.setText(text)
        self.analytics.append("[SYS] Section acquired. Ready for AI breakdown.")
        self.save_state()

    def save_state(self):
        try:
            data = {
                "active": True,
                "book_name": Path(self.canvas.doc.name).name if self.canvas.doc else "",
                "selection": self.current_selection,
                "pending": False
            }
            STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def send_to_shavis(self):
        if not self.current_selection:
            self.analytics.append("[ERR] No text selection to send. Try sending it as an image if it's a scanned formula.")
            return
        
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            data["pending"] = True
            STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
            
            QApplication.clipboard().setText(self.current_selection)
            
            self.analytics.append("\n[SYNC] Target sent to SHAVIS Core. Look at your main HUD or say 'Explain this'.")
        except Exception as e:
            self.analytics.append(f"[ERR] Sync failed: {e}")

    def send_image_to_shavis(self):
        if not self.canvas.sel_rect_item:
            self.analytics.append("[ERR] No selection to send. Drag a box over a section first.")
            return
            
        rect = self.canvas.sel_rect_item.rect()
        if rect.width() < 10 or rect.height() < 10:
            self.analytics.append("[ERR] Selection too small.")
            return
            
        try:
            img = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            painter = QPainter(img)
            
            # Hide the selection box temporarily so it isn't captured
            self.canvas.sel_rect_item.hide()
            self.canvas.scene.render(painter, target=QRectF(img.rect()), source=rect)
            self.canvas.sel_rect_item.show()
            painter.end()
            
            save_path = os.path.join(tempfile.gettempdir(), "shavis_visual_extract.jpg")
            img.save(save_path, "JPEG", quality=100)
            
            QApplication.clipboard().setText(f"[ATTACH_FILE] {save_path}")
            self.analytics.append(f"\n[SYNC] Image selection attached to SHAVIS File Upload! You can now ask SHAVIS about it.")
        except Exception as e:
            self.analytics.append(f"[ERR] Image sync failed: {e}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = LearningDashboard()
    win.show()
    sys.exit(app.exec())
