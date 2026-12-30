from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from jester_desktop.listing_export import Listings
from test_tools_window import qapp, win  # noqa: F401


def sample():
    return Listings((("Pune", "=1+2", "1 Hill Street, Pune", "www.google.com"),), 4)


def test_readback_incomplete_and_formula_never_executed(tmp_path):
    path = tmp_path / "report.xlsx"
    sample().write(path)
    book = load_workbook(path)
    assert book.active["B2"].value == "=1+2" and book.active["B2"].data_type == "s"
    assert "1 of 4 listings · incomplete" == book["Coverage"]["A1"].value
    book.close()
    with pytest.raises(FileExistsError):
        sample().write(path)
    with pytest.raises(ValueError):
        sample().write(path.with_suffix(".xlsm"))


def test_review_export_cancel_and_stale_results(win, tmp_path, monkeypatch):
    path = tmp_path / "Listings.xlsx"
    bg = SimpleNamespace(last_listings=sample())
    win.runner = SimpleNamespace(background=bg)
    win._parallel_state()
    assert win.export_listings.isEnabled()
    QTimer.singleShot(10, lambda: QApplication.activeModalWidget().reject())
    win.export_listings.click()
    assert not path.exists()

    def change(*args, **kwargs):
        bg.last_listings = sample()
        return str(path), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", change)
    QTimer.singleShot(10, lambda: QApplication.activeModalWidget().accept())
    win.export_listings.click()
    assert not path.exists() and "changed" in win.export_state.text()

    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(path), ""))
    QTimer.singleShot(10, lambda: QApplication.activeModalWidget().accept())
    win.export_listings.click()
    for _ in range(200):
        if not win.writing_listings:
            break
        QTest.qWait(20)
    assert path.is_file() and "Saved" in win.export_state.text()


def test_failed_worker_keeps_incomplete_label_even_at_target(tmp_path):
    path = tmp_path / "shortfall.xlsx"
    Listings(sample().rows, 1, incomplete=True).write(path)
    book = load_workbook(path)
    assert book["Coverage"]["A1"].value == "1 of 1 listings · incomplete"
    book.close()
