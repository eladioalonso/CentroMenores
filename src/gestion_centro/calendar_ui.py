"""Calendario diario, semanal, mensual y anual sobre la agenda común."""
from datetime import date, datetime, time, timedelta

from gestion_centro.ui_helpers import ResizableDialog, configure_table_auto_resize
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QComboBox, QDateEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLabel, QMessageBox,
)
from sqlalchemy import or_, select

from gestion_centro.persistence.database import session_scope
from gestion_centro.domain.models import AgendaItem, Minor
from gestion_centro.domain.health import MedicationPlan
from gestion_centro.domain.service import list_agenda_items, has_health_access


class CalendarDialog(ResizableDialog):
    VIEWS = {"Día": "day", "Semana": "week", "Mes": "month", "Año": "year"}

    def __init__(self, factory, actor_id):
        super().__init__()
        self.factory, self.actor_id = factory, actor_id
        with session_scope(factory) as session:
            self.health_access = has_health_access(session, actor_account_id=actor_id)
        self.setWindowTitle("Calendario del centro")
        self.resize(1100, 680)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.view = QComboBox()
        for label, value in self.VIEWS.items():
            self.view.addItem(label, value)
        self.date = QDateEdit(QDate.currentDate())
        self.date.setCalendarPopup(True)
        self.kind = QComboBox()
        self.kind.addItem("Todos los tipos", "")
        for label, value in [
            ("Citas", "appointment"), ("Actividades", "activity"), ("Tareas", "task"),
            ("Reuniones", "meeting"), ("Llamadas", "call"), ("Contactos", "contact"),
            ("Cumpleaños", "birthday"), ("Eventos", "event")
        ]:
            self.kind.addItem(label, value)
        if self.health_access:
            self.kind.addItem("Vacunas", "vaccine")
            self.kind.addItem("Tratamientos médicos", "treatment")
        self.status = QComboBox()
        self.status.addItem("Todos los estados", "")
        for label, value in [("Pendiente", "pending"), ("En curso", "in_progress"),
                             ("Atendido", "done"), ("Cancelado", "cancelled")]:
            self.status.addItem(label, value)
        refresh = QPushButton("Actualizar")
        refresh.clicked.connect(self.refresh)
        self.date.dateChanged.connect(self.refresh)
        self.view.currentIndexChanged.connect(self.refresh)
        self.kind.currentIndexChanged.connect(self.refresh)
        self.status.currentIndexChanged.connect(self.refresh)
        for w in (QLabel("Vista"), self.view, QLabel("Fecha"), self.date,
                  QLabel("Tipo"), self.kind, QLabel("Estado"), self.status, refresh):
            controls.addWidget(w)
        layout.addLayout(controls)
        self.caption = QLabel()
        layout.addWidget(self.caption)
        self.table = QTableWidget(0, 6)
        configure_table_auto_resize(self.table)
        self.table.setHorizontalHeaderLabels(
            ["Fecha / vigencia", "Tipo", "Título", "Descripción", "Estado", "Asignación"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.table)
        if self.health_access:
            actions = QHBoxLayout()
            self.manage_treatment = QPushButton("Gestionar tratamiento seleccionado")
            self.manage_treatment.clicked.connect(self.open_selected_treatment)
            actions.addWidget(self.manage_treatment)
            actions.addStretch(1)
            layout.addLayout(actions)
            self.table.cellDoubleClicked.connect(
                lambda _row, _column: self.open_selected_treatment()
            )
        self.refresh()

    def period(self):
        selected = self.date.date().toPython()
        mode = self.view.currentData()
        if mode == "day":
            start, end = selected, selected + timedelta(days=1)
        elif mode == "week":
            start = selected - timedelta(days=selected.weekday())
            end = start + timedelta(days=7)
        elif mode == "month":
            start = selected.replace(day=1)
            end = (start.replace(year=start.year + 1, month=1) if start.month == 12
                   else start.replace(month=start.month + 1))
        else:
            start = selected.replace(month=1, day=1)
            end = start.replace(year=start.year + 1)
        return start, end

    @staticmethod
    def _treatment_status(plan, today):
        if not plan.active:
            return "Inactivo"
        if plan.starts_on > today:
            return "Programado"
        if plan.ends_on and plan.ends_on < today:
            return "Finalizado"
        return "En curso"

    def refresh(self):
        start, end = self.period()
        start_dt = datetime.combine(start, time.min).astimezone()
        end_dt = datetime.combine(end, time.min).astimezone()
        kind, status = self.kind.currentData(), self.status.currentData()
        rows = []
        try:
            with session_scope(self.factory) as session:
                if kind != "treatment":
                    items = list_agenda_items(
                        session, actor_account_id=self.actor_id,
                        start=start_dt, end=end_dt - timedelta(microseconds=1),
                        kind=kind or None, status=status or None,
                    )
                    rows.extend(
                        (x.starts_at.strftime("%d/%m/%Y %H:%M"), x.kind,
                         x.title, x.description or "", x.status,
                         "Equipo" if x.assignment_scope == "team" else "Individual", None,
                         x.starts_at.isoformat())
                        for x in items
                    )
                if self.health_access and kind in ("", "treatment"):
                    plans = session.execute(
                        select(MedicationPlan, Minor)
                        .join(Minor, Minor.id == MedicationPlan.minor_id)
                        .where(
                            MedicationPlan.starts_on < end,
                            or_(MedicationPlan.ends_on.is_(None), MedicationPlan.ends_on >= start),
                        )
                        .order_by(MedicationPlan.starts_on, Minor.family_names, Minor.given_names)
                    ).all()
                    today = date.today()
                    status_filter = {
                        "pending": "Programado", "in_progress": "En curso",
                        "done": "Finalizado", "cancelled": "Inactivo",
                    }.get(status)
                    for plan, minor in plans:
                        plan_status = self._treatment_status(plan, today)
                        if status_filter and plan_status != status_filter:
                            continue
                        end_label = plan.ends_on.strftime("%d/%m/%Y") if plan.ends_on else "Sin fecha final"
                        resident = f"{minor.given_names} {minor.family_names}"
                        description = (
                            f"Residente: {resident} · Dosis: {plan.prescribed_dose} · "
                            f"Pauta: {plan.schedule_text} · Prescriptor: {plan.prescriber_reference}"
                        )
                        if plan.instructions:
                            description += f" · Indicaciones: {plan.instructions}"
                        rows.append((
                            f"{plan.starts_on:%d/%m/%Y} – {end_label}",
                            "Tratamiento médico", plan.medication_name, description,
                            plan_status, resident, ("treatment", minor.id),
                            plan.starts_on.isoformat(),
                        ))
            rows.sort(key=lambda row: row[7])
            self.caption.setText(
                f"{start:%d/%m/%Y} – {(end - timedelta(days=1)):%d/%m/%Y} · {len(rows)} elementos"
            )
            self.table.setRowCount(len(rows))
            for i, values in enumerate(rows):
                for j, value in enumerate(values[:6]):
                    cell = QTableWidgetItem(str(value))
                    if j == 0 and values[6]:
                        cell.setData(Qt.ItemDataRole.UserRole, values[6])
                    self.table.setItem(i, j, cell)
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo cargar el calendario", str(exc))

    def open_selected_treatment(self):
        if not self.health_access:
            return
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        metadata = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not metadata or metadata[0] != "treatment":
            QMessageBox.information(
                self, "Selecciona un tratamiento",
                "Selecciona una fila de tratamiento médico para abrir su expediente sanitario.",
            )
            return
        from gestion_centro.care_ui import HealthDialog
        dialog = HealthDialog(
            self.factory, self.actor_id, minor_id=metadata[1]
        )
        dialog.tabs.setCurrentIndex(1)
        dialog.exec()
        self.refresh()
