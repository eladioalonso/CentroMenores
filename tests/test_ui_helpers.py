from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem

from gestion_centro.ui_helpers import configure_table_auto_resize


_APP = None


def _application():
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


def test_table_rows_grow_to_show_wrapped_multiline_text():
    app = _application()
    table = QTableWidget(1, 1)
    table.resize(190, 180)
    table.setColumnWidth(0, 150)
    configure_table_auto_resize(table)
    table.setItem(
        0,
        0,
        QTableWidgetItem(
            "Descripción extensa que debe ocupar varias líneas y quedar "
            "completamente visible dentro de la fila sin cortarse."
        ),
    )
    app.processEvents()
    table.resizeRowsToContents()

    assert table.wordWrap()
    assert table.rowHeight(0) > table.verticalHeader().minimumSectionSize()
    table.close()
