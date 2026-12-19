"""
SHAVIS SI Skill Store — Curated Viral & Famous GitHub Tools, 3,780+ SKILL.md
playbooks, 5,220+ OpenClaw marketplace entries, GitHub/ZIP importer, and
live AI-sync hooks (install or enable skills via voice/chat or 1-click UI).
"""
from __future__ import annotations

import threading
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget,
    QVBoxLayout, QWidget,
)

from core.skill_engine import CATEGORIES, get_engine


class SkillsHubOverlay(QWidget):
    closed = pyqtSignal()
    activate_requested = pyqtSignal(str, str)  # slug, name
    _import_done = pyqtSignal(int, str)
    _gh_search_done = pyqtSignal(list, str)

    def __init__(self, palette: dict, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._p = palette
        self._eng = get_engine()
        self._page = 0
        self._page_size = 24
        self._total = 0

        bg = palette.get("DARK", "#050d16")
        pri = palette.get("PRI", "#00d4ff")
        pri_dim = palette.get("PRI_DIM", "#0e86a8")
        pri_gho = palette.get("PRI_GHO", "#09283c")
        border = palette.get("BORDER_B", "#1f5a7a")
        panel2 = palette.get("PANEL2", "#0a1828")
        txt = palette.get("TEXT", "#c7eefc")
        txt_med = palette.get("TEXT_MED", "#7bbad0")
        white = palette.get("WHITE", "#eef9ff")

        self.setStyleSheet(f"""
            SkillsHubOverlay {{
                background: rgba(5, 13, 22, 250);
                border: 1px solid {border};
                border-top: 2px solid {pri};
                border-radius: 16px;
            }}
            QLabel {{ background: transparent; color: {txt}; border: none; }}
            QLineEdit, QPlainTextEdit, QComboBox {{
                background: {bg}; color: {white};
                border: 1px solid {border}; border-radius: 8px; padding: 7px 10px;
                font-family: 'Segoe UI', system-ui, sans-serif; font-size: 12px;
            }}
            QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
                border: 1px solid {pri};
            }}
            QPushButton {{
                background: {panel2}; color: {pri};
                border: 1px solid {border}; border-radius: 8px; padding: 6px 12px;
                font-family: 'Segoe UI', system-ui, sans-serif;
                font-weight: 600; font-size: 11px;
            }}
            QPushButton:hover {{
                background: {pri_gho}; border-color: {pri}; color: {white};
            }}
            QScrollArea {{ background: transparent; border: none; }}
            QScrollBar:vertical {{ background: transparent; width: 7px; margin: 2px; }}
            QScrollBar::handle:vertical {{ background: {border}; border-radius: 3px; min-height: 24px; }}
            QScrollBar::handle:vertical:hover {{ background: {pri}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(10)

        # Header
        hdr_row = QHBoxLayout()
        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(2)
        title_line = QHBoxLayout()
        self._hdr_lbl = QLabel("🔥 SHAVIS SI SKILL & GITHUB STORE")
        self._hdr_lbl.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        self._hdr_lbl.setStyleSheet(f"color: {white};")
        title_line.addWidget(self._hdr_lbl)

        self._stats_lbl = QLabel("")
        self._stats_lbl.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        self._stats_lbl.setStyleSheet(
            f"color: #10f0a0; background: rgba(16, 240, 160, 0.10); "
            f"border: 1px solid rgba(16, 240, 160, 0.35); border-radius: 10px; "
            f"padding: 2px 10px; margin-left: 8px;"
        )
        title_line.addWidget(self._stats_lbl)
        title_line.addStretch()
        hdr_col.addLayout(title_line)

        voice_hint = QLabel(
            '💬 Voice & Chat Ready: Say "Install Playwright", "Install MarkItDown", or paste any GitHub URL'
        )
        voice_hint.setFont(QFont("Segoe UI", 9))
        voice_hint.setStyleSheet(f"color: {txt_med};")
        hdr_col.addWidget(voice_hint)
        hdr_row.addLayout(hdr_col, stretch=1)

        close_btn = QPushButton("✕  CLOSE")
        close_btn.setFixedHeight(32)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self._close)
        hdr_row.addWidget(close_btn)
        root.addLayout(hdr_row)

        # Mode tabs
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self._tab_btns: list[QPushButton] = []
        for idx, title in enumerate([
            "🔥 VIRAL && GITHUB",
            "⚡ ALL SKILLS",
            "🌐 OPENCLAW STORE",
            "⬇ GITHUB / ZIP",
            "✚ CREATE",
        ]):
            b = QPushButton(title)
            b.setCheckable(True)
            b.setFixedHeight(32)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=idx: self._switch_tab(i))
            tab_row.addWidget(b)
            self._tab_btns.append(b)
        tab_row.addStretch()
        root.addLayout(tab_row)

        self._stack = QStackedWidget()
        root.addWidget(self._stack, stretch=1)

        self._stack.addWidget(self._build_viral_tab(panel2, border, pri, txt_med, white))
        self._stack.addWidget(self._build_installed_tab(panel2, border, pri, txt_med, white))
        self._stack.addWidget(self._build_marketplace_tab(panel2, border, pri, txt_med, white))
        self._stack.addWidget(self._build_import_tab(panel2, border, pri, pri_dim, txt_med))
        self._stack.addWidget(self._build_create_tab())

        # Shared Playbook Inspector Drawer
        self._preview_box = QFrame()
        self._preview_box.setStyleSheet(
            f"QFrame {{ background: {panel2}; border: 1px solid {pri}; border-radius: 10px; }}"
        )
        p_lay = QVBoxLayout(self._preview_box)
        p_lay.setContentsMargins(12, 8, 12, 8)
        ph = QHBoxLayout()
        self._prev_title = QLabel("PLAYBOOK")
        self._prev_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self._prev_title.setStyleSheet(f"color: {pri};")
        ph.addWidget(self._prev_title)
        ph.addStretch()
        hb = QPushButton("HIDE")
        hb.setCursor(Qt.CursorShape.PointingHandCursor)
        hb.clicked.connect(self._preview_box.hide)
        ph.addWidget(hb)
        p_lay.addLayout(ph)
        self._prev_txt = QPlainTextEdit()
        self._prev_txt.setReadOnly(True)
        self._prev_txt.setMaximumHeight(140)
        p_lay.addWidget(self._prev_txt)
        self._preview_box.hide()
        root.addWidget(self._preview_box)

        self._status_lbl = QLabel(
            "Top famous open-source GitHub & viral AI agent tools pinned first. Ask SHAVIS aloud to install or run any skill."
        )
        self._status_lbl.setFont(QFont("Consolas", 8))
        self._status_lbl.setStyleSheet(f"color: {txt_med};")
        root.addWidget(self._status_lbl)

        self._import_done.connect(self._on_import_finished)
        self._gh_search_done.connect(self._on_gh_search_finished)
        self._refresh_stats()
        self._switch_tab(0)
        self._load_viral()
        self._load_installed()

    def refresh_store(self) -> None:
        """Called live when SHAVIS AI installs/enables a skill via voice or chat."""
        self._refresh_stats()
        self._load_viral()
        self._load_installed()

    def _close(self):
        self.hide()
        self.closed.emit()

    def _refresh_stats(self):
        st = self._eng.stats()
        self._stats_lbl.setText(
            f"★ TOP GITHUB · {st['total']:,} SKILLS · {st['marketplace']:,} OPENCLAW"
        )

    def _switch_tab(self, idx: int):
        self._stack.setCurrentIndex(idx)
        pri = self._p.get("PRI", "#00d4ff")
        pri_gho = self._p.get("PRI_GHO", "#09283c")
        border = self._p.get("BORDER_B", "#1f5a7a")
        panel2 = self._p.get("PANEL2", "#0a1828")
        for i, b in enumerate(self._tab_btns):
            active = i == idx
            b.setChecked(active)
            b.setStyleSheet(
                f"background: {pri_gho if active else panel2}; "
                f"color: {'#ffffff' if active else pri}; "
                f"border: 1px solid {pri if active else border}; "
                f"border-radius: 8px; padding: 6px 14px; font-weight: 700;"
            )
        if idx == 0:
            self._load_viral()
        elif idx == 1:
            self._load_installed()
        elif idx == 2 and self._mkt_lay.count() <= 1:
            self._load_marketplace()

    # ── Tab 0: Viral & Famous GitHub Tools Spotlight ─────────────────────────
    def _build_viral_tab(self, panel2, border, pri, txt_med, white) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        self._v_q = QLineEdit()
        self._v_q.setPlaceholderText("🔥 Filter top viral & GitHub tools (ollama, playwright, yt-dlp, markitdown, n8n, shadcn...)")
        self._v_q.textChanged.connect(self._load_viral)
        bar.addWidget(self._v_q, stretch=2)

        self._v_cat = QComboBox()
        self._v_cat.addItems(CATEGORIES)
        self._v_cat.currentTextChanged.connect(self._load_viral)
        bar.addWidget(self._v_cat)
        lay.addLayout(bar)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        cont = QWidget()
        self._viral_lay = QVBoxLayout(cont)
        self._viral_lay.setContentsMargins(0, 0, 6, 0)
        self._viral_lay.setSpacing(8)
        self._viral_lay.addStretch()
        sc.setWidget(cont)
        lay.addWidget(sc, stretch=1)
        return w

    def _load_viral(self):
        self._clear_layout(self._viral_lay)
        q = self._v_q.text().strip() if hasattr(self, "_v_q") else ""
        cat = self._v_cat.currentText() if hasattr(self, "_v_cat") else "All"
        rows = self._eng.get_featured(query=q, category=cat, limit=40)

        panel2 = self._p.get("PANEL2", "#0a1828")
        border = self._p.get("BORDER", "#12354a")
        pri = self._p.get("PRI", "#00d4ff")
        txt_med = self._p.get("TEXT_MED", "#7bbad0")
        white = self._p.get("WHITE", "#eef9ff")

        if not rows:
            empty = QLabel("No featured GitHub tools matched that filter — check 'ALL SKILLS' or 'OPENCLAW STORE'.")
            empty.setStyleSheet(f"color: {txt_med}; padding: 18px;")
            self._viral_lay.insertWidget(0, empty)
            return

        for item in rows:
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background: rgba(10, 24, 40, 210); border: 1px solid {border}; border-radius: 10px; }}"
                f"QFrame:hover {{ border-color: {pri}; background: rgba(12, 32, 52, 235); }}"
            )
            cl = QHBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(10)

            info_w = QWidget()
            info_w.setStyleSheet("background: transparent;")
            info = QVBoxLayout(info_w)
            info.setContentsMargins(0, 0, 0, 0)
            info.setSpacing(4)
            top = QHBoxLayout()
            top.setSpacing(6)
            nm = QLabel(item["name"])
            nm.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            nm.setStyleSheet(f"color: {white};")
            top.addWidget(nm)

            stars = item.get("stars") or 0
            if stars:
                st_lbl = QLabel(f"★ {stars // 1000}K+")
                st_lbl.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                st_lbl.setStyleSheet(
                    "color: #ffd147; background: rgba(255, 209, 71, 0.12); "
                    "border: 1px solid rgba(255, 209, 71, 0.4); border-radius: 8px; padding: 1px 6px;"
                )
                top.addWidget(st_lbl)

            repo = item.get("repo") or item["source"]
            repo_lbl = QLabel(f"{repo} · {item['category']}")
            repo_lbl.setFont(QFont("Consolas", 8))
            repo_lbl.setStyleSheet(f"color: {pri};")
            top.addWidget(repo_lbl)
            top.addStretch()
            info.addLayout(top)

            desc = QLabel(item["description"][:150])
            desc.setWordWrap(True)
            desc.setFont(QFont("Segoe UI", 9))
            desc.setStyleSheet(f"color: {txt_med};")
            info.addWidget(desc)
            cl.addWidget(info_w, stretch=1)

            btn_act = QPushButton("⚡ USE")
            btn_act.setFixedWidth(74)
            btn_act.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_act.setStyleSheet(
                f"QPushButton {{ background: rgba(0, 212, 255, 0.14); color: {white}; border: 1px solid {pri}; border-radius: 8px; padding: 6px 8px; }}"
                f"QPushButton:hover {{ background: {pri}; color: #03080e; }}"
            )
            btn_act.clicked.connect(lambda _=False, s=item["slug"], n=item["name"]: self._activate_skill(s, n))
            cl.addWidget(btn_act)

            btn_view = QPushButton("📖 VIEW")
            btn_view.setFixedWidth(76)
            btn_view.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_view.clicked.connect(lambda _=False, s=item["slug"]: self._view_skill(s))
            cl.addWidget(btn_view)

            en = bool(item.get("enabled", 1))
            btn_tog = QPushButton("ON" if en else "OFF")
            btn_tog.setFixedWidth(44)
            btn_tog.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_tog.setStyleSheet(
                f"color: {'#10f0a0' if en else '#ff4769'}; border-color: {'rgba(16,240,160,0.45)' if en else 'rgba(255,71,105,0.45)'};"
            )
            btn_tog.clicked.connect(lambda _=False, s=item["slug"], cur=en: self._toggle_skill(s, not cur))
            cl.addWidget(btn_tog)

            self._viral_lay.insertWidget(self._viral_lay.count() - 1, card)

    # ── Tab 1: Installed Skills (Ranked Famous/Custom First) ─────────────────
    def _build_installed_tab(self, panel2, border, pri, txt_med, white) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        self._q_in = QLineEdit()
        self._q_in.setPlaceholderText("🔍 Search 3,780+ skills (jobs, whatsapp, react, pdf, docker, python, finance...)")
        self._q_in.textChanged.connect(self._on_search_changed)
        bar.addWidget(self._q_in, stretch=2)

        self._cat_box = QComboBox()
        self._cat_box.addItems(CATEGORIES)
        self._cat_box.currentTextChanged.connect(self._on_search_changed)
        bar.addWidget(self._cat_box)

        self._src_box = QComboBox()
        self._src_box.addItems(["All Sources", "Anthropic", "Claude Code", "Claude/OpenCode", "OpenClaw", "GitHub", "Custom"])
        self._src_box.currentTextChanged.connect(self._on_search_changed)
        bar.addWidget(self._src_box)
        lay.addLayout(bar)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        cont = QWidget()
        self._cards_lay = QVBoxLayout(cont)
        self._cards_lay.setContentsMargins(0, 0, 6, 0)
        self._cards_lay.setSpacing(7)
        self._cards_lay.addStretch()
        self._scroll.setWidget(cont)
        lay.addWidget(self._scroll, stretch=1)

        pg = QHBoxLayout()
        self._prev_pg = QPushButton("◀ PREV")
        self._prev_pg.clicked.connect(lambda: self._go_page(-1))
        self._pg_lbl = QLabel("Page 1")
        self._pg_lbl.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        self._next_pg = QPushButton("NEXT ▶")
        self._next_pg.clicked.connect(lambda: self._go_page(1))
        pg.addWidget(self._prev_pg)
        pg.addStretch()
        pg.addWidget(self._pg_lbl)
        pg.addStretch()
        pg.addWidget(self._next_pg)
        lay.addLayout(pg)
        return w

    def _on_search_changed(self):
        self._page = 0
        self._load_installed()

    def _go_page(self, delta: int):
        max_pg = max(0, (self._total - 1) // self._page_size)
        self._page = max(0, min(max_pg, self._page + delta))
        self._load_installed()

    def _clear_layout(self, layout: QVBoxLayout):
        while layout.count() > 1:
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _load_installed(self):
        self._clear_layout(self._cards_lay)
        q = self._q_in.text().strip()
        cat = self._cat_box.currentText()
        src_raw = self._src_box.currentText()
        src = "All" if src_raw.startswith("All") else src_raw
        res = self._eng.search(q, category=cat, source=src, limit=self._page_size, offset=self._page * self._page_size)
        self._total = res["total"]
        max_pg = max(1, (self._total + self._page_size - 1) // self._page_size)
        self._pg_lbl.setText(f"Page {self._page + 1} / {max_pg}  ({self._total:,} matches)")
        self._prev_pg.setEnabled(self._page > 0)
        self._next_pg.setEnabled((self._page + 1) < max_pg)

        border = self._p.get("BORDER", "#12354a")
        pri = self._p.get("PRI", "#00d4ff")
        txt_med = self._p.get("TEXT_MED", "#7bbad0")
        white = self._p.get("WHITE", "#eef9ff")

        for item in res["items"]:
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background: rgba(10, 24, 40, 195); border: 1px solid {border}; border-radius: 10px; }}"
                f"QFrame:hover {{ border-color: {pri}; }}"
            )
            cl = QHBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(10)

            info_w = QWidget()
            info_w.setStyleSheet("background: transparent;")
            info = QVBoxLayout(info_w)
            info.setContentsMargins(0, 0, 0, 0)
            info.setSpacing(2)
            top = QHBoxLayout()
            nm = QLabel(item["name"])
            nm.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            nm.setStyleSheet(f"color: {white};")
            top.addWidget(nm)

            stars = item.get("stars") or 0
            badge_txt = f"[{item['source']} · {item['category']}]"
            if stars:
                badge_txt = f"★ {stars // 1000}K+  " + badge_txt
            badge = QLabel(badge_txt)
            badge.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
            badge.setStyleSheet(f"color: {'#ffd147' if stars else pri};")
            top.addWidget(badge)
            top.addStretch()
            info.addLayout(top)

            desc = QLabel(item["description"][:145])
            desc.setWordWrap(True)
            desc.setFont(QFont("Segoe UI", 9))
            desc.setStyleSheet(f"color: {txt_med};")
            info.addWidget(desc)
            cl.addWidget(info_w, stretch=1)

            btn_act = QPushButton("⚡ USE")
            btn_act.setFixedWidth(74)
            btn_act.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_act.clicked.connect(lambda _=False, s=item["slug"], n=item["name"]: self._activate_skill(s, n))
            cl.addWidget(btn_act)

            btn_view = QPushButton("📖 VIEW")
            btn_view.setFixedWidth(76)
            btn_view.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_view.clicked.connect(lambda _=False, s=item["slug"]: self._view_skill(s))
            cl.addWidget(btn_view)

            en = bool(item.get("enabled", 1))
            btn_tog = QPushButton("ON" if en else "OFF")
            btn_tog.setFixedWidth(44)
            btn_tog.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_tog.setStyleSheet(
                f"color: {'#10f0a0' if en else '#ff4769'}; border-color: {'rgba(16,240,160,0.45)' if en else 'rgba(255,71,105,0.45)'};"
            )
            btn_tog.clicked.connect(lambda _=False, s=item["slug"], cur=en: self._toggle_skill(s, not cur))
            cl.addWidget(btn_tog)

            self._cards_lay.insertWidget(self._cards_lay.count() - 1, card)

    def _activate_skill(self, slug: str, name: str):
        self._eng.set_enabled(slug, True)
        self.activate_requested.emit(slug, name)
        self._close()

    def _view_skill(self, slug: str):
        sk = self._eng.get_skill(slug)
        if sk:
            self._prev_title.setText(f"📖 {sk['name']}  [{sk['source']} · {sk['category']}]")
            self._prev_txt.setPlainText(sk["body"][:8000])
            self._preview_box.show()

    def _toggle_skill(self, slug: str, state: bool):
        self._eng.set_enabled(slug, state)
        self._load_viral()
        self._load_installed()

    # ── Tab 2: OpenClaw Store (1-click smart install) ────────────────────────
    def _build_marketplace_tab(self, panel2, border, pri, txt_med, white) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        self._mkt_q = QLineEdit()
        self._mkt_q.setPlaceholderText("🔍 Search 5,220+ OpenClaw community skills (github, browser, playwright, whatsapp, jobs...)")
        self._mkt_q.returnPressed.connect(self._load_marketplace)
        bar.addWidget(self._mkt_q, stretch=1)
        go = QPushButton("SEARCH")
        go.clicked.connect(self._load_marketplace)
        bar.addWidget(go)
        lay.addLayout(bar)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        cont = QWidget()
        self._mkt_lay = QVBoxLayout(cont)
        self._mkt_lay.setContentsMargins(0, 0, 6, 0)
        self._mkt_lay.setSpacing(7)
        self._mkt_lay.addStretch()
        sc.setWidget(cont)
        lay.addWidget(sc, stretch=1)
        return w

    def _load_marketplace(self):
        self._clear_layout(self._mkt_lay)
        rows = self._eng.search_marketplace(self._mkt_q.text().strip(), limit=45)
        border = self._p.get("BORDER", "#12354a")
        pri = self._p.get("PRI", "#00d4ff")
        txt_med = self._p.get("TEXT_MED", "#7bbad0")
        white = self._p.get("WHITE", "#eef9ff")

        for r in rows:
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background: rgba(10, 24, 40, 195); border: 1px solid {border}; border-radius: 10px; }}"
                f"QFrame:hover {{ border-color: {pri}; }}"
            )
            cl = QHBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            info = QVBoxLayout()
            t = QLabel(f"{r['name']}   [{r['category']}]")
            t.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            t.setStyleSheet(f"color: {white};")
            info.addWidget(t)
            d = QLabel(r["description"][:155])
            d.setWordWrap(True)
            d.setStyleSheet(f"color: {txt_med};")
            info.addWidget(d)
            cl.addLayout(info, stretch=1)

            imp = QPushButton("⬇ INSTALL")
            imp.setCursor(Qt.CursorShape.PointingHandCursor)
            imp.clicked.connect(lambda _=False, nm=r["name"], u=r["url"]: self._run_smart_install(nm, u))
            cl.addWidget(imp)
            self._mkt_lay.insertWidget(self._mkt_lay.count() - 1, card)

    def _run_smart_install(self, name: str, url: str):
        self._status_lbl.setText(f"Installing '{name}'...")
        def _bg():
            try:
                res = self._eng.install_by_query(query=name, source_url=url)
                cnt = int(res.get("count", 1) if res.get("ok") else 0)
                msg = res.get("message", f"Installed {name}")
            except Exception as e:
                cnt, msg = 0, f"Install failed: {e}"
            self._import_done.emit(cnt, msg)
        threading.Thread(target=_bg, daemon=True).start()

    # ── Tab 3: GitHub / ZIP / Local Importer ────────────────────────────────
    def _build_import_tab(self, panel2, border, pri, pri_dim, txt_med) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 8, 4, 4)
        lay.setSpacing(12)

        lbl = QLabel("Import SKILL.md packs from any GitHub repo (e.g. `owner/repo` or URL), OpenClaw, ZIP, or local folder:")
        lbl.setWordWrap(True)
        lbl.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        lay.addWidget(lbl)

        url_row = QHBoxLayout()
        self._imp_url = QLineEdit()
        self._imp_url.setPlaceholderText("https://github.com/owner/repo  or  owner/repo  or raw SKILL.md URL...")
        url_row.addWidget(self._imp_url, stretch=1)
        b_url = QPushButton("⬇ IMPORT FROM URL")
        b_url.setCursor(Qt.CursorShape.PointingHandCursor)
        b_url.clicked.connect(lambda: self._run_import(self._imp_url.text()))
        url_row.addWidget(b_url)
        lay.addLayout(url_row)

        local_row = QHBoxLayout()
        b_file = QPushButton("📄 Import SKILL.md File...")
        b_file.clicked.connect(self._pick_md)
        b_dir = QPushButton("📁 Import Skills Folder...")
        b_dir.clicked.connect(self._pick_folder)
        b_zip = QPushButton("📦 Import .ZIP Bundle...")
        b_zip.clicked.connect(self._pick_zip)
        local_row.addWidget(b_file)
        local_row.addWidget(b_dir)
        local_row.addWidget(b_zip)
        lay.addLayout(local_row)

        q_lbl = QLabel("🔍 Live GitHub Skill & MCP Discovery:")
        q_lbl.setStyleSheet(f"color: {pri}; font-weight: bold;")
        lay.addWidget(q_lbl)

        gh_row = QHBoxLayout()
        self._gh_q = QLineEdit()
        self._gh_q.setPlaceholderText("Search live GitHub repos (e.g. mcp server, whatsapp, finance, scraping, coding)...")
        self._gh_q.returnPressed.connect(self._run_gh_search)
        gh_row.addWidget(self._gh_q, stretch=1)
        b_gh = QPushButton("🔎 SEARCH GITHUB")
        b_gh.setCursor(Qt.CursorShape.PointingHandCursor)
        b_gh.clicked.connect(self._run_gh_search)
        gh_row.addWidget(b_gh)
        lay.addLayout(gh_row)

        gh_sc = QScrollArea()
        gh_sc.setWidgetResizable(True)
        gh_sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        gh_cont = QWidget()
        self._gh_lay = QVBoxLayout(gh_cont)
        self._gh_lay.setContentsMargins(0, 0, 6, 0)
        self._gh_lay.setSpacing(6)
        self._gh_lay.addStretch()
        gh_sc.setWidget(gh_cont)
        lay.addWidget(gh_sc, stretch=1)

        packs_lbl = QLabel("🔥 Famous GitHub Skill Packs (1-Click Live Sync):")
        packs_lbl.setStyleSheet(f"color: {pri}; font-weight: bold;")
        lay.addWidget(packs_lbl)
        pack_grid = QHBoxLayout()
        pack_grid.setSpacing(6)
        for label, url in [
            ("Anthropic Skills", "https://github.com/anthropics/skills"),
            ("Obra Superpowers", "https://github.com/obra/superpowers"),
            ("Awesome Claude", "https://github.com/ComposioHQ/awesome-claude-skills"),
            ("Obsidian Skills", "https://github.com/kepano/obsidian-skills"),
            ("MCP Servers", "https://github.com/modelcontextprotocol/servers"),
        ]:
            btn = QPushButton(f"⬇ {label}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, u=url: self._run_import(u))
            pack_grid.addWidget(btn)
        lay.addLayout(pack_grid)
        return w

    def _run_gh_search(self):
        q = self._gh_q.text().strip()
        if not q:
            self._status_lbl.setText("Enter a keyword to search live GitHub skill/tool repositories.")
            return
        self._status_lbl.setText(f"Searching GitHub for '{q}'...")
        def _bg():
            rows = self._eng.search_github_live(q, limit=12)
            msg = f"Found {len(rows)} GitHub repositories for '{q}'." if rows else f"No live GitHub matches found (or rate-limited) for '{q}'."
            self._gh_search_done.emit(rows, msg)
        threading.Thread(target=_bg, daemon=True).start()

    def _on_gh_search_finished(self, rows: list, msg: str):
        self._status_lbl.setText(msg)
        self._clear_layout(self._gh_lay)
        border = self._p.get("BORDER", "#12354a")
        pri = self._p.get("PRI", "#00d4ff")
        txt_med = self._p.get("TEXT_MED", "#7bbad0")
        white = self._p.get("WHITE", "#eef9ff")
        for r in rows:
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background: rgba(10, 24, 40, 195); border: 1px solid {border}; border-radius: 10px; }}"
                f"QFrame:hover {{ border-color: {pri}; }}"
            )
            cl = QHBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            info = QVBoxLayout()
            stars = int(r.get("stars") or 0)
            st_s = f"★ {stars/1000:.1f}K" if stars >= 1000 else f"★ {stars}"
            t = QLabel(f"{r['name']}   [{st_s} · {r['category']}]")
            t.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            t.setStyleSheet(f"color: {white};")
            info.addWidget(t)
            d = QLabel(r["description"][:145])
            d.setWordWrap(True)
            d.setStyleSheet(f"color: {txt_med};")
            info.addWidget(d)
            cl.addLayout(info, stretch=1)
            imp = QPushButton("⬇ INSTALL REPO")
            imp.setCursor(Qt.CursorShape.PointingHandCursor)
            imp.clicked.connect(lambda _=False, u=r["url"]: self._run_import(u))
            cl.addWidget(imp)
            self._gh_lay.insertWidget(self._gh_lay.count() - 1, card)

    def _pick_md(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select SKILL.md", "", "Markdown (*.md);;All Files (*.*)")
        if p:
            self._run_import(p)

    def _pick_folder(self):
        p = QFileDialog.getExistingDirectory(self, "Select Skills Folder")
        if p:
            self._run_import(p)

    def _pick_zip(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Skills ZIP", "", "ZIP Archives (*.zip)")
        if p:
            self._run_import(p)

    def _run_import(self, src: str):
        src = (src or "").strip()
        if not src:
            return
        self._status_lbl.setText(f"Importing from {src}...")
        def _bg():
            try:
                res = self._eng.install_by_query(query=src, source_url=src)
                cnt = int(res.get("count", 0))
                msg = res.get("message", "Done.")
            except Exception as e:
                cnt, msg = 0, f"Import failed: {e}"
            self._import_done.emit(cnt, msg)
        threading.Thread(target=_bg, daemon=True).start()

    def _on_import_finished(self, cnt: int, msg: str):
        self._status_lbl.setText(msg)
        self._refresh_stats()
        if cnt > 0:
            self._load_viral()
            self._load_installed()

    # ── Tab 4: Create Custom Skill ──────────────────────────────────────────
    def _build_create_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 10, 4, 4)
        lay.setSpacing(8)

        row = QHBoxLayout()
        self._new_name = QLineEdit()
        self._new_name.setPlaceholderText("Skill name (e.g. cold-email-closer)")
        self._new_cat = QComboBox()
        self._new_cat.addItems([c for c in CATEGORIES if c != "All"])
        row.addWidget(self._new_name, stretch=2)
        row.addWidget(self._new_cat, stretch=1)
        lay.addLayout(row)

        self._new_desc = QLineEdit()
        self._new_desc.setPlaceholderText("When should SHAVIS use this skill?")
        lay.addWidget(self._new_desc)

        self._new_body = QPlainTextEdit()
        self._new_body.setPlaceholderText("# Step-by-step instructions, tone, tools to use, and output format...")
        lay.addWidget(self._new_body, stretch=1)

        save_btn = QPushButton("✚ SAVE SKILL.md & INDEX")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._save_custom_skill)
        lay.addWidget(save_btn)
        return w

    def _save_custom_skill(self):
        nm = self._new_name.text().strip()
        desc = self._new_desc.text().strip()
        body = self._new_body.toPlainText().strip()
        cat = self._new_cat.currentText()
        if not nm or not body:
            self._status_lbl.setText("Skill name and instructions are required.")
            return
        rec = self._eng.create_skill(nm, cat, desc or nm, body)
        self._new_name.clear()
        self._new_desc.clear()
        self._new_body.clear()
        self.refresh_store()
        self._switch_tab(1)
        self._status_lbl.setText(f"Created custom skill '{rec['name']}' under {rec['category']}.")
