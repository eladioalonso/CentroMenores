from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem

from gestion_centro.ui_helpers import configure_table_auto_resize, ResizableDialog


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
    first_height = table.rowHeight(0)
    table.setItem(
        0,
        0,
        QTableWidgetItem(
            "Texto todavía más extenso que debe ocupar bastantes más líneas "
            "y provocar que la altura de la fila vuelva a crecer automáticamente "
            "sin tener que llamar manualmente a resizeRowsToContents."
        ),
    )
    app.processEvents()

    assert table.wordWrap()
    assert first_height > table.verticalHeader().minimumSectionSize()
    assert table.rowHeight(0) > first_height
    table.close()


def test_table_columns_sort_when_header_is_clicked():
    app = _application()
    table = QTableWidget(2, 1)
    configure_table_auto_resize(table)
    table.setItem(0, 0, QTableWidgetItem("Zeta"))
    table.setItem(1, 0, QTableWidgetItem("Alfa"))

    table.horizontalHeader().sectionClicked.emit(0)
    app.processEvents()
    assert table.item(0, 0).text() == "Alfa"

    table.horizontalHeader().sectionClicked.emit(0)
    app.processEvents()
    assert table.item(0, 0).text() == "Zeta"
    table.close()


def test_work_dialogs_expose_native_maximize_and_minimize_controls():
    app = _application()
    dialog = ResizableDialog()
    flags = dialog.windowFlags()
    assert flags & Qt.WindowType.WindowMaximizeButtonHint
    assert flags & Qt.WindowType.WindowMinimizeButtonHint
    assert dialog.isSizeGripEnabled()
    dialog.close()
