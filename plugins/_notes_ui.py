"""
Cyberpunk Smart Notes Dashboard for SHAVIS.
"""

import sys
import json
import time
from pathlib import Path
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QListWidget, QListWidgetItem, QPushButton, QTextEdit, QComboBox
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

NOTES_FILE = Path(__file__).resolve().parent / "notes_data.json"

class NotesHUD(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SHAVIS — Smart Notes Cyber Deck")
        self.resize(600, 580)
        self.setStyleSheet("""
            QWidget {
                background-color: #010c14;
                color: #cceeff;
                font-family: 'Segoe UI', 'Courier New', sans-serif;
            }
            QLineEdit, QComboBox {
                background-color: #021824;
                border: 1px solid #00d4ff;
                border-radius: 4px;
                color: #00d4ff;
                padding: 6px;
                font-size: 13px;
            }
            QListWidget {
                background-color: #01131f;
                border: 1px solid #0d3347;
                border-radius: 4px;
                padding: 4px;
            }
            QListWidget::item {
                border-bottom: 1px solid #0d3347;
                padding: 8px;
                color: #8ab4f8;
            }
            QListWidget::item:selected {
                background-color: #002b40;
                color: #00d4ff;
                border: 1px solid #00d4ff;
                border-radius: 4px;
            }
            QPushButton {
                background-color: #021a29;
                color: #00d4ff;
                border: 1px solid #0f4060;
                border-radius: 4px;
                padding: 6px 14px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #003652;
                border-color: #00d4ff;
            }
            QTextEdit {
                background-color: #021824;
                border: 1px solid #0d3347;
                border-radius: 4px;
                color: #ffffff;
                font-family: 'Courier New', monospace;
                font-size: 13px;
                padding: 6px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        # Header
        hdr = QLabel("📝 SMART NOTES CYBER DECK")
        hdr.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        hdr.setStyleSheet("color: #00d4ff; margin-bottom: 2px;")
        layout.addWidget(hdr)

        # Search Bar
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("🔍 Search notes by keyword or tag...")
        self.search_bar.textChanged.connect(self.filter_notes)
        layout.addWidget(self.search_bar)

        # Split: List & Editor
        split_layout = QHBoxLayout()
        self.notes_list = QListWidget()
        self.notes_list.setFixedWidth(220)
        self.notes_list.itemClicked.connect(self.load_selected_note)
        split_layout.addWidget(self.notes_list)

        right_box = QVBoxLayout()
        self.tag_input = QLineEdit()
        self.tag_input.setPlaceholderText("Tag / Category (e.g. WORK, IDEA, CODE)")
        right_box.addWidget(self.tag_input)

        self.editor = QTextEdit()
        self.editor.setPlaceholderText("Type your note content here...")
        right_box.addWidget(self.editor)
        split_layout.addLayout(right_box)

        layout.addLayout(split_layout)

        # Button Row
        btn_row = QHBoxLayout()
        self.btn_new = QPushButton("✚ NEW NOTE")
        self.btn_new.clicked.connect(self.new_note)
        btn_row.addWidget(self.btn_new)

        self.btn_save = QPushButton("💾 SAVE NOTE")
        self.btn_save.clicked.connect(self.save_note)
        btn_row.addWidget(self.btn_save)

        self.btn_delete = QPushButton("🗑 DELETE")
        self.btn_delete.clicked.connect(self.delete_note)
        btn_row.addWidget(self.btn_delete)

        layout.addLayout(btn_row)

        self.notes = []
        self.current_note_id = None
        self.load_notes_from_disk()

    def load_notes_from_disk(self):
        if NOTES_FILE.exists():
            try:
                with open(NOTES_FILE, "r", encoding="utf-8") as f:
                    self.notes = json.load(f)
            except Exception:
                self.notes = []
        self.render_list(self.notes)

    def render_list(self, items):
        self.notes_list.clear()
        for n in reversed(items):
            title = f"[{n.get('tag', 'GEN')}] {n.get('content', '')[:25]}..."
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, n.get("id"))
            self.notes_list.addItem(item)

    def filter_notes(self, text):
        if not text.strip():
            self.render_list(self.notes)
            return
        q = text.lower()
        matched = [n for n in self.notes if q in n.get("content", "").lower() or q in n.get("tag", "").lower()]
        self.render_list(matched)

    def load_selected_note(self, item):
        nid = item.data(Qt.ItemDataRole.UserRole)
        note = next((n for n in self.notes if n.get("id") == nid), None)
        if note:
            self.current_note_id = note.get("id")
            self.tag_input.setText(note.get("tag", ""))
            self.editor.setPlainText(note.get("content", ""))

    def new_note(self):
        self.current_note_id = None
        self.tag_input.clear()
        self.editor.clear()
        self.editor.setFocus()

    def save_note(self):
        content = self.editor.toPlainText().strip()
        if not content:
            return
        tag = self.tag_input.text().strip().upper() or "GENERAL"
        
        if self.current_note_id:
            for n in self.notes:
                if n.get("id") == self.current_note_id:
                    n["content"] = content
                    n["tag"] = tag
                    n["timestamp"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    break
        else:
            new_id = int(time.time() * 1000)
            self.notes.append({
                "id": new_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "tag": tag,
                "content": content
            })
            self.current_note_id = new_id

        try:
            with open(NOTES_FILE, "w", encoding="utf-8") as f:
                json.dump(self.notes, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

        self.render_list(self.notes)

    def delete_note(self):
        if not self.current_note_id:
            return
        self.notes = [n for n in self.notes if n.get("id") != self.current_note_id]
        try:
            with open(NOTES_FILE, "w", encoding="utf-8") as f:
                json.dump(self.notes, f, indent=2, ensure_ascii=False)
        except Exception:
            pass
        self.new_note()
        self.render_list(self.notes)

def main():
    app = QApplication(sys.argv)
    hud = NotesHUD()
    hud.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
