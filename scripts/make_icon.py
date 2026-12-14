import struct
from pathlib import Path

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF


def image(size):
    bitmap = QImage(size, size, QImage.Format.Format_ARGB32)
    bitmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(bitmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 64, size / 64)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0076ce"))
    painter.drawRoundedRect(QRectF(1, 1, 62, 62), 15, 15)
    pencil = QPen(QColor("#ffffff"), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pencil)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(QRectF(13, 22, 38, 27), 6, 6)
    painter.drawLine(QPointF(25, 22), QPointF(19, 15))
    painter.drawLine(QPointF(39, 22), QPointF(45, 15))
    painter.setBrush(QColor("#ffffff"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPolygon(QPolygonF([QPointF(29, 29), QPointF(39, 35.5), QPointF(29, 42)]))
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    bitmap.save(buffer, "PNG")
    return data.data()


if __name__ == "__main__":
    sizes = (16, 24, 32, 48, 64, 128, 256)
    header = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    contents = bytearray()
    for size in sizes:
        png = image(size)
        header.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                                  len(png), 6 + len(sizes) * 16 + len(contents)))
        contents.extend(png)
    path = Path(__file__).resolve().parents[1] / "resources" / "app.ico"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(header + contents)
    for name, color, points in (
        ("check", "#ffffff", [(3, 7.5), (6, 10.5), (11, 4)]),
        ("chevron-light", "#54657d", [(3.5, 6), (7, 9.5), (10.5, 6)]),
        ("chevron-dark", "#a9bbd0", [(3.5, 6), (7, 9.5), (10.5, 6)]),
    ):
        bitmap = QImage(28, 28, QImage.Format.Format_ARGB32)
        bitmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(bitmap)
        painter.scale(2, 2)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(color), 1.5, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(QPolygonF([QPointF(*point) for point in points]))
        painter.end()
        bitmap.save(str(path.with_name(name + ".png")))
