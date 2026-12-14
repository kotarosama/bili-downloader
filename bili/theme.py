from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap


LIGHT = dict(bg="#f2f6fb", sidebar="#f9fbfe", card="#ffffff", field="#f6f8fc", text="#17263d",
             muted="#54657d", border="#dce5ef", accent="#006ac5", hover="#0057a4", tint="#e7f3ff",
             selected="#005baf", danger="#a8243f", soft="#eaf0f7")
DARK = dict(bg="#111923", sidebar="#151f2c", card="#1a2737", field="#152131", text="#edf5ff",
            muted="#a9bbd0", border="#304156", accent="#1475ca", hover="#1263aa", tint="#203d59",
            selected="#9ed1ff", danger="#ff9db1", soft="#223246")


def style(c: dict, resources) -> str:
    check = (resources / "check.png").as_posix()
    chevron = (resources / ("chevron-dark.png" if c is DARK else "chevron-light.png")).as_posix()
    return f"""
        QMainWindow, QWidget[page="true"] {{ background: {c['bg']}; }}
        QWidget {{ color: {c['text']}; font-family: 'Yu Gothic UI', 'Segoe UI'; font-size: 14px; }}
        QLabel, QWidget[ghost="true"], QScrollArea, QScrollArea > QWidget > QWidget {{
            background: transparent;
        }}
        QWidget#sidebar {{ background: {c['sidebar']}; border-right: 1px solid {c['border']}; }}
        QFrame[card="true"] {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 16px; }}
        QLabel[role="heading"] {{ font-size: 32px; font-weight: 700; }}
        QLabel[role="title"] {{ font-size: 19px; font-weight: 700; }}
        QLabel[role="brand"] {{ font-size: 17px; font-weight: 700; }}
        QLabel[role="label"] {{ font-size: 13px; font-weight: 650; }}
        QLabel[role="muted"], QLabel[role="status"] {{ color: {c['muted']}; font-size: 13px; }}
        QLabel[role="status"] {{ padding: 4px 0; }}
        QLabel[role="error"] {{ color: {c['danger']}; }}
        QLabel#preview {{ background: {c['tint']}; color: {c['selected']}; border-radius: 12px; }}
        QLabel#chip {{ background: {c['tint']}; color: {c['selected']}; border-radius: 10px; padding: 5px 9px; }}
        QPushButton {{
            background: {c['field']}; border: 1px solid {c['border']};
            border-radius: 9px; padding: 8px 13px; font-weight: 600;
        }}
        QPushButton:hover {{ background: {c['soft']}; }}
        QPushButton:focus, QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QListWidget:focus {{
            border: 1px solid {c['accent']};
        }}
        QPushButton:disabled {{ color: {c['muted']}; background: {c['soft']}; }}
        QPushButton[primary="true"] {{ color: white; background: {c['accent']}; border-color: {c['accent']}; }}
        QPushButton[primary="true"]:hover {{ background: {c['hover']}; }}
        QPushButton[primary="true"]:disabled {{ color: {c['muted']}; background: {c['soft']}; border-color: {c['border']}; }}
        QPushButton[nav="true"] {{ text-align: left; padding: 12px; border: 1px solid transparent; background: transparent; }}
        QPushButton[nav="true"]:hover {{ background: {c['soft']}; }}
        QPushButton[nav="true"]:checked, QPushButton[segment="true"]:checked {{
            color: {c['selected']}; background: {c['tint']}; border-color: {c['border']};
        }}
        QTextEdit, QLineEdit, QComboBox, QSpinBox {{
            background: {c['field']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 8px 11px;
            selection-background-color: {c['accent']}; selection-color: white;
        }}
        QComboBox {{ padding-right: 28px; }}
        QComboBox::drop-down {{ width: 26px; border: 0; }}
        QComboBox::down-arrow {{ image: url("{chevron}"); width: 14px; height: 14px; }}
        QComboBox QAbstractItemView, QListWidget {{
            background: {c['field']}; border: 1px solid {c['border']}; border-radius: 6px;
            selection-background-color: {c['tint']}; selection-color: {c['text']}; outline: 0;
        }}
        QCheckBox {{ spacing: 9px; }}
        QCheckBox:disabled {{ color: {c['muted']}; }}
        QCheckBox::indicator {{
            width: 15px; height: 15px; border: 1px solid {c['muted']}; border-radius: 4px;
            background: {c['field']};
        }}
        QCheckBox::indicator:checked {{
            image: url("{check}"); background: {c['accent']}; border-color: {c['accent']};
        }}
        QProgressBar {{ border: 0; background: {c['soft']}; border-radius: 4px; min-height: 8px; max-height: 8px; }}
        QProgressBar::chunk {{ background: {c['accent']}; border-radius: 4px; }}
        QScrollBar:vertical {{ width: 8px; margin: 0; background: transparent; }}
        QScrollBar::handle:vertical {{ background: {c['border']}; min-height: 26px; border-radius: 4px; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
        QToolTip {{ background: {c['card']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 5px; }}
    """


def icon(name: str, color: str, size=20) -> QIcon:
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.GlobalColor.transparent)
    pix.setDevicePixelRatio(2)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 24, size / 24)
    pen = QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)

    def line(*points):
        for a, b in zip(points, points[1:]):
            p.drawLine(QPointF(*a), QPointF(*b))

    if name == "home":
        line((3, 11), (12, 3), (21, 11))
        line((5, 9.5), (5, 20), (10, 20), (10, 15), (14, 15), (14, 20), (19, 20), (19, 9.5))
    elif name == "download":
        line((12, 3), (12, 15))
        line((7, 10), (12, 15), (17, 10))
        line((4, 16), (4, 20), (20, 20), (20, 16))
    elif name == "history":
        p.drawEllipse(QRectF(4, 4, 16, 16))
        line((12, 7), (12, 12), (16, 14))
    elif name == "settings":
        for y, x in ((6, 9), (12, 15), (18, 11)):
            line((3, y), (21, y))
            p.setBrush(QColor(color))
            p.drawEllipse(QRectF(x - 1.5, y - 1.5, 3, 3))
    elif name == "paste":
        p.drawRoundedRect(QRectF(5, 5, 14, 16), 2, 2)
        p.drawRoundedRect(QRectF(8, 3, 8, 4), 1, 1)
        line((8, 11), (16, 11))
        line((8, 15), (14, 15))
    elif name == "search":
        p.drawEllipse(QRectF(4, 4, 11, 11))
        line((13, 13), (20, 20))
    elif name == "folder":
        line((3, 18), (3, 6), (10, 6), (12, 8), (21, 8), (21, 18), (3, 18))
    p.end()
    return QIcon(pix)
