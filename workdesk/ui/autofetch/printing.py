"""저장한 PDF·그림 파일을 프린터로 출력 (프린터는 한 번만 고름)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QMessageBox

RENDER_DPI = 200


def _pages(path: str):
    """파일의 쪽 그림들을 차례로 (PDF는 쪽마다, 그림 파일은 한 장)."""
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        from PySide6.QtPdf import QPdfDocument
        doc = QPdfDocument(None)
        doc.load(path)
        try:
            for i in range(doc.pageCount()):
                pt = doc.pagePointSize(i)
                size = QSize(max(int(pt.width() * RENDER_DPI / 72), 1), max(int(pt.height() * RENDER_DPI / 72), 1))
                yield doc.render(i, size)
        finally:
            doc.close()
    else:
        img = QImage(path)
        if not img.isNull():
            yield img


def print_files(paths: list[str], parent=None) -> int:
    """프린터를 고르게 한 뒤 모두 출력. 출력한 파일 수를 돌려준다."""
    paths = [p for p in paths if p and os.path.exists(p)]
    if not paths:
        QMessageBox.information(parent, "출력", "출력할 파일이 없습니다.")
        return 0
    try:
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        import PySide6.QtPdf  # noqa: F401 - PDF 읽기 구성요소 확인
    except ImportError:
        return _print_with_windows(paths, parent)
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    dlg = QPrintDialog(printer, parent)
    dlg.setWindowTitle(f"출력 — 파일 {len(paths)}개")
    if not dlg.exec():
        return 0
    painter = QPainter()
    if not painter.begin(printer):
        QMessageBox.warning(parent, "출력", "프린터를 시작하지 못했습니다.")
        return 0
    page_rect = painter.viewport()
    first = True
    done = 0
    try:
        for path in paths:
            any_page = False
            for img in _pages(path):
                if img.isNull():
                    continue
                if not first:
                    printer.newPage()
                first = False
                any_page = True
                size = img.size()
                size.scale(page_rect.size(), Qt.AspectRatioMode.KeepAspectRatio)
                painter.setViewport(page_rect.x(), page_rect.y(), size.width(), size.height())
                painter.setWindow(img.rect())
                painter.drawImage(0, 0, img)
                painter.setViewport(page_rect)
                painter.setWindow(0, 0, page_rect.width(), page_rect.height())
            done += 1 if any_page else 0
    finally:
        painter.end()
    return done


def _print_with_windows(paths: list[str], parent=None) -> int:
    """PDF 구성요소가 없을 때: Windows 기본 프로그램으로 출력."""
    if not sys.platform.startswith("win"):
        QMessageBox.information(parent, "출력", "이 컴퓨터에서는 바로 출력할 수 없습니다. 파일을 열어 출력해 주세요.")
        return 0
    n = 0
    for p in paths:
        try:
            os.startfile(p, "print")  # type: ignore[attr-defined]
            n += 1
        except OSError:
            pass
    return n
