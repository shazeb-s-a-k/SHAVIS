"""
plugins/_effective_learning_ui.py — SHAVIS SI Smart Learning Studio
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import fitz  # PyMuPDF
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QGraphicsDropShadowEffect, QGraphicsRectItem,
    QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QSplitter, QTextEdit, QVBoxLayout, QWidget,
)

from core.paths import ensure_migrated, plugin_data
from core.si_theme import (
    animate_window_fade_in, apply_window_branding, build_plugin_stylesheet, derive_palette,
)

ensure_migrated()
STATE_FILE = plugin_data("learning_state.json")


class PremiumPDFCanvas(QGraphicsView):
    text_extracted = pyqtSignal(str)

    def __init__(self, pal: dict[str, str], parent=None):
        super().__init__(parent)
        self._pal = pal
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setStyleSheet(f"""
            QGraphicsView {{
                background-color: {pal['BG']};
                border: 1px solid {pal['BORDER']};
                border-radius: 12px;
            }}
        """)

        self.doc = None
        self.current_page = 0
        self.zoom_factor = 2.0
        self._view_scale = 1.0
        self._fit_mode = True

        self.pixmap_item = None
        self.sel_rect_item = None
        self.start_pos = QPointF()
        self.is_selecting = False

    def load_pdf(self, path: str):
        self.doc = fitz.open(path)
        self.current_page = 0
        self._fit_mode = True
        self.render_page()

    def render_page(self):
        if not self.doc:
            return
        self.scene.clear()
        self.sel_rect_item = None

        page = self.doc.load_page(self.current_page)
        mat = fitz.Matrix(self.zoom_factor, self.zoom_factor)
        pix = page.get_pixmap(matrix=mat)

        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
        self.pixmap_item = self.scene.addPixmap(QPixmap.fromImage(img))

        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(24)
        shadow.setColor(QColor(0, 0, 0, 175))
        shadow.setOffset(0, 6)
        self.pixmap_item.setGraphicsEffect(shadow)

        self.setSceneRect(self.pixmap_item.boundingRect())
        if self._fit_mode:
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def zoom_step(self, factor: float | None = None):
        if factor is None:
            self._fit_mode = True
            self.resetTransform()
            if self.pixmap_item is not None:
                self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            return
        self._fit_mode = False
        self.scale(factor, factor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_pos = self.mapToScene(event.pos())
            self.is_selecting = True

            if self.sel_rect_item is None:
                c = QColor(self._pal["PRI"])
                fill_c = QColor(c.red(), c.green(), c.blue(), 55)
                self.sel_rect_item = QGraphicsRectItem()
                self.sel_rect_item.setBrush(QBrush(fill_c))
                self.sel_rect_item.setPen(QPen(c, 2, Qt.PenStyle.SolidLine))
                self.scene.addItem(self.sel_rect_item)

            self.sel_rect_item.setRect(QRectF(self.start_pos, self.start_pos))
            self.sel_rect_item.show()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.is_selecting and self.sel_rect_item:
            current_pos = self.mapToScene(event.pos())
            self.sel_rect_item.setRect(QRectF(self.start_pos, current_pos).normalized())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.is_selecting:
            self.is_selecting = False
            self.extract_text()
        super().mouseReleaseEvent(event)

    def extract_text(self):
        if not self.doc or not self.sel_rect_item:
            return
        rect = self.sel_rect_item.rect()
        if rect.width() < 10 or rect.height() < 10:
            self.sel_rect_item.hide()
            return
        page = self.doc.load_page(self.current_page)
        fitz_rect = fitz.Rect(
            rect.left() / self.zoom_factor,
            rect.top() / self.zoom_factor,
            rect.right() / self.zoom_factor,
            rect.bottom() / self.zoom_factor,
        )
        text = page.get_text("text", clip=fitz_rect).strip()
        if text:
            self.text_extracted.emit(text)


class LearningDashboard(QMainWindow):
    scan_finished = pyqtSignal(bool, str)

    def __init__(self):
        super().__init__()
        self._pal = derive_palette()
        self.setWindowTitle("SHAVIS SI — Smart Learning Studio")
        self.resize(1520, 880)
        self.current_selection = ""
        self.setStyleSheet(build_plugin_stylesheet(self._pal))
        self.scan_finished.connect(self.on_scan_finished)
        self.init_ui()
        apply_window_branding(self, QApplication.instance())
        animate_window_fade_in(self, 210)

    def init_ui(self):
        p = self._pal
        cw = QWidget()
        cw.setObjectName("SiRoot")
        self.setCentralWidget(cw)
        main_lay = QVBoxLayout(cw)
        main_lay.setContentsMargins(16, 14, 16, 16)
        main_lay.setSpacing(12)

        # Header Studio Bar
        hdr_card = QFrame()
        hdr_card.setObjectName("SiHeader")
        hdr = QHBoxLayout(hdr_card)
        hdr.setContentsMargins(18, 12, 18, 12)
        hdr.setSpacing(10)

        badge = QLabel("◈ SI STUDIO")
        badge.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        badge.setStyleSheet(
            f"color: {p['PRI']}; background: {p['PRI_GHO']}; border: 1px solid {p['PRI']}; "
            f"border-radius: 10px; padding: 3px 10px;"
        )
        hdr.addWidget(badge)

        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        title_main = QLabel("SHAVIS SI — SMART LEARNING STUDIO")
        title_main.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        title_main.setStyleSheet(f"color: {p['WHITE']}; letter-spacing: 1px;")
        title_sub = QLabel("PDF Highlight Extraction · Hardware Scanner · Interactive AI Teaching Engine")
        title_sub.setFont(QFont("Segoe UI", 9))
        title_sub.setStyleSheet(f"color: {p['TEXT_MED']};")
        title_box.addWidget(title_main)
        title_box.addWidget(title_sub)
        hdr.addLayout(title_box)
        hdr.addStretch()

        self.btn_scan = QPushButton("🖨  Hardware Scan")
        self.btn_wb = QPushButton("🎨  Open Whiteboard")
        self.btn_bg = QPushButton("▬  Minimize")

        self.btn_scan.clicked.connect(self.trigger_hardware_scan)
        self.btn_wb.clicked.connect(self.open_whiteboard)
        self.btn_bg.clicked.connect(self.showMinimized)

        for btn in (self.btn_scan, self.btn_wb, self.btn_bg):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(34)
            hdr.addWidget(btn)

        main_lay.addWidget(hdr_card)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        main_lay.addWidget(splitter, 1)

        # Left Panel: Ingestion & Extraction
        left_card = QFrame()
        left_card.setObjectName("SiCard")
        left_lay = QVBoxLayout(left_card)
        left_lay.setContentsMargins(16, 16, 16, 16)
        left_lay.setSpacing(11)

        lbl_ingest = QLabel("◈ MATERIAL INGESTION")
        lbl_ingest.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        lbl_ingest.setStyleSheet(f"color: {p['PRI']};")
        left_lay.addWidget(lbl_ingest)

        btn_upload = QPushButton("⇧  Load PDF Textbook / Notes")
        btn_upload.setFixedHeight(36)
        btn_upload.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_upload.clicked.connect(self.load_pdf)
        left_lay.addWidget(btn_upload)

        btn_hw_scan = QPushButton("🖨  Hardware Document Scan")
        btn_hw_scan.setFixedHeight(36)
        btn_hw_scan.setStyleSheet(
            f"QPushButton {{ background: rgba(255, 209, 71, 0.12); color: {p['ACC2']}; border: 1px solid rgba(255, 209, 71, 0.45); }}"
            f"QPushButton:hover {{ background: rgba(255, 209, 71, 0.22); color: #ffffff; border-color: {p['ACC2']}; }}"
        )
        btn_hw_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_hw_scan.clicked.connect(self.trigger_hardware_scan)
        left_lay.addWidget(btn_hw_scan)

        lbl_sel = QLabel("◈ EXTRACTED PASSAGE")
        lbl_sel.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        lbl_sel.setStyleSheet(f"color: {p['GREEN']}; margin-top: 6px;")
        left_lay.addWidget(lbl_sel)

        self.selection_box = QTextEdit()
        self.selection_box.setReadOnly(True)
        self.selection_box.setPlaceholderText("Highlight text or formulas on the PDF...")
        left_lay.addWidget(self.selection_box, 1)

        btn_explain = QPushButton("💬  Send Text to SHAVIS AI")
        btn_explain.setObjectName("SiPrimary")
        btn_explain.setFixedHeight(40)
        btn_explain.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_explain.clicked.connect(self.send_to_shavis)
        left_lay.addWidget(btn_explain)

        btn_send_img = QPushButton("🖼  Send Formula / Region Image")
        btn_send_img.setFixedHeight(38)
        btn_send_img.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_send_img.clicked.connect(self.send_image_to_shavis)
        left_lay.addWidget(btn_send_img)

        splitter.addWidget(left_card)

        # Center Panel: PDF Viewport + Zoom / Page Controls
        center_card = QFrame()
        center_card.setObjectName("SiCard")
        center_lay = QVBoxLayout(center_card)
        center_lay.setContentsMargins(14, 14, 14, 14)
        center_lay.setSpacing(10)

        self.canvas = PremiumPDFCanvas(p)
        self.canvas.text_extracted.connect(self.on_text_extracted)
        center_lay.addWidget(self.canvas, 1)

        nav_frame = QFrame()
        nav_frame.setStyleSheet(f"background: {p['DARK']}; border: 1px solid {p['BORDER']}; border-radius: 10px;")
        nav_lay = QHBoxLayout(nav_frame)
        nav_lay.setContentsMargins(12, 8, 12, 8)
        nav_lay.setSpacing(8)

        self.btn_prev = QPushButton("◄ PREV")
        self.btn_next = QPushButton("NEXT ►")
        self.btn_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev.clicked.connect(self.prev_pg)
        self.btn_next.clicked.connect(self.next_pg)

        btn_z_out = QPushButton("−")
        btn_z_fit = QPushButton("Fit")
        btn_z_in = QPushButton("+")
        for zb in (btn_z_out, btn_z_fit, btn_z_in):
            zb.setFixedWidth(40 if zb != btn_z_fit else 52)
            zb.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_z_out.clicked.connect(lambda: self.canvas.zoom_step(0.85))
        btn_z_fit.clicked.connect(lambda: self.canvas.zoom_step(None))
        btn_z_in.clicked.connect(lambda: self.canvas.zoom_step(1.18))

        self.page_lbl = QLabel("Page: 0 / 0")
        self.page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_lbl.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
        self.page_lbl.setStyleSheet(f"color: {p['PRI']};")

        self.btn_remove_pg = QPushButton("🗑 Remove")
        self.btn_remove_pg.setObjectName("SiDanger")
        self.btn_remove_pg.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remove_pg.clicked.connect(self.remove_current_page)

        nav_lay.addWidget(self.btn_prev)
        nav_lay.addWidget(btn_z_out)
        nav_lay.addWidget(btn_z_fit)
        nav_lay.addWidget(btn_z_in)
        nav_lay.addWidget(self.page_lbl, 1)
        nav_lay.addWidget(self.btn_remove_pg)
        nav_lay.addWidget(self.btn_next)
        center_lay.addWidget(nav_frame)

        splitter.addWidget(center_card)

        # Right Panel: AI Teaching Analytics
        right_card = QFrame()
        right_card.setObjectName("SiCard")
        right_lay = QVBoxLayout(right_card)
        right_lay.setContentsMargins(16, 16, 16, 16)
        right_lay.setSpacing(10)

        lbl_ai = QLabel("◈ AI TEACHING ENGINE")
        lbl_ai.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        lbl_ai.setStyleSheet(f"color: {p['PRI']};")
        right_lay.addWidget(lbl_ai)

        self.analytics = QTextEdit()
        self.analytics.setReadOnly(True)
        self.analytics.setPlaceholderText("Sync statuses & teaching notes appear here...")
        right_lay.addWidget(self.analytics, 1)

        splitter.addWidget(right_card)
        splitter.setSizes([340, 840, 340])

    def trigger_hardware_scan(self):
        self.analytics.append("[SYS] Initializing hardware scanner... Please check your screen for the Windows Scan Dialog.")
        threading.Thread(target=self._hardware_scan_worker, daemon=True).start()

    def _hardware_scan_worker(self):
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            wia = win32com.client.Dispatch("WIA.CommonDialog")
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
            self.scan_finished.emit(False, f"Scanner communication error: {e}")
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
                self.analytics.append(
                    f"[SYS] Scanned page {self.canvas.current_page + 1} appended. "
                    "Highlight to extract, or ask SHAVIS by voice: 'read what I just scanned'."
                )
                self.save_state()
            except Exception as e:
                self.analytics.append(f"[ERR] Failed to append scan: {e}")
        else:
            self.analytics.append(f"[ERR] Hardware scan failed: {result}")

    def open_whiteboard(self):
        wb_script = Path(__file__).resolve().parent / "_whiteboard_ui.py"
        if wb_script.exists():
            args = [sys.executable, "--run-script", str(wb_script)] if getattr(sys, "frozen", False) else [sys.executable, str(wb_script)]
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            subprocess.Popen(args, creationflags=flags)
            self.analytics.append("[SYS] SI Interactive Whiteboard launched.")
        else:
            self.analytics.append("[ERR] _whiteboard_ui.py not found in plugins.")

    def load_pdf(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Material", str(Path.home()), "PDF Files (*.pdf)")
        if path:
            self.canvas.load_pdf(path)
            self.update_nav()
            self.analytics.append(f"[SYS] Loaded: {Path(path).name}\n\nDrag a box over any section to extract text or formulas.")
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
            if len(self.canvas.doc) == 1:
                self.canvas.scene.clear()
                self.canvas.doc.close()
                self.canvas.doc = None
                self.canvas.current_page = 0
                self.page_lbl.setText("Page: 0 / 0")
                self.analytics.append("[SYS] Document cleared.")
            else:
                self.canvas.doc.delete_page(self.canvas.current_page)
                if self.canvas.current_page >= len(self.canvas.doc):
                    self.canvas.current_page = len(self.canvas.doc) - 1
                self.canvas.render_page()
                self.update_nav()
                self.analytics.append("[SYS] Page removed.")
            self.save_state()
        except Exception as e:
            self.analytics.append(f"[ERR] Failed to remove page: {e}")

    def on_text_extracted(self, text: str):
        self.current_selection = text
        self.selection_box.setText(text)
        self.analytics.append("[SYS] Selection captured. Click 'Send Text to SHAVIS AI' when ready.")
        self.save_state()

    def save_state(self):
        try:
            data = {
                "active": True,
                "book_name": Path(self.canvas.doc.name).name if self.canvas.doc and self.canvas.doc.name else "",
                "selection": self.current_selection,
                "pending": False,
            }
            STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def send_to_shavis(self):
        if not self.current_selection:
            self.analytics.append("[ERR] No text selection captured. Try sending an image for scanned formulas.")
            return
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
            data["pending"] = True
            data["selection"] = self.current_selection
            STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
            QApplication.clipboard().setText(self.current_selection)
            self.analytics.append("[SYNC] Target text synced to SHAVIS SI! Ask SHAVIS to explain it.")
        except Exception as e:
            self.analytics.append(f"[ERR] Sync failed: {e}")

    def send_image_to_shavis(self):
        if not self.canvas.sel_rect_item:
            self.analytics.append("[ERR] Drag a box over a diagram or formula first.")
            return
        rect = self.canvas.sel_rect_item.rect()
        if rect.width() < 10 or rect.height() < 10:
            self.analytics.append("[ERR] Selection too small.")
            return
        try:
            img = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            painter = QPainter(img)
            self.canvas.sel_rect_item.hide()
            self.canvas.scene.render(painter, target=QRectF(img.rect()), source=rect)
            self.canvas.sel_rect_item.show()
            painter.end()

            save_path = os.path.join(tempfile.gettempdir(), "shavis_visual_extract.jpg")
            img.save(save_path, "JPEG", quality=100)
            QApplication.clipboard().setText(f"[ATTACH_FILE] {save_path}")
            self.analytics.append("[SYNC] Formula/region image attached to SHAVIS SI File Drop!")
        except Exception as e:
            self.analytics.append(f"[ERR] Image sync failed: {e}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = LearningDashboard()
    win.show()
    sys.exit(app.exec())
