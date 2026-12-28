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
import time
import uuid
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import fitz  # PyMuPDF
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QGraphicsDropShadowEffect, QGraphicsPathItem,
    QGraphicsRectItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel,
    QMainWindow, QPushButton, QSplitter, QTextEdit, QVBoxLayout, QWidget,
)

from core.paths import ensure_migrated, plugin_data
from core.si_theme import (
    animate_window_fade_in, apply_window_branding, build_plugin_stylesheet, derive_palette,
)

ensure_migrated()
STATE_FILE = plugin_data("learning_state.json")


class PremiumPDFCanvas(QGraphicsView):
    text_extracted = pyqtSignal(str)
    ink_changed = pyqtSignal()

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

        # Annotation / Pen studio state (per-page vector ink preserved on zoom/page turn)
        self._tool_mode = "select"   # "select" | "pen" | "highlighter" | "eraser"
        self._ink_color = pal["PRI"]
        self._pen_width = 3
        self._page_strokes: dict[int, list[dict]] = {}
        self._ink_items: list[QGraphicsPathItem] = []
        self._active_stroke: dict | None = None
        self._active_ink_item: QGraphicsPathItem | None = None

    def set_tool_mode(self, mode: str):
        self._tool_mode = mode if mode in ("select", "pen", "highlighter", "eraser") else "select"
        if self._tool_mode in ("pen", "highlighter", "eraser"):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def set_ink_color(self, hex_color: str):
        self._ink_color = hex_color

    def set_pen_width(self, width: int):
        self._pen_width = max(1, min(20, int(width)))

    def has_ink_on_page(self) -> bool:
        return bool(self._page_strokes.get(self.current_page))

    def undo_ink(self) -> bool:
        strokes = self._page_strokes.get(self.current_page)
        if not strokes:
            return False
        strokes.pop()
        if self._ink_items:
            it = self._ink_items.pop()
            self.scene.removeItem(it)
        self.ink_changed.emit()
        return True

    def clear_ink(self) -> None:
        self._page_strokes[self.current_page] = []
        for it in self._ink_items:
            self.scene.removeItem(it)
        self._ink_items.clear()
        self.ink_changed.emit()

    def _build_ink_item(self, stroke: dict) -> QGraphicsPathItem:
        pts = stroke["points"]
        path = QPainterPath()
        if pts:
            path.moveTo(pts[0][0], pts[0][1])
            for i in range(1, len(pts)):
                mx = (pts[i - 1][0] + pts[i][0]) * 0.5
                my = (pts[i - 1][1] + pts[i][1]) * 0.5
                path.quadTo(pts[i - 1][0], pts[i - 1][1], mx, my)
            path.lineTo(pts[-1][0], pts[-1][1])
        col = QColor(stroke["color"])
        if stroke.get("highlighter"):
            col.setAlpha(95)
            w = max(12, stroke["width"] * 4)
        else:
            col.setAlpha(245)
            w = stroke["width"]
        pen = QPen(col, w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        item = QGraphicsPathItem(path)
        item.setPen(pen)
        item.setZValue(5.0)
        return item

    def _erase_near(self, pt: QPointF):
        strokes = self._page_strokes.get(self.current_page, [])
        if not strokes or not self._ink_items:
            return
        hit = QRectF(pt.x() - 14, pt.y() - 14, 28, 28)
        kept_strokes = []
        kept_items = []
        for st, it in zip(strokes, self._ink_items):
            if it.path().intersects(hit):
                self.scene.removeItem(it)
            else:
                kept_strokes.append(st)
                kept_items.append(it)
        self._page_strokes[self.current_page] = kept_strokes
        self._ink_items = kept_items

    def load_pdf(self, path: str):
        self.doc = fitz.open(path)
        self.current_page = 0
        self._page_strokes.clear()
        self._fit_mode = True
        self.render_page()

    def render_page(self):
        if not self.doc:
            return
        self.scene.clear()
        self.sel_rect_item = None
        self._ink_items.clear()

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

        # Restore persisted ink strokes for this page
        for st in self._page_strokes.get(self.current_page, []):
            item = self._build_ink_item(st)
            self.scene.addItem(item)
            self._ink_items.append(item)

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
            pos = self.mapToScene(event.pos())
            if self._tool_mode == "eraser":
                self.is_selecting = True
                self._erase_near(pos)
            elif self._tool_mode in ("pen", "highlighter"):
                self.is_selecting = True
                st = {
                    "points": [(pos.x(), pos.y())],
                    "color": self._ink_color,
                    "width": self._pen_width,
                    "highlighter": (self._tool_mode == "highlighter"),
                }
                self._active_stroke = st
                self._active_ink_item = self._build_ink_item(st)
                self.scene.addItem(self._active_ink_item)
            else:
                self.start_pos = pos
                self.is_selecting = True

                if self.sel_rect_item is None:
                    c = QColor(self._pal["PRI"])
                    fill_c = QColor(c.red(), c.green(), c.blue(), 55)
                    self.sel_rect_item = QGraphicsRectItem()
                    self.sel_rect_item.setBrush(QBrush(fill_c))
                    self.sel_rect_item.setPen(QPen(c, 2, Qt.PenStyle.SolidLine))
                    self.sel_rect_item.setZValue(10.0)
                    self.scene.addItem(self.sel_rect_item)

                self.sel_rect_item.setRect(QRectF(self.start_pos, self.start_pos))
                self.sel_rect_item.show()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.is_selecting:
            pos = self.mapToScene(event.pos())
            if self._tool_mode == "eraser":
                self._erase_near(pos)
            elif self._tool_mode in ("pen", "highlighter") and self._active_stroke and self._active_ink_item:
                self._active_stroke["points"].append((pos.x(), pos.y()))
                updated = self._build_ink_item(self._active_stroke)
                self._active_ink_item.setPath(updated.path())
            elif self.sel_rect_item:
                self.sel_rect_item.setRect(QRectF(self.start_pos, pos).normalized())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.is_selecting:
            self.is_selecting = False
            if self._tool_mode in ("pen", "highlighter") and self._active_stroke and self._active_ink_item:
                if len(self._active_stroke["points"]) < 2:
                    pos = self.mapToScene(event.pos())
                    self._active_stroke["points"].append((pos.x() + 0.5, pos.y() + 0.5))
                    self._active_ink_item.setPath(self._build_ink_item(self._active_stroke).path())
                self._page_strokes.setdefault(self.current_page, []).append(self._active_stroke)
                self._ink_items.append(self._active_ink_item)
                self._active_stroke = None
                self._active_ink_item = None
                self.ink_changed.emit()
            elif self._tool_mode == "eraser":
                self.ink_changed.emit()
            elif self._tool_mode == "select":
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
        self._snap_timer = QTimer(self)
        self._snap_timer.setSingleShot(True)
        self._snap_timer.timeout.connect(self.save_learning_snapshot)
        self.init_ui()
        self.canvas.ink_changed.connect(self._schedule_learning_snapshot)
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

        # Center Panel: Annotation Toolbar + PDF Viewport + Zoom / Page Controls
        center_card = QFrame()
        center_card.setObjectName("SiCard")
        center_lay = QVBoxLayout(center_card)
        center_lay.setContentsMargins(14, 14, 14, 14)
        center_lay.setSpacing(10)

        self.canvas = PremiumPDFCanvas(p)
        self.canvas.text_extracted.connect(self.on_text_extracted)

        tool_frame = QFrame()
        tool_frame.setStyleSheet(f"background: {p['DARK']}; border: 1px solid {p['BORDER']}; border-radius: 10px;")
        tool_lay = QHBoxLayout(tool_frame)
        tool_lay.setContentsMargins(10, 6, 10, 6)
        tool_lay.setSpacing(6)

        self._mode_btns: dict[str, QPushButton] = {}
        for mode_id, lbl_txt, tip in (
            ("select", "⌖ Select", "Drag a box to extract text or formula region"),
            ("pen", "✏ Pen", "Draw or circle problems directly on the page"),
            ("highlighter", "🖍 Highlight", "Translucent marker over equations & notes"),
            ("eraser", "⌫ Eraser", "Click or drag over ink strokes to erase"),
        ):
            tb = QPushButton(lbl_txt)
            tb.setCheckable(True)
            tb.setFixedHeight(28)
            tb.setToolTip(tip)
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.clicked.connect(lambda _=False, m=mode_id: self._select_canvas_tool(m))
            self._mode_btns[mode_id] = tb
            tool_lay.addWidget(tb)

        tool_lay.addSpacing(6)
        self._color_btns: dict[str, QPushButton] = {}
        for cname, chex in (("Cyan", p["PRI"]), ("Gold", p["ACC2"]), ("Rose", p["RED"]), ("Mint", p["GREEN"])):
            cb = QPushButton("")
            cb.setFixedSize(22, 22)
            cb.setToolTip(f"{cname} Ink")
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.clicked.connect(lambda _=False, c=chex: self._select_ink_color(c))
            self._color_btns[chex] = cb
            tool_lay.addWidget(cb)

        tool_lay.addSpacing(6)
        self._width_btns: dict[int, QPushButton] = {}
        for px_val, wlbl in ((2, "Fine"), (4, "Med"), (7, "Bold")):
            wb = QPushButton(wlbl)
            wb.setFixedHeight(26)
            wb.setCursor(Qt.CursorShape.PointingHandCursor)
            wb.clicked.connect(lambda _=False, w=px_val: self._select_pen_width(w))
            self._width_btns[px_val] = wb
            tool_lay.addWidget(wb)

        tool_lay.addStretch()
        btn_undo_ink = QPushButton("↶ Undo")
        btn_undo_ink.setFixedHeight(28)
        btn_undo_ink.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_undo_ink.clicked.connect(self._undo_canvas_ink)
        btn_clr_ink = QPushButton("🗑 Clear Ink")
        btn_clr_ink.setFixedHeight(28)
        btn_clr_ink.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clr_ink.clicked.connect(self._clear_canvas_ink)
        tool_lay.addWidget(btn_undo_ink)
        tool_lay.addWidget(btn_clr_ink)

        center_lay.addWidget(tool_frame)
        center_lay.addWidget(self.canvas, 1)
        self._select_canvas_tool("select")
        self._select_ink_color(p["PRI"])
        self._select_pen_width(3)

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

    def _select_canvas_tool(self, mode: str):
        p = self._pal
        self.canvas.set_tool_mode(mode)
        for mid, btn in self._mode_btns.items():
            active = (mid == mode)
            btn.setChecked(active)
            btn.setStyleSheet(
                f"QPushButton {{ background: {p['PRI_GHO']}; color: {p['PRI']}; border: 1px solid {p['PRI']}; border-radius: 6px; padding: 0 10px; font-weight: bold; }}"
                if active else
                f"QPushButton {{ background: transparent; color: {p['TEXT_MED']}; border: 1px solid {p['BORDER']}; border-radius: 6px; padding: 0 10px; }}"
                f"QPushButton:hover {{ color: {p['TEXT']}; border-color: {p['BORDER_B']}; }}"
            )

    def _select_ink_color(self, hex_col: str):
        self.canvas.set_ink_color(hex_col)
        for c, btn in self._color_btns.items():
            ring = "2px solid #ffffff" if c == hex_col else "1px solid rgba(255,255,255,60)"
            btn.setStyleSheet(f"QPushButton {{ background: {c}; border: {ring}; border-radius: 11px; }}")

    def _select_pen_width(self, px_val: int):
        p = self._pal
        self.canvas.set_pen_width(px_val)
        for w, btn in self._width_btns.items():
            active = (w == px_val)
            btn.setStyleSheet(
                f"QPushButton {{ background: {p['PRI_GHO']}; color: {p['WHITE']}; border: 1px solid {p['PRI']}; border-radius: 5px; padding: 0 8px; }}"
                if active else
                f"QPushButton {{ background: transparent; color: {p['TEXT_DIM']}; border: 1px solid {p['BORDER']}; border-radius: 5px; padding: 0 8px; }}"
            )

    def _undo_canvas_ink(self):
        if self.canvas.undo_ink():
            self.analytics.append("[SYS] Last ink stroke undone.")

    def _clear_canvas_ink(self):
        self.canvas.clear_ink()
        self.analytics.append("[SYS] Cleared ink annotations on this page.")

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
            self._schedule_learning_snapshot()

    def _schedule_learning_snapshot(self):
        if hasattr(self, "_snap_timer"):
            self._snap_timer.start(350)

    def save_learning_snapshot(self):
        if not self.canvas or not self.canvas.pixmap_item:
            return
        try:
            rect = self.canvas.pixmap_item.boundingRect()
            if rect.isNull() or rect.width() < 10 or rect.height() < 10:
                return
            img = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_ARGB32)
            img.fill(QColor(self._pal["BG"]))
            painter = QPainter(img)
            was_vis = bool(self.canvas.sel_rect_item and self.canvas.sel_rect_item.isVisible())
            if self.canvas.sel_rect_item:
                self.canvas.sel_rect_item.hide()
            self.canvas.scene.render(painter, target=QRectF(img.rect()), source=rect)
            if was_vis and self.canvas.sel_rect_item:
                self.canvas.sel_rect_item.show()
            painter.end()
            snap_path = STATE_FILE.with_name("learning_snapshot.jpg")
            tmp_path = STATE_FILE.with_name("learning_snapshot.tmp.jpg")
            img.save(str(tmp_path), "JPG", 92)
            try:
                os.replace(tmp_path, snap_path)
            except Exception:
                img.save(str(snap_path), "JPG", 92)
        except Exception:
            pass

    def _write_ui_bridge(self, payload: dict):
        try:
            bridge_file = STATE_FILE.with_name("ui_bridge.json")
            tmp_file = STATE_FILE.with_name("ui_bridge.tmp.json")
            tmp_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(tmp_file, bridge_file)
        except Exception:
            pass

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
            data["page"] = (self.canvas.current_page + 1) if self.canvas.doc else 0
            STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
            self._write_ui_bridge({
                "id": uuid.uuid4().hex[:10],
                "type": "learning_text",
                "text": self.current_selection,
                "book_name": data.get("book_name", ""),
                "ts": time.time(),
            })
            QApplication.clipboard().setText(self.current_selection)
            self.analytics.append("[SYNC] Target text synced to SHAVIS SI! Ask SHAVIS to explain it.")
        except Exception as e:
            self.analytics.append(f"[ERR] Sync failed: {e}")

    def send_image_to_shavis(self):
        has_box = bool(
            self.canvas.sel_rect_item
            and self.canvas.sel_rect_item.isVisible()
            and self.canvas.sel_rect_item.rect().width() >= 10
            and self.canvas.sel_rect_item.rect().height() >= 10
        )
        if has_box:
            rect = self.canvas.sel_rect_item.rect()
        elif self.canvas.pixmap_item is not None and (self.canvas.has_ink_on_page() or self.canvas.doc is not None):
            rect = self.canvas.pixmap_item.boundingRect()
        else:
            self.analytics.append("[ERR] Load a PDF/scan, or drag a box over a diagram/formula first.")
            return
        try:
            img = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            painter = QPainter(img)
            was_vis = bool(self.canvas.sel_rect_item and self.canvas.sel_rect_item.isVisible())
            if self.canvas.sel_rect_item:
                self.canvas.sel_rect_item.hide()
            self.canvas.scene.render(painter, target=QRectF(img.rect()), source=rect)
            if was_vis and self.canvas.sel_rect_item:
                self.canvas.sel_rect_item.show()
            painter.end()

            save_path = os.path.join(tempfile.gettempdir(), "shavis_visual_extract.jpg")
            img.save(save_path, "JPEG", quality=100)
            self.save_learning_snapshot()
            self._write_ui_bridge({
                "id": uuid.uuid4().hex[:10],
                "type": "learning_image",
                "path": save_path,
                "ts": time.time(),
            })
            QApplication.clipboard().setText(f"[ATTACH_FILE] {save_path}")
            self.analytics.append("[SYNC] Annotated formula/page image attached to SHAVIS SI File Drop!")
        except Exception as e:
            self.analytics.append(f"[ERR] Image sync failed: {e}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = LearningDashboard()
    win.show()
    sys.exit(app.exec())
