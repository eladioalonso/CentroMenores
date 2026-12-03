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


def test_table_columns_sort_ascending_then_descending():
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


def test_selecting_another_column_starts_ascending():
    app = _application()
    table = QTableWidget(2, 2)
    configure_table_auto_resize(table)
    table.setItem(0, 0, QTableWidgetItem("A"))
    table.setItem(1, 0, QTableWidgetItem("B"))
    table.setItem(0, 1, QTableWidgetItem("Zeta"))
    table.setItem(1, 1, QTableWidgetItem("Alfa"))

    table.horizontalHeader().sectionClicked.emit(0)
    table.horizontalHeader().sectionClicked.emit(0)
    table.horizontalHeader().sectionClicked.emit(1)
    app.processEvents()

    assert table.horizontalHeader().sortIndicatorSection() == 1
    assert table.horizontalHeader().sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
    assert table.item(0, 1).text() == "Alfa"
    table.close()


def test_table_reapplies_active_sort_after_rows_are_rebuilt():
    app = _application()
    table = QTableWidget(2, 1)
    configure_table_auto_resize(table)
    table.setItem(0, 0, QTableWidgetItem("Alfa"))
    table.setItem(1, 0, QTableWidgetItem("Zeta"))

    # El usuario elige descendente.
    table.horizontalHeader().sectionClicked.emit(0)
    table.horizontalHeader().sectionClicked.emit(0)
    assert table.item(0, 0).text() == "Zeta"

    # Simula el refresco del listado tras crear un expediente.
    table.setRowCount(3)
    table.setItem(0, 0, QTableWidgetItem("Beta"))
    table.setItem(1, 0, QTableWidgetItem("Omega"))
    table.setItem(2, 0, QTableWidgetItem("Alfa"))
    app.processEvents()

    assert table.horizontalHeader().sortIndicatorSection() == 0
    assert table.horizontalHeader().sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
    assert [table.item(row, 0).text() for row in range(3)] == ["Omega", "Beta", "Alfa"]
    table.close()


def test_work_dialogs_expose_native_maximize_and_minimize_controls():
    app = _application()
    dialog = ResizableDialog()
    flags = dialog.windowFlags()
    assert flags & Qt.WindowType.WindowMaximizeButtonHint
    assert flags & Qt.WindowType.WindowMinimizeButtonHint
    assert dialog.isSizeGripEnabled()
    dialog.close()
