"""Image loading and downscaling.

Uses Qt rather than Pillow because PyQt6 ships with Anki and Pillow does not.
Qt is a hard dependency of the add-on either way, and `pip install aqt` pulls it
into a test venv, so this module stays unit-testable.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from .errors import ImageError

if TYPE_CHECKING:  # pragma: no cover
    from .models import TextBox

#: Anything the Qt image plugins read and Google accepts.
SUPPORTED_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff")


class _QtBindings(NamedTuple):
    QBuffer: object
    QByteArray: object
    QIODevice: object
    Qt: object
    QImage: object
    QImageReader: object
    QGuiApplication: object


def _qt() -> _QtBindings:
    try:
        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt  # noqa: PLC0415
        from PyQt6.QtGui import (  # noqa: PLC0415
            QGuiApplication,
            QImage,
            QImageReader,
        )
    except ImportError as exc:  # pragma: no cover
        raise ImageError("PyQt6 is unavailable — this must run inside Anki.") from exc
    return _QtBindings(
        QBuffer=QBuffer,
        QByteArray=QByteArray,
        QIODevice=QIODevice,
        Qt=Qt,
        QImage=QImage,
        QImageReader=QImageReader,
        QGuiApplication=QGuiApplication,
    )


def encode_qimage(qimage, max_edge: int = 1600, quality: int = 85) -> tuple[bytes, str]:
    """Downscale if needed and encode to JPEG bytes.

    A 12MP phone photo carries no more legible text than a 1600px one once the
    model tiles it, so shrinking before upload is pure savings in both time and
    quota. Returns `(data, mime_type)`.
    """
    qt = _qt()

    if qimage.isNull():
        raise ImageError("The image could not be decoded.")

    if max(qimage.width(), qimage.height()) > max_edge:
        qimage = qimage.scaled(
            max_edge,
            max_edge,
            qt.Qt.AspectRatioMode.KeepAspectRatio,
            qt.Qt.TransformationMode.SmoothTransformation,
        )

    # Drop alpha: JPEG has no alpha channel, and a transparent scan would
    # otherwise encode as black.
    if qimage.hasAlphaChannel():
        from PyQt6.QtGui import QImage as _QI  # noqa: PLC0415
        from PyQt6.QtGui import QPainter  # noqa: PLC0415

        opaque = _QI(qimage.size(), _QI.Format.Format_RGB32)
        opaque.fill(0xFFFFFFFF)

        painter = QPainter(opaque)
        painter.drawImage(0, 0, qimage)
        painter.end()
        qimage = opaque

    buffer_bytes = qt.QByteArray()
    buffer = qt.QBuffer(buffer_bytes)
    buffer.open(qt.QIODevice.OpenModeFlag.WriteOnly)
    if not qimage.save(buffer, "JPEG", max(1, min(100, quality))):
        buffer.close()
        raise ImageError("Failed to encode the image as JPEG.")
    buffer.close()

    return bytes(buffer_bytes), "image/jpeg"


def load_image_file(path: str, max_edge: int = 1600, quality: int = 85) -> tuple[bytes, str]:
    """Read an image from disk, downscaled and JPEG-encoded.

    Applies EXIF orientation (rotation/flip) automatically so phone photos
    taken in portrait mode are not uploaded sideways or inverted.
    """
    qt = _qt()

    reader = qt.QImageReader(path)
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ImageError(
            f"Could not read '{path}' as an image. Supported formats: "
            + ", ".join(s.lstrip(".") for s in SUPPORTED_SUFFIXES)
        )
    return encode_qimage(image, max_edge, quality)


def load_clipboard_image(max_edge: int = 1600, quality: int = 85) -> tuple[bytes, str]:
    """Read whatever image is on the clipboard. Raises if there isn't one."""
    qt = _qt()

    clipboard = qt.QGuiApplication.clipboard()
    if clipboard is None:
        raise ImageError("No clipboard is available.")

    image = clipboard.image()
    if image is None or image.isNull():
        raise ImageError(
            "There is no image on the clipboard.\n\n"
            "Copy a screenshot or a photo first, then try again."
        )
    return encode_qimage(image, max_edge, quality)


def annotate_image_region(
    image_bytes: bytes,
    box: TextBox,
    *,
    is_line: bool = True,
    quality: int = 85,
) -> tuple[bytes, str]:
    """Return a JPEG copy of `image_bytes` with `box` marked in vivid red.

    Used when asking the model to turn a user-drawn underline/box on a photo
    into a flashcard while retaining full-page context.
    """
    qt = _qt()
    from PyQt6.QtCore import QRectF  # noqa: PLC0415
    from PyQt6.QtGui import QColor, QPainter, QPen  # noqa: PLC0415

    from .anchors import box_to_pixel_rect  # noqa: PLC0415

    image = qt.QImage.fromData(image_bytes)
    if image.isNull():
        raise ImageError("The image could not be decoded for annotation.")

    if image.format() != qt.QImage.Format.Format_RGB32:
        image = image.convertToFormat(qt.QImage.Format.Format_RGB32)

    x, y, w, h = box_to_pixel_rect(box, image.width(), image.height())
    stroke = max(3.0, min(image.width(), image.height()) * 0.0045)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(229, 57, 53), stroke)
    painter.setPen(pen)

    painter.fillRect(QRectF(x, y, w, h), QColor(229, 57, 53, 35))
    if is_line:
        y_line = y + h - max(1.0, stroke * 0.5)
        painter.drawLine(
            int(round(x)), int(round(y_line)), int(round(x + w)), int(round(y_line))
        )
    else:
        painter.drawRect(QRectF(x, y, w, h))

    painter.end()
    return encode_qimage(image, max_edge=max(image.width(), image.height()), quality=quality)
