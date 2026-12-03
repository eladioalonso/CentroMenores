"""Helpers de presentación para tablas con contenido multilínea."""

from PySide6.QtCore import Qt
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
    """Ajusta automáticamente la altura de las filas al texto visible.

    Se vuelve a calcular al insertar filas o modificar el contenido, evitando
    que las descripciones largas queden cortadas o se oculten con puntos.
    """
    table.setWordWrap(True)
    # La ordenación se ejecuta al pulsar el encabezado, no durante el rellenado.
    # Así se evita que Qt desplace filas mientras todavía se están creando sus celdas.
    header = table.horizontalHeader()
    header.setSectionsClickable(True)
    header.setSortIndicatorShown(True)
    table._column_sort_orders = {}

    def sort_column(column, widget=table, section_header=header):
        previous = widget._column_sort_orders.get(column)
        order = (Qt.SortOrder.DescendingOrder
                 if previous == Qt.SortOrder.AscendingOrder
                 else Qt.SortOrder.AscendingOrder)
        widget._column_sort_orders[column] = order
        section_header.setSortIndicator(column, order)
        widget.sortItems(column, order)

    header.sectionClicked.connect(sort_column)
    table.setTextElideMode(Qt.TextElideMode.ElideNone)
    vertical_header = table.verticalHeader()
    vertical_header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    vertical_header.setMinimumSectionSize(34)

    model = table.model()
    model.dataChanged.connect(
        lambda *_args, widget=table: widget.resizeRowsToContents()
    )
    model.rowsInserted.connect(
        lambda *_args, widget=table: widget.resizeRowsToContents()
    )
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
