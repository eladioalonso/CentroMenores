"""Helpers de presentación para tablas con contenido multilínea."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHeaderView, QTableWidget, QTableWidgetItem


class SortableTableWidgetItem(QTableWidgetItem):
    """Celda que permite ordenar por un valor real distinto del texto mostrado."""

    SORT_ROLE = Qt.ItemDataRole.UserRole + 1

    def __lt__(self, other):
        left = self.data(self.SORT_ROLE)
        right = other.data(self.SORT_ROLE)
        if left is not None and right is not None:
            try:
                return left < right
            except TypeError:
                pass
        return self.text().casefold() < other.text().casefold()

    def set_sort_value(self, value):
        self.setData(self.SORT_ROLE, value)
        return self


def configure_table_auto_resize(table: QTableWidget) -> QTableWidget:
    """Ajusta filas al texto y conserva el criterio de ordenación al actualizar.

    La ordenación se aplica después de terminar de rellenar las celdas. Así Qt
    no desplaza filas mientras la pantalla está reconstruyendo sus contenidos.
    """
    table.setWordWrap(True)
    header = table.horizontalHeader()
    header.setSectionsClickable(True)
    header.setSortIndicatorShown(True)

    # El criterio activo pertenece a la tabla y sobrevive a sus reconstrucciones.
    table._active_sort_column = None
    table._active_sort_order = Qt.SortOrder.AscendingOrder
    table._sort_refresh_pending = False

    def apply_pending_sort(widget=table, section_header=header):
        widget._sort_refresh_pending = False
        column = widget._active_sort_column
        if column is None or column >= widget.columnCount():
            return
        section_header.setSortIndicator(column, widget._active_sort_order)
        widget.sortItems(column, widget._active_sort_order)

    def schedule_sort_refresh(*_args, widget=table):
        if widget._active_sort_column is None or widget._sort_refresh_pending:
            return
        widget._sort_refresh_pending = True
        # Se ejecuta al volver al bucle de eventos, una vez insertadas todas
        # las celdas de la actualización actual.
        QTimer.singleShot(0, apply_pending_sort)

    def sort_column(column, widget=table, section_header=header):
        if widget._active_sort_column == column:
            widget._active_sort_order = (
                Qt.SortOrder.DescendingOrder
                if widget._active_sort_order == Qt.SortOrder.AscendingOrder
                else Qt.SortOrder.AscendingOrder
            )
        else:
            widget._active_sort_column = column
            widget._active_sort_order = Qt.SortOrder.AscendingOrder
        section_header.setSortIndicator(column, widget._active_sort_order)
        widget.sortItems(column, widget._active_sort_order)

    header.sectionClicked.connect(sort_column)
    table.setTextElideMode(Qt.TextElideMode.ElideNone)
    vertical_header = table.verticalHeader()
    vertical_header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    vertical_header.setMinimumSectionSize(34)

    model = table.model()
    model.dataChanged.connect(
        lambda *_args, widget=table: widget.resizeRowsToContents()
    )
    model.dataChanged.connect(schedule_sort_refresh)
    model.rowsInserted.connect(
        lambda *_args, widget=table: widget.resizeRowsToContents()
    )
    model.rowsInserted.connect(schedule_sort_refresh)
    model.layoutChanged.connect(
        lambda *_args, widget=table: widget.resizeRowsToContents()
    )
    table.resizeRowsToContents()
    return table


class ResizableDialog(QDialog):
    """Ventana de trabajo con controles nativos para minimizar y maximizar."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
        )
        self.setSizeGripEnabled(True)
