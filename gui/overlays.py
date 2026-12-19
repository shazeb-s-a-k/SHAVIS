"""gui/overlays.py — Lightweight overlay base & wheel-safe combo helpers."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QWidget

from gui.widgets_lviii import FrameDecor


class _HudOverlay(QWidget):
    """Base for floating overlays centered over the HUD."""

    def hideEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            p.update(self.geometry())
        super().hideEvent(e)

    def closeEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            p.update(self.geometry())
        super().closeEvent(e)


class _ScrollSafeCombo(QComboBox):
    """A dropdown that ignores mouse-wheel until explicitly focused."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


def _framed(cls):
    original = cls.__init__

    def __init__(self, *args, **kwargs):
        original(self, *args, **kwargs)
        try:
            FrameDecor(self)
        except Exception as e:
            print(f"[HUD] frame not added to {cls.__name__}: {e}")

    __init__.__wrapped__ = original
    cls.__init__ = __init__
    return cls
