"""Interactive photo canvas with clickable card underlines and drag-to-underline."""

from __future__ import annotations

from aqt.qt import (
    QColor,
    QGraphicsLineItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QMenu,
    QPainter,
    QPen,
    QPixmap,
    QPointF,
    QRectF,
    Qt,
    pyqtSignal,
)

from ..core.anchors import (
    EXACT_COLOR,
    QUOTE_COLOR,
    box_to_pixel_rect,
    drag_to_text_box,
)
from ..core.models import TextBox

_PENDING_COLOR = QColor(229, 57, 53)
_ACTIVE_FILL = QColor(255, 224, 138, 110)


class PicturePageView(QGraphicsView):
    """Zoomable image canvas showing card underlines and accepting underline drags."""

    card_clicked = pyqtSignal(int)
    card_remove_requested = pyqtSignal(int)
    region_marked = pyqtSignal(object, bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)

        self._pixmap_item: QGraphicsPixmapItem | None = None
        self._image_width = 0
        self._image_height = 0
        self._mode = "underline"
        self._fitted = True

        self._overlay_items: list[object] = []
        self._card_first_item: dict[int, object] = {}

        self._drag_origin: QPointF | None = None
        self._preview_rect: QGraphicsRectItem | None = None
        self._preview_line: QGraphicsLineItem | None = None
        self._pending_items: list[object] = []

        self.set_interaction_mode("underline")

    def set_image(self, image_bytes: bytes) -> bool:
        """Load image bytes onto the canvas. Returns False if decoding failed."""
        self.clear_pending_mark()
        self._clear_drag_preview()
        self._clear_overlays()
        self._scene.clear()
        self._pixmap_item = None
        self._image_width = 0
        self._image_height = 0

        if not image_bytes:
            return False

        pixmap = QPixmap()
        if not pixmap.loadFromData(image_bytes):
            return False

        self._image_width = pixmap.width()
        self._image_height = pixmap.height()
        self._pixmap_item = self._scene.addPixmap(pixmap)
        self._pixmap_item.setZValue(0)
        self._scene.setSceneRect(QRectF(0, 0, self._image_width, self._image_height))
        self.fit_to_view()
        return True

    def set_interaction_mode(self, mode: str) -> None:
        """Switch between `'underline'` (click/drag) and `'pan'` (hand scroll)."""
        self._mode = "pan" if mode == "pan" else "underline"
        if self._mode == "pan":
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)

    def fit_to_view(self) -> None:
        """Scale the photo to fit inside the current viewport."""
        if self._pixmap_item is None or self._image_width <= 0 or self._image_height <= 0:
            return
        self._fitted = True
        self.resetTransform()
        self.fitInView(self._pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)

    def zoom_in(self) -> None:
        self._scale_by(1.25)

    def zoom_out(self) -> None:
        self._scale_by(0.8)

    def _scale_by(self, factor: float) -> None:
        if self._pixmap_item is None:
            return
        current = self.transform().m11()
        target = current * factor
        if target < 0.1 or target > 8.0:
            return
        self._fitted = False
        self.scale(factor, factor)

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt override
        super().resizeEvent(event)
        if self._fitted:
            self.fit_to_view()

    def set_anchors(
        self,
        anchors: dict[int, tuple[list[TextBox], bool]],
        active_row: int | None = None,
    ) -> None:
        """Draw underline bars and clickable highlight bands for anchored cards."""
        self._clear_overlays()
        if self._image_width <= 0 or self._image_height <= 0:
            return

        base_stroke = max(2.5, min(self._image_width, self._image_height) * 0.0032)

        for row, (boxes, exact) in anchors.items():
            color = QColor(EXACT_COLOR if exact else QUOTE_COLOR)
            is_active = active_row is not None and row == active_row
            stroke = base_stroke * (1.45 if is_active else 1.0)
            fill = (
                _ACTIVE_FILL
                if is_active
                else QColor(color.red(), color.green(), color.blue(), 22)
            )

            for box in boxes:
                x, y, w, h = box_to_pixel_rect(box, self._image_width, self._image_height)

                rect_item = QGraphicsRectItem(x, y, w, h)
                rect_item.setBrush(fill)
                if is_active:
                    rect_item.setPen(QPen(color, max(1.0, stroke * 0.5), Qt.PenStyle.DashLine))
                else:
                    rect_item.setPen(QPen(Qt.PenStyle.NoPen))
                rect_item.setCursor(Qt.CursorShape.PointingHandCursor)
                rect_item.setData(0, row)
                rect_item.setData(1, w * h)
                rect_item.setZValue(10 if is_active else 5)
                self._scene.addItem(rect_item)
                self._overlay_items.append(rect_item)

                line_y = y + h
                line_item = QGraphicsLineItem(x, line_y, x + w, line_y)
                line_item.setPen(
                    QPen(color, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                )
                line_item.setCursor(Qt.CursorShape.PointingHandCursor)
                line_item.setData(0, row)
                line_item.setData(1, w * h)
                line_item.setZValue(11 if is_active else 6)
                self._scene.addItem(line_item)
                self._overlay_items.append(line_item)

                if row not in self._card_first_item:
                    self._card_first_item[row] = rect_item

    def scroll_to_card(self, row: int) -> None:
        item = self._card_first_item.get(row)
        if item is not None:
            self.ensureVisible(item, 48, 48)

    def clear_pending_mark(self) -> None:
        for item in self._pending_items:
            if item.scene() is self._scene:
                self._scene.removeItem(item)
        self._pending_items.clear()

    def _show_pending_mark(self, box: TextBox, is_line: bool) -> None:
        self.clear_pending_mark()
        x, y, w, h = box_to_pixel_rect(box, self._image_width, self._image_height)
        stroke = max(3.0, min(self._image_width, self._image_height) * 0.004)
        rect = QGraphicsRectItem(x, y, w, h)
        rect.setBrush(QColor(229, 57, 53, 40))
        rect.setPen(
            QPen(
                _PENDING_COLOR if not is_line else Qt.GlobalColor.transparent,
                stroke if not is_line else 0,
                Qt.PenStyle.DashLine,
            )
        )
        rect.setZValue(20)
        self._scene.addItem(rect)
        self._pending_items.append(rect)

        if is_line:
            line = QGraphicsLineItem(x, y + h, x + w, y + h)
            line.setPen(
                QPen(
                    _PENDING_COLOR,
                    stroke,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            line.setZValue(21)
            self._scene.addItem(line)
            self._pending_items.append(line)

    def _clear_overlays(self) -> None:
        for item in self._overlay_items:
            if item.scene() is self._scene:
                self._scene.removeItem(item)
        self._overlay_items.clear()
        self._card_first_item.clear()

    def _clear_drag_preview(self) -> None:
        for item in (self._preview_rect, self._preview_line):
            if item is not None and item.scene() is self._scene:
                self._scene.removeItem(item)
        self._preview_rect = None
        self._preview_line = None

    def _card_row_at(self, viewport_pos) -> int | None:
        candidates: list[tuple[float, int]] = []
        for item in self.items(viewport_pos):
            row = item.data(0)
            if row is not None:
                area = item.data(1)
                candidates.append((float(area) if area is not None else 1e12, int(row)))
        if not candidates:
            return None
        candidates.sort(key=lambda pair: (pair[0], pair[1]))
        return candidates[0][1]

    def wheelEvent(self, event) -> None:  # noqa: N802 — Qt override
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_in()
            elif delta < 0:
                self.zoom_out()
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 — Qt override
        if (
            self._mode == "underline"
            and event.button() == Qt.MouseButton.LeftButton
            and self._pixmap_item is not None
        ):
            self._drag_origin = self.mapToScene(event.pos())
            self._clear_drag_preview()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 — Qt override
        if self._drag_origin is not None and self._mode == "underline":
            cur = self.mapToScene(event.pos())
            result = drag_to_text_box(
                self._drag_origin.x(),
                self._drag_origin.y(),
                cur.x(),
                cur.y(),
                self._image_width,
                self._image_height,
            )
            self._clear_drag_preview()
            if result is not None:
                box, is_line = result
                x, y, w, h = box_to_pixel_rect(box, self._image_width, self._image_height)
                stroke = max(2.5, min(self._image_width, self._image_height) * 0.0035)
                self._preview_rect = QGraphicsRectItem(x, y, w, h)
                self._preview_rect.setBrush(QColor(229, 57, 53, 35))
                self._preview_rect.setPen(
                    QPen(
                        _PENDING_COLOR if not is_line else Qt.GlobalColor.transparent,
                        stroke if not is_line else 0,
                        Qt.PenStyle.DashLine,
                    )
                )
                self._preview_rect.setZValue(25)
                self._scene.addItem(self._preview_rect)

                if is_line:
                    self._preview_line = QGraphicsLineItem(x, y + h, x + w, y + h)
                    self._preview_line.setPen(QPen(_PENDING_COLOR, stroke))
                    self._preview_line.setZValue(26)
                    self._scene.addItem(self._preview_line)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 — Qt override
        if (
            self._drag_origin is not None
            and event.button() == Qt.MouseButton.LeftButton
            and self._mode == "underline"
        ):
            origin = self._drag_origin
            self._drag_origin = None
            cur = self.mapToScene(event.pos())
            self._clear_drag_preview()

            result = drag_to_text_box(
                origin.x(),
                origin.y(),
                cur.x(),
                cur.y(),
                self._image_width,
                self._image_height,
            )
            if result is not None:
                box, is_line = result
                self._show_pending_mark(box, is_line)
                self.region_marked.emit(box, is_line)
            else:
                row = self._card_row_at(event.pos())
                if row is not None:
                    self.card_clicked.emit(row)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 — Qt override
        menu = QMenu(self)
        row = self._card_row_at(event.pos())
        if row is not None:
            remove_action = menu.addAction("Remove this card")
            remove_action.triggered.connect(
                lambda _=False, r=row: self.card_remove_requested.emit(r)
            )
            menu.addSeparator()

        fit_action = menu.addAction("Fit to window")
        fit_action.triggered.connect(self.fit_to_view)
        zoom_in_action = menu.addAction("Zoom in")
        zoom_in_action.triggered.connect(self.zoom_in)
        zoom_out_action = menu.addAction("Zoom out")
        zoom_out_action.triggered.connect(self.zoom_out)
        menu.exec(event.globalPos())
