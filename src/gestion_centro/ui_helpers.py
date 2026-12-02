"""Helpers de presentación para tablas con contenido multilínea."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHeaderView, QTableWidget


def configure_table_auto_resize(table: QTableWidget) -> QTableWidget:
    """Ajusta automáticamente la altura de las filas al texto visible.

    Se vuelve a calcular al insertar filas o modificar el contenido, evitando
    que las descripciones largas queden cortadas o se oculten con puntos.
    """
    table.setWordWrap(True)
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
