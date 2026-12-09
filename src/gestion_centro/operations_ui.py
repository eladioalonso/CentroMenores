"""Interfaces de autorizaciones y salidas."""
from datetime import date, datetime, timezone

from gestion_centro.ui_helpers import ResizableDialog
from PySide6.QtCore import Qt, QDate, QDateTime
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QComboBox, QLineEdit, QTextEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox,
    QDateEdit, QDateTimeEdit, QCheckBox, QHBoxLayout, QInputDialog,
)
from gestion_centro.ui_helpers import configure_table_auto_resize
from sqlalchemy import select

from gestion_centro.persistence.database import session_scope
from gestion_centro.domain.models import Stay, Minor
from gestion_centro.domain.documents import Authorization, Outing, OutingStay
from gestion_centro.domain.documents_service import (
    record_authorization, set_authorization_status, create_outing, set_outing_status,
    list_document_stays, list_authorizations, list_valid_authorizations, list_outings, update_authorization,
    update_outing_details,
)


class AuthorizationsDialog(ResizableDialog):
    TYPES = {
        "General": "general", "Visitas familiares": "family_visit",
        "Salidas": "outing", "Actividades": "activity",
        "Sanitaria": "medical", "Imagen": "image", "Viajes": "travel", "Otra": "other",
    }

    def __init__(self, factory, actor_id):
        super().__init__()
        self.factory, self.actor_id = factory, actor_id
        self.setWindowTitle("Autorizaciones")
        self.resize(850, 520)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.stay = QComboBox()
        self.kind = QComboBox()
        for label, value in self.TYPES.items():
            self.kind.addItem(label, value)
        self.scope = QLineEdit()
        self.issuer = QLineEdit()
        self.conditions = QTextEdit()
        self.conditions.setMaximumHeight(70)
        self.editing_authorization_id = None
        self.editing_document_id = None
        self.start = QDateEdit(QDate.currentDate())
        self.start.setCalendarPopup(True)
        self.end = QDateEdit(QDate.currentDate().addYears(5))
        self.end.setCalendarPopup(True)
        self.no_end = QCheckBox("Sin fecha final")
        form.addRow("Estancia", self.stay)
        form.addRow("Tipo", self.kind)
        form.addRow("Alcance", self.scope)
        form.addRow("Emisor", self.issuer)
        form.addRow("Condiciones", self.conditions)
        form.addRow("Válida desde", self.start)
        form.addRow("Válida hasta", self.end)
        form.addRow("", self.no_end)
        layout.addLayout(form)
        self.save_button = QPushButton("Registrar autorización")
        self.save_button.clicked.connect(self.save)
        layout.addWidget(self.save_button)
        self.table = QTableWidget(0, 5)
        configure_table_auto_resize(self.table)
        self.table.setHorizontalHeaderLabels(["Tipo", "Alcance", "Emisor", "Vigencia", "Estado"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        edit = QPushButton("Editar autorización seleccionada")
        edit.clicked.connect(self.edit_selected)
        revoke = QPushButton("Revocar con motivo")
        revoke.clicked.connect(self.revoke)
        refresh = QPushButton("Actualizar")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(edit)
        actions.addWidget(revoke)
        actions.addWidget(refresh)
        layout.addLayout(actions)
        with session_scope(factory) as session:
            stays = list_document_stays(session, actor_account_id=self.actor_id)
            for stay in stays:
                self.stay.addItem(f"{(stay.minor.nif_nie or stay.minor.passport_number or 'Sin NIF/NIE')} · {stay.minor.given_names} {stay.minor.family_names}", stay.id)
        self.stay.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        stay_id = self.stay.currentData()
        if not stay_id:
            self.table.setRowCount(0)
            return
        with session_scope(self.factory) as session:
            rows = list_authorizations(session, actor_account_id=self.actor_id, stay_id=stay_id)
            data = [(a.id, a.authorization_type, a.scope, a.issuer,
                     f"{a.valid_from:%d/%m/%Y} – {a.valid_until:%d/%m/%Y}" if a.valid_until else f"{a.valid_from:%d/%m/%Y} – sin fin",
                     a.status) for a in rows]
        self.table.setRowCount(len(data))
        for row, values in enumerate(data):
            auth_id, *display = values
            for col, value in enumerate(display):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, auth_id)
                self.table.setItem(row, col, cell)

    def edit_selected(self):
        row = self.table.currentRow()
        cell = self.table.item(row, 0) if row >= 0 else None
        if cell is None:
            QMessageBox.information(self, "Selecciona", "Selecciona una autorización.")
            return
        try:
            with session_scope(self.factory) as session:
                authorization = session.get(Authorization, cell.data(Qt.ItemDataRole.UserRole))
                if authorization is None:
                    raise ValueError("La autorización ya no existe.")
                self.editing_authorization_id = authorization.id
                self.editing_document_id = authorization.document_id
                self.stay.setCurrentIndex(max(0, self.stay.findData(authorization.stay_id)))
                self.kind.setCurrentIndex(max(0, self.kind.findData(authorization.authorization_type)))
                self.scope.setText(authorization.scope)
                self.issuer.setText(authorization.issuer)
                self.conditions.setPlainText(authorization.conditions or "")
                self.start.setDate(QDate(authorization.valid_from.year, authorization.valid_from.month, authorization.valid_from.day))
                if authorization.valid_until:
                    self.end.setDate(QDate(authorization.valid_until.year, authorization.valid_until.month, authorization.valid_until.day))
                    self.no_end.setChecked(False)
                else:
                    self.no_end.setChecked(True)
                self.save_button.setText("Guardar cambios de autorización")
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se puede editar", str(exc))

    def save(self):
        if not self.stay.currentData() or not self.scope.text().strip() or not self.issuer.text().strip():
            QMessageBox.warning(self, "Datos incompletos", "Completa estancia, alcance y emisor.")
            return
        end = None if self.no_end.isChecked() else self.end.date().toPython()
        try:
            with session_scope(self.factory) as session:
                if self.editing_authorization_id:
                    update_authorization(
                        session, actor_account_id=self.actor_id,
                        authorization_id=self.editing_authorization_id,
                        authorization_type=self.kind.currentData(), scope=self.scope.text(),
                        issuer=self.issuer.text(), valid_from=self.start.date().toPython(),
                        valid_until=end, conditions=self.conditions.toPlainText(),
                        document_id=self.editing_document_id,
                    )
                else:
                    record_authorization(
                        session, actor_account_id=self.actor_id, stay_id=self.stay.currentData(),
                        authorization_type=self.kind.currentData(), scope=self.scope.text(),
                        issuer=self.issuer.text(), valid_from=self.start.date().toPython(),
                        valid_until=end, conditions=self.conditions.toPlainText(),
                    )
            self.editing_authorization_id = None
            self.editing_document_id = None
            self.scope.clear()
            self.issuer.clear()
            self.conditions.clear()
            self.save_button.setText("Registrar autorización")
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo guardar", str(exc))

    def revoke(self):
        row = self.table.currentRow()
        cell = self.table.item(row, 0) if row >= 0 else None
        if cell is None:
            QMessageBox.information(self, "Selecciona", "Selecciona una autorización.")
            return
        reason, ok = QInputDialog.getText(self, "Revocar autorización", "Motivo:")
        if not ok or not reason.strip():
            return
        try:
            with session_scope(self.factory) as session:
                set_authorization_status(session, actor_account_id=self.actor_id,
                    authorization_id=cell.data(Qt.ItemDataRole.UserRole), status="revoked", reason=reason)
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo revocar", str(exc))


class OutingsDialog(ResizableDialog):
    KINDS = {"Familiar": "family", "Actividad": "activity", "Escolar": "school",
             "Sanitaria": "health", "Gestión": "administrative", "Otra": "other"}

    def __init__(self, factory, actor_id, focus: str | None = None):
        super().__init__()
        self.factory, self.actor_id, self.focus = factory, actor_id, focus
        self.editing_outing_id = None
        title = {"outside": "Menores fuera del centro",
                 "overdue_returns": "Retornos atrasados"}.get(focus, "Salidas")
        self.setWindowTitle(title)
        self.resize(900, 560)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.stay = QComboBox()
        self.kind = QComboBox()
        for label, value in self.KINDS.items():
            self.kind.addItem(label, value)
        self.destination = QLineEdit()
        self.purpose = QTextEdit()
        self.purpose.setMinimumHeight(100)
        self.auth = QComboBox()
        self.depart = QDateTimeEdit(QDateTime.currentDateTime())
        self.depart.setCalendarPopup(True)
        self.depart.setDisplayFormat("dd/MM/yyyy HH:mm")
        self.back = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        self.back.setCalendarPopup(True)
        self.back.setDisplayFormat("dd/MM/yyyy HH:mm")
        self.restrictions = QCheckBox("He revisado las restricciones individuales")
        form.addRow("Estancia", self.stay)
        form.addRow("Tipo", self.kind)
        form.addRow("Destino", self.destination)
        form.addRow("Finalidad", self.purpose)
        form.addRow("Autorización vigente", self.auth)
        form.addRow("Salida prevista", self.depart)
        form.addRow("Regreso previsto", self.back)
        form.addRow("", self.restrictions)
        layout.addLayout(form)
        self.create_button = QPushButton("Registrar salida")
        self.create_button.clicked.connect(self.create)
        layout.addWidget(self.create_button)
        self.table = QTableWidget(0, 5)
        configure_table_auto_resize(self.table)
        self.table.setHorizontalHeaderLabels(["Menor", "Destino", "Salida prevista", "Estado", "Regreso real"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        self.status = QComboBox()
        for label, value in [("En curso", "in_progress"), ("Regresó", "returned"), ("Cancelada", "cancelled")]:
            self.status.addItem(label, value)
        edit = QPushButton("Editar salida seleccionada")
        edit.clicked.connect(self.edit_selected)
        update = QPushButton("Actualizar estado")
        update.clicked.connect(self.update_status)
        actions.addWidget(edit)
        actions.addWidget(self.status)
        actions.addWidget(update)
        layout.addLayout(actions)
        with session_scope(factory) as session:
            stays = session.scalars(select(Stay).where(Stay.status == "active").order_by(Stay.started_on.desc())).all()
            for stay in stays:
                self.stay.addItem(f"{(stay.minor.nif_nie or stay.minor.passport_number or 'Sin NIF/NIE')} · {stay.minor.given_names} {stay.minor.family_names}", stay.id)
        self.stay.currentIndexChanged.connect(self.refresh_authorizations)
        self.refresh_authorizations()
        self.refresh()

    def refresh_authorizations(self):
        self.auth.clear()
        stay_id = self.stay.currentData()
        if not stay_id:
            return
        with session_scope(self.factory) as session:
            rows = list_valid_authorizations(session, actor_account_id=self.actor_id, stay_id=stay_id)
            for item in rows:
                self.auth.addItem(f"{item.authorization_type} · {item.scope[:70]}", item.id)

    def refresh(self):
        with session_scope(self.factory) as session:
            stay_filter = self.stay.currentData() if self.focus is None else None
            rows = list_outings(
                session, actor_account_id=self.actor_id, stay_id=stay_filter
            )
            if self.focus == "outside":
                rows = [outing for outing in rows if outing.status == "in_progress"]
            elif self.focus == "overdue_returns":
                now = datetime.now(timezone.utc)
                rows = [outing for outing in rows if outing.status == "in_progress"
                        and outing.planned_return < now]
            resident_names = {}
            if rows:
                resident_rows = session.execute(
                    select(OutingStay.outing_id, Minor.given_names, Minor.family_names)
                    .join(Stay, Stay.id == OutingStay.stay_id)
                    .join(Minor, Minor.id == Stay.minor_id)
                    .where(OutingStay.outing_id.in_([outing.id for outing in rows]))
                ).all()
                for outing_id, given_names, family_names in resident_rows:
                    full_name = f"{given_names} {family_names}".strip()
                    resident_names.setdefault(outing_id, []).append(full_name)
            data = [(o.id, ", ".join(resident_names.get(o.id, [])) or "—",
                     o.destination, o.planned_departure.astimezone().strftime("%d/%m/%Y %H:%M"),
                     o.status, o.actual_return.astimezone().strftime("%d/%m/%Y %H:%M") if o.actual_return else "—")
                    for o in rows]
        self.table.setRowCount(len(data))
        for row, values in enumerate(data):
            outing_id, *display = values
            for col, value in enumerate(display):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, outing_id)
                self.table.setItem(row, col, cell)

    def edit_selected(self):
        row = self.table.currentRow()
        cell = self.table.item(row, 0) if row >= 0 else None
        if cell is None:
            QMessageBox.information(self, "Selecciona salida", "Selecciona primero una salida.")
            return
        try:
            with session_scope(self.factory) as session:
                outing = session.get(Outing, cell.data(Qt.ItemDataRole.UserRole))
                if outing is None:
                    raise ValueError("La salida ya no existe.")
                stay_link = session.scalar(select(OutingStay).where(
                    OutingStay.outing_id == outing.id
                ))
                self.editing_outing_id = outing.id
                if stay_link:
                    self.stay.setCurrentIndex(max(0, self.stay.findData(stay_link.stay_id)))
                self.kind.setCurrentIndex(max(0, self.kind.findData(outing.kind)))
                self.destination.setText(outing.destination)
                self.purpose.setPlainText(outing.purpose)
                self.depart.setDateTime(QDateTime.fromPython(outing.planned_departure.astimezone()))
                self.back.setDateTime(QDateTime.fromPython(outing.planned_return.astimezone()))
                self.restrictions.setChecked(outing.restrictions_checked)
                self.create_button.setText("Guardar cambios de salida")
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se puede editar", str(exc))

    def create(self):
        if not self.stay.currentData() or not self.restrictions.isChecked() or (
            not self.editing_outing_id and not self.auth.currentData()
        ):
            QMessageBox.warning(self, "Falta información", "Selecciona estancia, autorización y confirma la revisión de restricciones.")
            return
        departure = self.depart.dateTime().toPython()
        returning = self.back.dateTime().toPython()
        departure = departure.astimezone(timezone.utc) if departure.tzinfo else departure.astimezone().astimezone(timezone.utc)
        returning = returning.astimezone(timezone.utc) if returning.tzinfo else returning.astimezone().astimezone(timezone.utc)
        try:
            with session_scope(self.factory) as session:
                if self.editing_outing_id:
                    update_outing_details(
                        session, actor_account_id=self.actor_id,
                        outing_id=self.editing_outing_id, kind=self.kind.currentData(),
                        destination=self.destination.text(), purpose=self.purpose.toPlainText(),
                        planned_departure=departure, planned_return=returning,
                        restrictions_checked=True,
                    )
                else:
                    create_outing(
                        session, actor_account_id=self.actor_id, kind=self.kind.currentData(),
                        destination=self.destination.text(), purpose=self.purpose.toPlainText(),
                        planned_departure=departure, planned_return=returning,
                        responsible_account_id=self.actor_id, stay_ids=[self.stay.currentData()],
                        authorization_ids=[self.auth.currentData()], restrictions_checked=True,
                    )
            self.editing_outing_id = None
            self.create_button.setText("Registrar salida")
            self.destination.clear()
            self.purpose.clear()
            self.restrictions.setChecked(False)
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo registrar", str(exc))

    def update_status(self):
        row = self.table.currentRow()
        cell = self.table.item(row, 0) if row >= 0 else None
        if cell is None:
            QMessageBox.information(self, "Selecciona", "Selecciona una salida.")
            return
        try:
            with session_scope(self.factory) as session:
                set_outing_status(session, actor_account_id=self.actor_id,
                    outing_id=cell.data(Qt.ItemDataRole.UserRole), status=self.status.currentData())
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo actualizar", str(exc))
