"""Draw a PDF with Qt, which is here anyway: real text in every script, no other program."""
from __future__ import annotations

from pathlib import Path

STYLE = ("body { font-size: 11pt; } h1 { font-size: 20pt; } h2 { font-size: 15pt; } h3 { font-size: 12pt; }"
         " p, li { line-height: 130%; } th { text-align: left; }")


def write(html: str, path: Path, title: str = "") -> None:
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPdfWriter, QTextDocument

    from .app import ensure_qapp

    ensure_qapp()
    doc = QTextDocument()
    font = QFont()
    font.setFamilies(["Segoe UI", "Helvetica Neue", "Noto Sans", "Nirmala UI", "Noto Sans Devanagari", "DejaVu Sans"])
    font.setPointSize(11)
    doc.setDefaultFont(font)
    doc.setDefaultStyleSheet(STYLE)
    doc.setHtml(html)
    w = QPdfWriter(str(path))
    w.setTitle(title)
    w.setCreator("")
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait, QMarginsF(0, 0, 0, 0),      # print_ leaves 2 cm itself
                                QPageLayout.Unit.Millimeter))
    doc.print_(w)
    del w                                    # closes the file
