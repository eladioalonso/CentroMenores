"""Interfaces de seguimiento educativo y sanitario."""
from datetime import date, datetime, timezone
import json
from html import escape

from gestion_centro.ui_helpers import ResizableDialog
from PySide6.QtCore import Qt, QDate, QDateTime, QTime
from PySide6.QtGui import QTextDocument
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QComboBox, QLineEdit, QTextEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox,
    QDateEdit, QTimeEdit, QHBoxLayout, QInputDialog, QTabWidget, QWidget, QLabel, QDialogButtonBox, QCheckBox, QFileDialog,
)
from gestion_centro.ui_helpers import configure_table_auto_resize
from sqlalchemy import select

from gestion_centro.persistence.database import session_scope
from gestion_centro.domain.models import Minor, Stay
from gestion_centro.domain.documents import PersonalDocument
from gestion_centro.domain.education import EducationGoal, EducationUpdate, SchoolPlacement, SchoolRecord
from gestion_centro.domain.education_service import (
    create_education_goal, add_education_update, set_education_goal_status,
    create_school_placement, add_school_record, list_education_goals, list_school_placements, list_school_records,
    revise_education_update, update_education_goal,
    update_school_placement, update_school_record,
)
from gestion_centro.domain.health import HealthProfile, MedicationPlan, MedicationAdministration, VaccineRecord, VaccineDoseReview, VaccineCalendarItem, VaccineCalendarEdition
from gestion_centro.domain.health_service import (
    read_health_profile, save_health_profile, list_health_profile_versions, add_medication_plan,
    record_medication_administration, add_vaccine_record, list_medication_plans, list_medication_plan_versions,
    set_medication_schedules, update_medication_plan, list_daily_medication_schedule, record_vaccine_dose_review, list_vaccine_dose_reviews, list_vaccine_calendar_items,
    update_vaccine_record, list_vaccine_record_versions,
    update_medication_administration, list_medication_administration_versions,
)


class TreatmentsDialog(ResizableDialog):
    """Gestión general de tratamientos con prescripciones independientes por menor."""

    def __init__(self, factory, actor_id):
        super().__init__()
        self.factory, self.actor_id = factory, actor_id
        self.setWindowTitle("Tratamientos médicos")
        self.resize(1120, 700)
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Cada menor conserva su propia dosis, horarios, vigencia e historial. "
            "Al asignar un tratamiento a varios menores se crea una pauta individual para cada uno."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.table = QTableWidget(0, 4)
        configure_table_auto_resize(self.table)
        self.table.setHorizontalHeaderLabels(
            ["Tratamiento", "Menores vinculados", "Dosis y horarios individuales", "Vigencia"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        add = QPushButton("Añadir tratamiento y vincular menores")
        add.clicked.connect(self.add_treatment)
        open_minor = QPushButton("Abrir ficha del menor seleccionado")
        open_minor.clicked.connect(self.open_selected_minor)
        refresh = QPushButton("Actualizar")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(add)
        actions.addWidget(open_minor)
        actions.addStretch(1)
        actions.addWidget(refresh)
        layout.addLayout(actions)
        self.refresh()

    def refresh(self):
        from collections import defaultdict
        grouped = defaultdict(list)
        with session_scope(self.factory) as session:
            plans = session.scalars(
                select(MedicationPlan).order_by(MedicationPlan.medication_name, MedicationPlan.starts_on.desc())
            ).all()
            for plan in plans:
                minor = session.get(Minor, plan.minor_id)
                if minor is None:
                    continue
                grouped[plan.medication_name.casefold()].append((
                    plan.id, plan.medication_name,
                    f"{minor.given_names} {minor.family_names}".strip(),
                    plan.prescribed_dose,
                    ", ".join(item.time_of_day for item in plan.schedules) or plan.schedule_text,
                    plan.starts_on, plan.ends_on, plan.active, minor.id,
                ))
        self._rows = []
        ordered = sorted(grouped.values(), key=lambda rows: rows[0][1].casefold())
        self.table.setRowCount(len(ordered))
        for index, records in enumerate(ordered):
            records.sort(key=lambda item: (item[2].casefold(), item[0]))
            names = "\n".join(record[2] for record in records)
            doses = "\n".join(
                f"{record[2]}: {record[3]} · {record[4]}" for record in records
            )
            starts = min(record[5] for record in records)
            ends = [record[6] for record in records if record[6] is not None]
            active_count = sum(1 for record in records if record[7])
            vigencia = f"{len(records)} pauta(s) · {active_count} activa(s) · desde {starts:%d/%m/%Y}"
            if ends:
                vigencia += f" · hasta {max(ends):%d/%m/%Y}"
            values = [records[0][1], names, doses, vigencia]
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, records)
                self.table.setItem(index, column, cell)
            self.table.setRowHeight(index, max(48, 24 * len(records)))
            self._rows.append(records)

    def add_treatment(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Añadir tratamiento y vincular menores")
        dialog.resize(760, 700)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        medication = QLineEdit()
        dose = QLineEdit()
        pauta = QLineEdit()
        pauta.setPlaceholderText("Ej.: cada 8 horas, según prescripción")
        reference = QLineEdit()
        instructions = QTextEdit()
        instructions.setMaximumHeight(65)
        starts = QDateEdit(QDate.currentDate())
        starts.setCalendarPopup(True)
        ends = QDateEdit(QDate.currentDate())
        ends.setCalendarPopup(True)
        no_end = QCheckBox("Sin fecha final")
        no_end.setChecked(True)
        ends.setEnabled(False)
        no_end.toggled.connect(lambda checked: ends.setEnabled(not checked))
        form.addRow("Tratamiento / medicamento", medication)
        form.addRow("Dosis inicial (editable por menor)", dose)
        form.addRow("Pauta prescrita", pauta)
        form.addRow("Referencia de prescripción", reference)
        form.addRow("Instrucciones", instructions)
        form.addRow("Fecha de inicio", starts)
        form.addRow("Fecha de finalización", ends)
        form.addRow("", no_end)
        layout.addLayout(form)

        layout.addWidget(QLabel("Horarios: añade tantos como indique la prescripción"))
        schedule_table = QTableWidget(0, 2)
        schedule_table.setHorizontalHeaderLabels(["Hora", "Turno"])
        schedule_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        schedule_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        schedule_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        schedule_table.verticalHeader().setDefaultSectionSize(48)
        schedule_table.setMinimumHeight(96)
        layout.addWidget(schedule_table)
        schedule_actions = QHBoxLayout()
        add_time = QPushButton("Añadir horario")
        remove_time = QPushButton("Eliminar horario seleccionado")
        schedule_actions.addWidget(add_time)
        schedule_actions.addWidget(remove_time)
        schedule_actions.addStretch(1)
        layout.addLayout(schedule_actions)

        def append_schedule():
            row = schedule_table.rowCount()
            schedule_table.insertRow(row)
            time_widget = QTimeEdit(QTime(8, 0))
            time_widget.setDisplayFormat("HH:mm")
            time_widget.setMinimumHeight(42)
            time_widget.setMinimumWidth(110)
            shift_widget = QComboBox()
            shift_widget.addItem("Mañana", "morning")
            shift_widget.addItem("Tarde", "afternoon")
            shift_widget.addItem("Noche", "night")
            shift_widget.setMinimumHeight(42)
            schedule_table.setCellWidget(row, 0, time_widget)
            schedule_table.setCellWidget(row, 1, shift_widget)
            schedule_table.setRowHeight(row, max(48, time_widget.sizeHint().height() + 12, shift_widget.sizeHint().height() + 12))

        add_time.clicked.connect(append_schedule)
        remove_time.clicked.connect(
            lambda: schedule_table.removeRow(schedule_table.currentRow())
            if schedule_table.currentRow() >= 0 else None
        )
        append_schedule()

        layout.addWidget(QLabel("Selecciona uno o varios menores"))
        minors_table = QTableWidget(0, 3)
        minors_table.setHorizontalHeaderLabels(["Seleccionar", "Nombre y apellidos", "NIF/NIE"])
        minors_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        minors_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        minors_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        with session_scope(self.factory) as session:
            minors = session.scalars(
                select(Minor).where(Minor.active.is_(True))
                .order_by(Minor.family_names, Minor.given_names)
            ).all()
            minor_rows = [
                (minor.id, f"{minor.given_names} {minor.family_names}".strip(), minor.nif_nie or "—")
                for minor in minors
            ]
        minors_table.setRowCount(len(minor_rows))
        for row, (minor_id, full_name, identity) in enumerate(minor_rows):
            check = QCheckBox()
            minors_table.setCellWidget(row, 0, check)
            minors_table.setItem(row, 1, QTableWidgetItem(full_name))
            minors_table.setItem(row, 2, QTableWidgetItem(identity))
            minors_table.item(row, 1).setData(Qt.ItemDataRole.UserRole, minor_id)
        layout.addWidget(minors_table, 1)
        hint = QLabel(
            "Se crearán pautas independientes con estos datos iniciales. Después podrás cambiar "
            "dosis y horarios de cada menor desde su ficha sanitaria, sin modificar las demás."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        selected = [
            minors_table.item(row, 1).data(Qt.ItemDataRole.UserRole)
            for row in range(minors_table.rowCount())
            if minors_table.cellWidget(row, 0).isChecked()
        ]
        if not selected:
            QMessageBox.information(self, "Falta seleccionar menores", "Selecciona al menos un menor.")
            return
        schedules = []
        for row in range(schedule_table.rowCount()):
            time_value = schedule_table.cellWidget(row, 0).time().toString("HH:mm")
            shift_value = schedule_table.cellWidget(row, 1).currentData()
            schedules.append((time_value, shift_value))
        if not all(value.strip() for value in (medication.text(), dose.text(), pauta.text(), reference.text())):
            QMessageBox.warning(
                self, "Datos incompletos",
                "Tratamiento, dosis, pauta y referencia de prescripción son obligatorios."
            )
            return
        try:
            with session_scope(self.factory) as session:
                for minor_id in selected:
                    add_medication_plan(
                        session, actor_account_id=self.actor_id, minor_id=minor_id,
                        medication_name=medication.text().strip(),
                        prescribed_dose=dose.text().strip(),
                        schedule_text=pauta.text().strip(),
                        prescriber_reference=reference.text().strip(),
                        starts_on=starts.date().toPython(),
                        ends_on=None if no_end.isChecked() else ends.date().toPython(),
                        instructions=instructions.toPlainText(),
                        schedules=schedules,
                    )
            self.refresh()
            QMessageBox.information(
                self, "Tratamientos registrados",
                f"Se han creado {len(selected)} pautas individuales. Puedes personalizar dosis y horarios "
                "de cada menor desde su ficha sanitaria."
            )
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo registrar", str(exc))

    def open_selected_minor(self):
        row = self.table.currentRow()
        cell = self.table.item(row, 0) if row >= 0 else None
        if cell is None:
            QMessageBox.information(self, "Selecciona un tratamiento", "Selecciona un tratamiento de la lista.")
            return
        records = cell.data(Qt.ItemDataRole.UserRole) or []
        if not records:
            return
        picker = QDialog(self)
        picker.setWindowTitle("Seleccionar menor")
        picker_layout = QVBoxLayout(picker)
        combo = QComboBox()
        for record in records:
            combo.addItem(f"{record[2]} · {record[3]}", record[8])
        picker_layout.addWidget(QLabel("Abre la ficha sanitaria del menor que deseas revisar:"))
        picker_layout.addWidget(combo)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(picker.accept)
        buttons.rejected.connect(picker.reject)
        picker_layout.addWidget(buttons)
        if picker.exec() == QDialog.DialogCode.Accepted and combo.currentData():
            health = HealthDialog(self.factory, self.actor_id, minor_id=combo.currentData())
            health.exec()
            self.refresh()


class StaySelectorDialog(ResizableDialog):
    def __init__(self, factory, title, stay_id=None):
        super().__init__()
        self.factory = factory
        self.setWindowTitle(title)
        self.resize(860, 520)
        layout = QVBoxLayout(self)
        self.stay = QComboBox()
        with session_scope(factory) as session:
            stays = session.scalars(select(Stay).where(Stay.status == "active")
                .order_by(Stay.started_on.desc())).all()
            for s in stays:
                self.stay.addItem(f"{s.minor.nif_nie or s.minor.passport_number or 'Sin NIF/NIE'} · {s.minor.given_names} {s.minor.family_names}", s.id)
        if stay_id is not None:
            index = self.stay.findData(stay_id)
            if index >= 0:
                self.stay.setCurrentIndex(index)
        layout.addWidget(QLabel("Residente:"))
        layout.addWidget(self.stay)
        self.body = QVBoxLayout()
        layout.addLayout(self.body)


class EducationDialog(StaySelectorDialog):
    def __init__(self, factory, actor_id, stay_id=None):
        super().__init__(factory, "Seguimiento educativo y escolaridad", stay_id=stay_id)
        self.actor_id = actor_id
        form = QFormLayout()
        self.goal_title = QLineEdit()
        self.goal_description = QTextEdit()
        self.goal_description.setMinimumHeight(100)
        form.addRow("Objetivo", self.goal_title)
        form.addRow("Descripción", self.goal_description)
        self.body.addLayout(form)
        add = QPushButton("Crear objetivo")
        add.clicked.connect(self.create_goal)
        self.body.addWidget(add)
        self.goals = QTableWidget(0, 3)
        configure_table_auto_resize(self.goals)
        self.goals.setHorizontalHeaderLabels(["Objetivo", "Estado", "Fecha objetivo"])
        self.goals.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.goals.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.goals.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.body.addWidget(self.goals)
        self.updates = QTableWidget(0, 7)
        configure_table_auto_resize(self.updates)
        self.updates.setHorizontalHeaderLabels(["ID", "Fecha", "Área", "Observación", "Actuación", "Respuesta / seguimiento", "Autor"])
        self.updates.setColumnHidden(0, True)
        self.updates.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.updates.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.updates.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.body.addWidget(self.updates)
        actions = QHBoxLayout()
        for label, callback in [("Editar objetivo seleccionado", self.edit_goal),
                                ("Añadir seguimiento", self.add_update),
                                ("Rectificar seguimiento seleccionado", self.revise_update),
                                ("Cambiar estado", self.change_status),
                                ("Nueva escolarización", self.add_school)]:
            b = QPushButton(label); b.clicked.connect(callback); actions.addWidget(b)
        self.body.addLayout(actions)
        self.schools = QTableWidget(0, 4)
        configure_table_auto_resize(self.schools)
        self.schools.setHorizontalHeaderLabels(["Centro", "Curso", "Desde", "Hasta"])
        self.schools.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.schools.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.schools.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.body.addWidget(self.schools)
        self.school_records = QTableWidget(0, 5)
        configure_table_auto_resize(self.school_records)
        self.school_records.setHorizontalHeaderLabels(["ID", "Fecha", "Tipo", "Descripción", "Autor"])
        self.school_records.setColumnHidden(0, True)
        self.school_records.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.school_records.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.body.addWidget(self.school_records)
        school_actions = QHBoxLayout()
        add_record = QPushButton("Añadir registro al centro seleccionado")
        add_record.clicked.connect(self.add_school_record_ui)
        school_actions.addWidget(add_record)
        edit_placement = QPushButton("Editar escolarización")
        edit_placement.clicked.connect(self.edit_school_placement)
        school_actions.addWidget(edit_placement)
        edit_record = QPushButton("Editar registro escolar")
        edit_record.clicked.connect(self.edit_school_record)
        school_actions.addWidget(edit_record)
        end_placement = QPushButton("Finalizar escolarización seleccionada")
        end_placement.clicked.connect(self.end_school_placement)
        school_actions.addWidget(end_placement)
        self.body.addLayout(school_actions)
        self.schools.itemSelectionChanged.connect(self.refresh_school_records)
        self.stay.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        stay_id = self.stay.currentData()
        with session_scope(self.factory) as session:
            rows = list_education_goals(
                session, actor_account_id=self.actor_id, stay_id=stay_id) if stay_id else []
            data = [(g.id, g.title, g.status, g.target_date.isoformat() if g.target_date else "—") for g in rows]
            updates = [(u.id, u.created_at, u.category, u.objective_description, u.actions_taken,
                u.response_observed + (" · Seguimiento: " + u.follow_up if u.follow_up else ""),
                u.author_name_snapshot)
                for g in rows for u in g.updates]
            placements = list_school_placements(session, actor_account_id=self.actor_id, stay_id=stay_id) if stay_id else []
            school_data = [(p.id, p.school_name, p.course, p.started_on.strftime("%d/%m/%Y"),
                p.ended_on.strftime("%d/%m/%Y") if p.ended_on else "En curso") for p in placements]
        self.goals.setRowCount(len(data))
        for i, values in enumerate(data):
            item_id, *display = values
            for col, value in enumerate(display):
                cell = QTableWidgetItem(value)
                if col == 0: cell.setData(Qt.ItemDataRole.UserRole, item_id)
                self.goals.setItem(i, col, cell)
        updates.sort(key=lambda row: row[0], reverse=True)
        self.updates.setRowCount(len(updates))
        for i, (update_id, created, category, observation, actions, response, author) in enumerate(updates):
            values = [update_id, created.astimezone().strftime("%d/%m/%Y %H:%M"), category, observation, actions, response, author]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                if col == 0: cell.setData(Qt.ItemDataRole.UserRole, update_id)
                self.updates.setItem(i, col, cell)
        self.schools.setRowCount(len(school_data))
        for i, values in enumerate(school_data):
            placement_id, *display = values
            for col, value in enumerate(display):
                cell = QTableWidgetItem(value)
                if col == 0: cell.setData(Qt.ItemDataRole.UserRole, placement_id)
                self.schools.setItem(i, col, cell)
        if self.schools.rowCount():
            self.schools.selectRow(0)
        else:
            self.school_records.setRowCount(0)

    def selected_placement_id(self):
        row = self.schools.currentRow()
        cell = self.schools.item(row, 0) if row >= 0 else None
        return cell.data(Qt.ItemDataRole.UserRole) if cell else None

    def refresh_school_records(self):
        placement_id = self.selected_placement_id()
        with session_scope(self.factory) as session:
            rows = [(r.id, r.occurred_on, r.record_type, r.description, r.author_name_snapshot)
                for r in list_school_records(
                    session, actor_account_id=self.actor_id, placement_id=placement_id
                )] if placement_id else []
        rows.sort(key=lambda x: x[1], reverse=True)
        self.school_records.setRowCount(len(rows))
        for i, values in enumerate(rows):
            display = [values[0], values[1].strftime("%d/%m/%Y"), values[2], values[3], values[4]]
            for col, value in enumerate(display):
                cell = QTableWidgetItem(str(value))
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, values[0])
                self.school_records.setItem(i, col, cell)

    def create_goal(self):
        if not self.stay.currentData(): return
        try:
            with session_scope(self.factory) as session:
                create_education_goal(session, actor_account_id=self.actor_id,
                    stay_id=self.stay.currentData(), title=self.goal_title.text(),
                    description=self.goal_description.toPlainText())
            self.goal_title.clear(); self.goal_description.clear(); self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo crear", str(exc))

    def selected_goal(self):
        row = self.goals.currentRow()
        cell = self.goals.item(row, 0) if row >= 0 else None
        return cell.data(Qt.ItemDataRole.UserRole) if cell else None

    def edit_goal(self):
        goal_id = self.selected_goal()
        if not goal_id:
            QMessageBox.information(self, "Selecciona objetivo", "Selecciona primero un objetivo educativo.")
            return
        with session_scope(self.factory) as session:
            goal = session.get(EducationGoal, goal_id)
            if goal is None:
                QMessageBox.warning(self, "No disponible", "El objetivo ya no existe.")
                return
            values = (goal.title, goal.description, goal.target_date, goal.status)
        dialog = QDialog(self)
        dialog.setWindowTitle("Editar objetivo educativo")
        form = QFormLayout(dialog)
        title = QLineEdit(values[0])
        description = QTextEdit()
        description.setPlainText(values[1])
        target = QDateEdit(QDate.currentDate())
        target.setCalendarPopup(True)
        no_target = QCheckBox("Sin fecha objetivo")
        if values[2]:
            target.setDate(QDate(values[2].year, values[2].month, values[2].day))
        else:
            no_target.setChecked(True)
        target.setEnabled(not no_target.isChecked())
        no_target.toggled.connect(lambda checked: target.setEnabled(not checked))
        status = QComboBox()
        for label, key in [("Activo", "active"), ("Alcanzado", "achieved"),
                           ("Pausado", "paused"), ("Cerrado", "closed")]:
            status.addItem(label, key)
        status.setCurrentIndex(max(0, status.findData(values[3])))
        form.addRow("Objetivo", title)
        form.addRow("Descripción", description)
        form.addRow("Fecha objetivo", target)
        form.addRow("", no_target)
        form.addRow("Estado", status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            with session_scope(self.factory) as session:
                update_education_goal(
                    session, actor_account_id=self.actor_id, goal_id=goal_id,
                    title=title.text(), description=description.toPlainText(),
                    target_date=None if no_target.isChecked() else target.date().toPython(),
                    status=status.currentData(),
                )
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo editar", str(exc))

    def add_update(self):
        goal_id = self.selected_goal()
        if not goal_id:
            QMessageBox.information(self, "Selecciona", "Selecciona un objetivo.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Nuevo seguimiento educativo")
        dialog.resize(620, 560)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        category = QComboBox()
        mapping = [
            ("Autonomía", "autonomy"), ("Convivencia", "coexistence"),
            ("Emocional", "emotional"), ("Social", "social"),
            ("Aprendizaje", "learning"), ("Hábitos de salud", "health_habits"),
            ("Otra", "other"),
        ]
        for label, value in mapping:
            category.addItem(label, value)
        observation = QTextEdit()
        observation.setPlaceholderText("Describe hechos observables, evitando interpretaciones.")
        actions = QTextEdit()
        actions.setPlaceholderText("Indica qué actuaciones se realizaron.")
        response = QTextEdit()
        response.setPlaceholderText("Describe la respuesta observada.")
        follow_up = QTextEdit()
        follow_up.setPlaceholderText("Opcional: qué queda pendiente y cuándo revisarlo.")
        for widget in (observation, actions, response):
            widget.setMinimumHeight(75)
        follow_up.setMinimumHeight(60)
        form.addRow("Área", category)
        form.addRow("Observación objetiva", observation)
        form.addRow("Actuaciones realizadas", actions)
        form.addRow("Respuesta observada", response)
        form.addRow("Seguimiento pendiente (opcional)", follow_up)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        save = QPushButton("Guardar seguimiento")
        cancel = QPushButton("Cancelar")
        save.clicked.connect(dialog.accept)
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        try:
            with session_scope(self.factory) as session:
                add_education_update(
                    session, actor_account_id=self.actor_id, goal_id=goal_id,
                    category=category.currentData(),
                    objective_description=observation.toPlainText(),
                    actions_taken=actions.toPlainText(),
                    response_observed=response.toPlainText(),
                    follow_up=follow_up.toPlainText(),
                )
            QMessageBox.information(self, "Guardado", "Seguimiento añadido al historial.")
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo guardar", str(exc))

    def revise_update(self):
        row = self.updates.currentRow()
        cell = self.updates.item(row, 0) if row >= 0 else None
        update_id = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if not update_id:
            QMessageBox.information(self, "Selecciona", "Selecciona primero un seguimiento.")
            return
        with session_scope(self.factory) as session:
            selected_update = session.get(EducationUpdate, update_id)
            if selected_update is None:
                QMessageBox.warning(self, "No disponible", "El seguimiento seleccionado ya no existe.")
                return
            original_values = (
                selected_update.objective_description,
                selected_update.actions_taken,
                selected_update.response_observed,
                selected_update.follow_up or "",
            )
        dialog = QDialog(self)
        dialog.setWindowTitle("Revisar seguimiento educativo")
        dialog.resize(560, 430)
        layout = QVBoxLayout(dialog)
        hint = QLabel("Se muestran los datos actuales para que puedas corregir solo lo necesario. La nueva versión quedará vinculada y no sustituirá el original.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        observation = QTextEdit()
        actions = QTextEdit()
        response = QTextEdit()
        follow_up = QTextEdit()
        observation.setPlainText(original_values[0])
        actions.setPlainText(original_values[1])
        response.setPlainText(original_values[2])
        follow_up.setPlainText(original_values[3])
        observation.setMinimumHeight(65)
        actions.setMinimumHeight(65)
        response.setMinimumHeight(65)
        form.addRow("Observación corregida", observation)
        form.addRow("Actuaciones", actions)
        form.addRow("Respuesta observada", response)
        form.addRow("Seguimiento pendiente (opcional)", follow_up)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        save = QPushButton("Guardar nueva versión")
        cancel = QPushButton("Cancelar")
        save.clicked.connect(dialog.accept)
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            with session_scope(self.factory) as session:
                revise_education_update(session, actor_account_id=self.actor_id,
                    update_id=update_id,
                    objective_description=observation.toPlainText(),
                    actions_taken=actions.toPlainText(),
                    response_observed=response.toPlainText(),
                    follow_up=follow_up.toPlainText())
            QMessageBox.information(self, "Nueva versión guardada",
                "Se ha añadido una versión vinculada. El seguimiento original se conserva y queda registrada la persona que realizó el cambio.")
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo rectificar", str(exc))

    def change_status(self):
        goal_id = self.selected_goal()
        if not goal_id: return
        label, ok = QInputDialog.getItem(self, "Estado del objetivo", "Estado:",
            ["Activo", "Alcanzado", "Pausado", "Cerrado"], 0, False)
        if not ok: return
        value = {"Activo":"active","Alcanzado":"achieved","Pausado":"paused","Cerrado":"closed"}[label]
        try:
            with session_scope(self.factory) as session:
                set_education_goal_status(session, actor_account_id=self.actor_id, goal_id=goal_id, status=value)
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo cambiar", str(exc))

    def add_school(self):
        name, ok = QInputDialog.getText(self, "Escolarización", "Centro educativo:")
        if not ok or not name.strip(): return
        course, ok = QInputDialog.getText(self, "Escolarización", "Curso:")
        if not ok or not course.strip(): return
        try:
            with session_scope(self.factory) as session:
                create_school_placement(session, actor_account_id=self.actor_id,
                    stay_id=self.stay.currentData(), school_name=name, course=course,
                    started_on=date.today())
            QMessageBox.information(self, "Escolarización", "Centro registrado.")
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo guardar", str(exc))

    def edit_school_placement(self):
        placement_id = self.selected_placement_id()
        if not placement_id:
            QMessageBox.information(self, "Selecciona centro", "Selecciona primero una escolarización.")
            return
        with session_scope(self.factory) as session:
            placement = session.get(SchoolPlacement, placement_id)
            if placement is None:
                QMessageBox.warning(self, "No disponible", "La escolarización ya no existe.")
                return
            values = (placement.school_name, placement.course, placement.started_on,
                      placement.ended_on, placement.notes or "")
        dialog = QDialog(self)
        dialog.setWindowTitle("Editar escolarización")
        form = QFormLayout(dialog)
        name, course = QLineEdit(values[0]), QLineEdit(values[1])
        started, ended = QDateEdit(), QDateEdit()
        started.setCalendarPopup(True); ended.setCalendarPopup(True)
        started.setDate(QDate(values[2].year, values[2].month, values[2].day))
        no_end = QCheckBox("Continúa en este centro")
        if values[3]:
            ended.setDate(QDate(values[3].year, values[3].month, values[3].day))
        else:
            no_end.setChecked(True)
        ended.setEnabled(not no_end.isChecked())
        no_end.toggled.connect(lambda checked: ended.setEnabled(not checked))
        notes = QTextEdit(); notes.setPlainText(values[4])
        form.addRow("Centro educativo", name)
        form.addRow("Curso", course)
        form.addRow("Desde", started)
        form.addRow("Hasta", ended)
        form.addRow("", no_end)
        form.addRow("Notas", notes)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            with session_scope(self.factory) as session:
                update_school_placement(
                    session, actor_account_id=self.actor_id, placement_id=placement_id,
                    school_name=name.text(), course=course.text(),
                    started_on=started.date().toPython(),
                    ended_on=None if no_end.isChecked() else ended.date().toPython(),
                    notes=notes.toPlainText(),
                )
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo editar", str(exc))

    def edit_school_record(self):
        row = self.school_records.currentRow()
        cell = self.school_records.item(row, 0) if row >= 0 else None
        if cell is None:
            QMessageBox.information(self, "Selecciona registro", "Selecciona primero un registro escolar.")
            return
        record_id = cell.data(Qt.ItemDataRole.UserRole)
        with session_scope(self.factory) as session:
            record = session.get(SchoolRecord, record_id)
            if record is None:
                QMessageBox.warning(self, "No disponible", "El registro escolar ya no existe.")
                return
            values = (record.record_type, record.occurred_on, record.description)
        dialog = QDialog(self)
        dialog.setWindowTitle("Editar registro escolar")
        form = QFormLayout(dialog)
        kind = QComboBox()
        for label, key in [("Asistencia", "attendance"), ("Comportamiento", "behavior"),
                           ("Reunión", "meeting"), ("Tarea", "task"),
                           ("Logro", "achievement"), ("Otro", "other")]:
            kind.addItem(label, key)
        kind.setCurrentIndex(max(0, kind.findData(values[0])))
        occurred = QDateEdit(QDate(values[1].year, values[1].month, values[1].day))
        occurred.setCalendarPopup(True)
        description = QTextEdit(); description.setPlainText(values[2])
        form.addRow("Tipo", kind)
        form.addRow("Fecha", occurred)
        form.addRow("Descripción", description)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            with session_scope(self.factory) as session:
                update_school_record(
                    session, actor_account_id=self.actor_id, record_id=record_id,
                    record_type=kind.currentData(), occurred_on=occurred.date().toPython(),
                    description=description.toPlainText(),
                )
            self.refresh_school_records()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo editar", str(exc))

    def add_school_record_ui(self):
        placement_id = self.selected_placement_id()
        if not placement_id:
            QMessageBox.information(self, "Selecciona centro", "Selecciona primero un centro escolar.")
            return
        label, ok = QInputDialog.getItem(self, "Registro escolar", "Tipo:",
            ["Asistencia", "Comportamiento", "Reunión", "Tarea", "Logro", "Otro"], 0, False)
        if not ok: return
        record_type = {"Asistencia":"attendance","Comportamiento":"behavior","Reunión":"meeting",
            "Tarea":"task","Logro":"achievement","Otro":"other"}[label]
        description, ok = QInputDialog.getMultiLineText(self, "Registro escolar", "Descripción objetiva:")
        if not ok or not description.strip(): return
        try:
            with session_scope(self.factory) as session:
                add_school_record(session, actor_account_id=self.actor_id,
                    placement_id=placement_id, record_type=record_type,
                    occurred_on=date.today(), description=description)
            self.refresh_school_records()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo guardar", str(exc))

    def end_school_placement(self):
        placement_id = self.selected_placement_id()
        if not placement_id: return
        ended_on = QDate.currentDate().toPython()
        if QMessageBox.question(self, "Finalizar escolarización",
            "¿Registrar hoy como fecha de finalización del centro seleccionado?") != QMessageBox.StandardButton.Yes:
            return
        try:
            with session_scope(self.factory) as session:
                from gestion_centro.domain.education_service import end_school_placement
                end_school_placement(session, actor_account_id=self.actor_id,
                    placement_id=placement_id, ended_on=ended_on)
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo finalizar", str(exc))


class HealthDialog(StaySelectorDialog):
    def __init__(self, factory, actor_id, stay_id=None, minor_id=None):
        super().__init__(factory, "Ficha sanitaria y medicación", stay_id=None)
        self.actor_id = actor_id
        # La ficha sanitaria se selecciona por expediente permanente, no por ingreso.
        preferred_minor_id = minor_id
        with session_scope(factory) as session:
            if preferred_minor_id is None and stay_id:
                selected_stay = session.get(Stay, stay_id)
                preferred_minor_id = selected_stay.minor_id if selected_stay else None
            minors = session.scalars(select(Minor).order_by(Minor.active.desc(), Minor.family_names, Minor.given_names)).all()
            self.stay.clear()
            self.stay.addItem("Selecciona un residente…", None)
            for minor in minors:
                status = "" if minor.active else " · Inactivo"
                self.stay.addItem(
                    f"{(minor.nif_nie or minor.passport_number or 'Sin NIF/NIE')} · {minor.given_names} {minor.family_names}{status}",
                    minor.id,
                )
        if preferred_minor_id:
            index = self.stay.findData(preferred_minor_id)
            if index >= 0:
                self.stay.setCurrentIndex(index)
        self.resize(1050, 720)
        self.resident_context = QLabel("Selecciona un residente para consultar su información sanitaria.")
        self.resident_context.setWordWrap(True)
        self.resident_context.setStyleSheet(
            "background: #EAF2F8; color: #31536F; padding: 9px 12px; border-radius: 6px; font-weight: 600;"
        )
        self.body.addWidget(self.resident_context)
        self.tabs = QTabWidget()
        self.body.addWidget(self.tabs)

        profile_tab = QWidget()
        profile_layout = QVBoxLayout(profile_tab)
        form = QFormLayout()
        self.cip = QLineEdit()
        self.health_center = QComboBox(); self.health_center.setEditable(True)
        self.physician = QComboBox(); self.physician.setEditable(True)
        self.nurse = QComboBox(); self.nurse.setEditable(True)
        with session_scope(factory) as session:
            profiles = session.scalars(select(HealthProfile)).all()
        for widget, attribute in ((self.health_center, "health_center"), (self.physician, "physician"), (self.nurse, "nurse")):
            values = sorted({str(getattr(profile, attribute)).strip() for profile in profiles if getattr(profile, attribute) and str(getattr(profile, attribute)).strip()}, key=str.casefold)
            widget.addItem("", None)
            widget.addItems(values)
            widget.setCurrentIndex(0)
        self.health_card_expiry = QDateEdit(QDate.currentDate())
        self.health_card_expiry.setCalendarPopup(True)
        self.no_health_card_expiry = QCheckBox("Sin fecha de caducidad indicada")
        self.health_card_expiry.setEnabled(False)
        self.no_health_card_expiry.setChecked(True)
        self.no_health_card_expiry.toggled.connect(lambda checked: self.health_card_expiry.setEnabled(not checked))
        self.clinical_history = QTextEdit(); self.clinical_history.setMinimumHeight(90)
        self.allergies = QTextEdit(); self.allergies.setMinimumHeight(80)
        self.conditions = QTextEdit(); self.conditions.setMinimumHeight(80)
        self.emergency = QTextEdit(); self.emergency.setMinimumHeight(80)
        form.addRow("CIP", self.cip)
        form.addRow("Centro de salud", self.health_center)
        form.addRow("Facultativo", self.physician)
        form.addRow("Enfermería", self.nurse)
        form.addRow("Caducidad tarjeta sanitaria", self.health_card_expiry)
        form.addRow("", self.no_health_card_expiry)
        form.addRow("Historial clínico", self.clinical_history)
        form.addRow("Alergias", self.allergies)
        form.addRow("Condiciones relevantes", self.conditions)
        form.addRow("Instrucciones de emergencia", self.emergency)
        profile_layout.addLayout(form)
        profile_actions = QHBoxLayout()
        save = QPushButton("Guardar ficha sanitaria")
        save.clicked.connect(self.save_profile)
        history = QPushButton("Ver historial de cambios")
        history.clicked.connect(self.show_profile_history)
        report = QPushButton("Informe sanitario completo")
        report.clicked.connect(self.show_full_health_report)
        profile_actions.addWidget(save)
        profile_actions.addWidget(history)
        profile_actions.addWidget(report)
        profile_layout.addLayout(profile_actions)
        profile_layout.addStretch(1)
        self.tabs.addTab(profile_tab, "Ficha sanitaria")

        medication_tab = QWidget()
        medication_layout = QVBoxLayout(medication_tab)
        self.plans = QTableWidget(0, 5)
        configure_table_auto_resize(self.plans)
        self.plans.setHorizontalHeaderLabels(["Medicamento", "Dosis prescrita", "Pauta", "Vigencia", "Ingreso / estado"])
        self.plans.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.plans.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.plans.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.plans.setAlternatingRowColors(True)
        self.plans.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        medication_layout.addWidget(self.plans)
        plan_actions = QHBoxLayout()
        for label, callback in [("Registrar pauta prescrita", self.add_plan),
                                ("Editar pauta seleccionada", self.edit_plan),
                                ("Configurar horarios", self.configure_schedule),
                                ("Historial de cambios", self.show_plan_history)]:
            button = QPushButton(label); button.clicked.connect(callback); plan_actions.addWidget(button)
        medication_layout.addLayout(plan_actions)
        self.tabs.addTab(medication_tab, "Medicación y pautas")

        administration_tab = QWidget()
        administration_layout = QVBoxLayout(administration_tab)
        filters = QHBoxLayout()
        self.admin_day = QDateEdit(QDate.currentDate())
        self.admin_day.setCalendarPopup(True)
        self.admin_shift_filter = QComboBox()
        self.admin_shift_filter.addItem("Todos los turnos", None)
        self.admin_shift_filter.addItem("Mañana", "morning")
        self.admin_shift_filter.addItem("Tarde", "afternoon")
        self.admin_shift_filter.addItem("Noche", "night")
        filters.addWidget(QLabel("Fecha"))
        filters.addWidget(self.admin_day)
        filters.addWidget(QLabel("Turno"))
        filters.addWidget(self.admin_shift_filter)
        filters.addStretch(1)
        administration_layout.addLayout(filters)
        self.administrations = QTableWidget(0, 7)
        configure_table_auto_resize(self.administrations)
        self.administrations.setHorizontalHeaderLabels(["Hora prevista", "Turno", "Medicamento", "Dosis", "Estado", "Motivo / nota", "Registrado por"])
        self.administrations.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.administrations.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.administrations.setAlternatingRowColors(True)
        self.administrations.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        administration_layout.addWidget(self.administrations)
        administer_button = QPushButton("Registrar resultado de administración")
        administer_button.clicked.connect(self.administer)
        edit_administration_button = QPushButton("Rectificar administración seleccionada")
        edit_administration_button.clicked.connect(self.edit_administration)
        administration_history_button = QPushButton("Historial de administración")
        administration_history_button.clicked.connect(self.show_administration_history)
        administration_layout.addWidget(administer_button)
        administration_layout.addWidget(edit_administration_button)
        administration_layout.addWidget(administration_history_button)
        self.tabs.addTab(administration_tab, "Administraciones")

        vaccine_tab = QWidget()
        vaccine_layout = QVBoxLayout(vaccine_tab)
        self.vaccines = QTableWidget(0, 8)
        configure_table_auto_resize(self.vaccines)
        self.vaccines.setHorizontalHeaderLabels([
            "Vacuna", "Fecha", "Dosis", "Fabricante", "Producto", "Lote",
            "Centro / profesional", "Justificante",
        ])
        self.vaccines.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.vaccines.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.vaccines.setAlternatingRowColors(True)
        vaccine_layout.addWidget(self.vaccines)
        vaccine_hint = QLabel(
            "Las dosis del calendario son referencias documentales. La ausencia de un registro no significa que una vacuna esté pendiente. "
            "Solo una revisión individual realizada por un profesional puede confirmar ese estado."
        )
        vaccine_hint.setWordWrap(True)
        vaccine_layout.addWidget(vaccine_hint)
        self.vaccine_reviews = QTableWidget(0, 7)
        configure_table_auto_resize(self.vaccine_reviews)
        self.vaccine_reviews.setHorizontalHeaderLabels(
            ["Vacuna / referencia", "Categoría", "Estado", "Fecha orientativa", "Fecha de revisión", "Revisado por", "Fundamento"]
        )
        self.vaccine_reviews.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.vaccine_reviews.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.vaccine_reviews.setAlternatingRowColors(True)
        vaccine_layout.addWidget(QLabel("Revisiones individuales de dosis"))
        vaccine_layout.addWidget(self.vaccine_reviews)
        vaccine_actions = QHBoxLayout()
        catalog_button = QPushButton("Consultar calendarios oficiales")
        catalog_button.clicked.connect(self.show_vaccine_catalog)
        vaccine_button = QPushButton("Registrar vacuna administrada")
        vaccine_button.clicked.connect(self.add_vaccine)
        edit_vaccine_button = QPushButton("Editar vacuna seleccionada")
        edit_vaccine_button.clicked.connect(self.edit_vaccine)
        vaccine_history_button = QPushButton("Historial de vacuna")
        vaccine_history_button.clicked.connect(self.show_vaccine_history)
        review_button = QPushButton("Añadir revisión profesional")
        review_button.clicked.connect(self.add_vaccine_review)
        vaccine_actions.addWidget(catalog_button)
        vaccine_actions.addWidget(vaccine_button)
        vaccine_actions.addWidget(edit_vaccine_button)
        vaccine_actions.addWidget(vaccine_history_button)
        vaccine_actions.addWidget(review_button)
        vaccine_layout.addLayout(vaccine_actions)
        self.tabs.addTab(vaccine_tab, "Vacunas")

        self.admin_day.dateChanged.connect(self.refresh)
        self.admin_shift_filter.currentIndexChanged.connect(self.refresh)
        self.stay.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        minor_id = self.stay.currentData()
        if not minor_id:
            self.resident_context.setText("Selecciona un residente para consultar su información sanitaria.")
            self.cip.clear(); self.health_center.setCurrentText(""); self.physician.setCurrentText(""); self.nurse.setCurrentText("")
            self.clinical_history.clear(); self.allergies.clear(); self.conditions.clear(); self.emergency.clear()
            self.no_health_card_expiry.setChecked(True)
            self.plans.setRowCount(0); self.administrations.setRowCount(0); self.vaccines.setRowCount(0); self.vaccine_reviews.setRowCount(0)
            return
        with session_scope(self.factory) as session:
            minor = session.get(Minor, minor_id)
            active_stay = session.scalar(select(Stay).where(
                Stay.minor_id == minor_id, Stay.status == "active"
            ))
            profile = read_health_profile(session, actor_account_id=self.actor_id, minor_id=minor_id)
            plans = list_medication_plans(session, actor_account_id=self.actor_id, minor_id=minor_id)
            vaccine_rows = session.scalars(
                select(VaccineRecord).where(VaccineRecord.minor_id == minor_id)
                .order_by(VaccineRecord.administered_on.desc())
            ).all()
            vaccine_reviews = list_vaccine_dose_reviews(
                session, actor_account_id=self.actor_id, minor_id=minor_id
            )
            calendar_items = {
                item.id: item for item in session.scalars(select(VaccineCalendarItem)).all()
            }
            calendar_editions = {
                edition.id: edition for edition in session.scalars(select(VaccineCalendarEdition)).all()
            }
            health_documents = {
                document.id: document for document in session.scalars(
                    select(PersonalDocument).join(Stay, PersonalDocument.stay_id == Stay.id)
                    .where(Stay.minor_id == minor_id, PersonalDocument.category == "health")
                ).all()
            }
            daily_rows = list_daily_medication_schedule(
                session, actor_account_id=self.actor_id, minor_id=minor_id,
                day=self.admin_day.date().toPython()
            )
            stay_labels = {}
            for plan in plans:
                stay = session.get(Stay, plan.stay_id) if plan.stay_id else None
                if stay is None:
                    stay_labels[plan.id] = "Sin ingreso asociado · Histórica"
                elif stay.status == "active":
                    stay_labels[plan.id] = f"Ingreso actual · desde {stay.started_on:%d/%m/%Y}"
                else:
                    stay_labels[plan.id] = f"Ingreso cerrado · desde {stay.started_on:%d/%m/%Y}"
                if not plan.active:
                    stay_labels[plan.id] += " · Pauta inactiva"
            administration_rows = [
                row for row in daily_rows
                if self.admin_shift_filter.currentData() is None
                or row[1].shift == self.admin_shift_filter.currentData()
            ]
        resident_name = f"{(minor.nif_nie or minor.passport_number or 'Sin NIF/NIE')} · {minor.given_names} {minor.family_names}"
        if active_stay:
            self.resident_context.setText(
                f"{resident_name}  |  Ingreso activo desde {active_stay.started_on:%d/%m/%Y}  |  "
                "Las pautas de otros ingresos se muestran solo como historial."
            )
        else:
            self.resident_context.setText(
                f"{resident_name}  |  Sin ingreso activo  |  Consulta histórica disponible; "
                "no se pueden registrar administraciones de medicación."
            )
        self.cip.setText((profile.cip or "") if profile else "")
        self.health_center.setCurrentText((profile.health_center or "") if profile else "")
        self.physician.setCurrentText((profile.physician or "") if profile else "")
        self.nurse.setCurrentText((profile.nurse or "") if profile else "")
        self.clinical_history.setPlainText((profile.clinical_history or "") if profile else "")
        if profile and profile.health_card_expires_on:
            expiry = profile.health_card_expires_on
            self.health_card_expiry.setDate(QDate(expiry.year, expiry.month, expiry.day))
            self.no_health_card_expiry.setChecked(False)
        else:
            self.no_health_card_expiry.setChecked(True)
        self.allergies.setPlainText((profile.allergies or "") if profile else "")
        self.conditions.setPlainText((profile.relevant_conditions or "") if profile else "")
        self.emergency.setPlainText((profile.emergency_instructions or "") if profile else "")
        self.plans.setRowCount(len(plans))
        for i, plan in enumerate(plans):
            values = [
                plan.medication_name, plan.prescribed_dose, plan.schedule_text,
                f"{plan.starts_on:%d/%m/%Y} – {plan.ends_on:%d/%m/%Y}"
                if plan.ends_on else "Sin fecha final",
                stay_labels.get(plan.id, "—"),
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, plan.id)
                self.plans.setItem(i, col, cell)
        admin_rows = sorted(administration_rows, key=lambda item: item[2])
        self.administrations.setRowCount(len(admin_rows))
        for i, (plan, schedule, planned_at, record) in enumerate(admin_rows):
            status_label = {
                "administered": "Administrada", "refused": "Rechazada",
                "not_available": "No disponible",
            }.get(record.status, "Pendiente") if record else "Pendiente"
            values = [
                schedule.time_of_day,
                {"morning": "Mañana", "afternoon": "Tarde", "night": "Noche"}.get(
                    schedule.shift, schedule.shift
                ),
                plan.medication_name, plan.prescribed_dose, status_label,
                (record.note or "—") if record else "—",
                record.recorded_by_name_snapshot if record else "—",
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, (
                        plan.id, planned_at.isoformat(), schedule.shift,
                        record.id if record else None,
                    ))
                self.administrations.setItem(i, col, cell)
        self.vaccines.setRowCount(len(vaccine_rows))
        for i, record in enumerate(vaccine_rows):
            catalog_item = calendar_items.get(record.calendar_item_id) if record.calendar_item_id else None
            source_doc = health_documents.get(record.source_document_id) if record.source_document_id else None
            values = [
                record.vaccine_name, record.administered_on.strftime("%d/%m/%Y"),
                (record.dose_reference or "—") + (
                    f" · {catalog_item.display_name} · {catalog_item.dose_label}" if catalog_item else ""
                ), record.manufacturer or "—",
                record.product_name or "—", record.batch_number or "—",
                " · ".join(x for x in [record.administration_center, record.administering_professional] if x) or "—",
                source_doc.title if source_doc else "Sin justificante",
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, record.id)
                self.vaccines.setItem(i, col, cell)
        self.vaccine_reviews.setRowCount(len(vaccine_reviews))
        for i, review in enumerate(vaccine_reviews):
            item = calendar_items.get(review.calendar_item_id) if review.calendar_item_id else None
            edition = calendar_editions.get(item.edition_id) if item else None
            reference_label = (
                f"{item.display_name} · {item.dose_label} · {item.target_age_text}"
                + (f" · {edition.edition_code}" if edition else "")
                if item else "Revisión individual sin dosis del catálogo"
            )
            values = [
                reference_label,
                {"systematic": "Sistemática", "catch_up": "Acelerada / rescate",
                 "risk": "Grupo de riesgo", "campaign": "Campaña", "passive_immunization": "Inmunización pasiva"}.get(review.category, review.category),
                {"unverified": "Sin verificar", "pending_confirmed": "Pendiente confirmado",
                 "administered": "Administrada", "deferred": "Aplazada",
                 "not_administered": "No administrada", "not_applicable": "No aplicable"}.get(review.status, review.status),
                review.target_date.strftime("%d/%m/%Y") if review.target_date else "—",
                review.reviewed_at.strftime("%d/%m/%Y %H:%M"),
                review.reviewed_by_name_snapshot,
                review.rationale,
            ]
            for col, value in enumerate(values):
                self.vaccine_reviews.setItem(i, col, QTableWidgetItem(value))

    def show_profile_history(self):
        minor_id = self.stay.currentData()
        if not minor_id:
            QMessageBox.information(self, "Selecciona residente", "Selecciona un residente para consultar el historial.")
            return
        with session_scope(self.factory) as session:
            versions = list_health_profile_versions(
                session, actor_account_id=self.actor_id, minor_id=minor_id
            )
        dialog = QDialog(self)
        dialog.setWindowTitle("Historial de la ficha sanitaria")
        dialog.resize(900, 480)
        layout = QVBoxLayout(dialog)
        hint = QLabel("Cada fila representa una versión guardada. Los datos anteriores y nuevos quedan conservados; este historial no sustituye la valoración ni la documentación clínica.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        table = QTableWidget(len(versions), 4)
        configure_table_auto_resize(table)
        table.setHorizontalHeaderLabels(["Fecha y hora", "Profesional", "Datos anteriores", "Datos guardados"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setWordWrap(True)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        labels = {"allergies": "Alergias", "relevant_conditions": "Condiciones relevantes",
                  "emergency_instructions": "Instrucciones de emergencia"}
        for row, version in enumerate(versions):
            values = [
                version.changed_at.astimezone().strftime("%d/%m/%Y %H:%M"),
                version.changed_by_name_snapshot,
                json.dumps({labels.get(k, k): v for k, v in version.old_values.items()},
                           ensure_ascii=False, indent=2),
                json.dumps({labels.get(k, k): v for k, v in version.new_values.items()},
                           ensure_ascii=False, indent=2),
            ]
            for col, value in enumerate(values):
                table.setItem(row, col, QTableWidgetItem(value))
        layout.addWidget(table)
        close = QPushButton("Cerrar")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()


    def show_full_health_report(self):
        minor_id = self.stay.currentData()
        if not minor_id:
            QMessageBox.information(self, "Selecciona un menor", "Selecciona un menor para generar su informe.")
            return
        with session_scope(self.factory) as session:
            minor = session.get(Minor, minor_id)
            profile = read_health_profile(session, actor_account_id=self.actor_id, minor_id=minor_id)
            plans = list_medication_plans(session, actor_account_id=self.actor_id, minor_id=minor_id)
            vaccines = session.scalars(
                select(VaccineRecord).where(VaccineRecord.minor_id == minor_id)
                .order_by(VaccineRecord.administered_on.desc())
            ).all()
            administrations = {
                plan.id: sorted(plan.administrations, key=lambda item: item.scheduled_at, reverse=True)
                for plan in plans
            }
            plan_schedules = {
                plan.id: [(item.time_of_day, item.shift) for item in plan.schedules]
                for plan in plans
            }
            plan_versions = {
                plan.id: list_medication_plan_versions(
                    session, actor_account_id=self.actor_id, plan_id=plan.id
                )
                for plan in plans
            }
        esc = lambda value: escape(str(value if value not in (None, "") else "No consta"))
        birth = minor.birth_date.strftime("%d/%m/%Y") if minor.birth_date else "No consta"
        age = f"{minor.age} años" if minor.age is not None else "No consta"
        identity_rows = [
            ("Nombre y apellidos", f"{minor.given_names} {minor.family_names}"),
            ("Fecha de nacimiento / edad", f"{birth} / {age}"),
            ("País y localidad de nacimiento", f"{minor.birth_country or 'No consta'} · {minor.locality or 'No consta'}"),
            ("Nacionalidad", minor.nationality), ("NIF/NIE", minor.nif_nie),
            ("Pasaporte", minor.passport_number), ("CIP", (profile.cip if profile else None) or minor.cip),
            ("Dirección", minor.address), ("Código postal", minor.postal_code),
            ("Teléfono", minor.mobile_phone), ("Correo electrónico", minor.email),
            ("Centro de salud", (profile.health_center if profile else None) or minor.health_center),
            ("Facultativo", (profile.physician if profile else None) or minor.physician),
            ("Enfermería", (profile.nurse if profile else None) or minor.nurse),
            ("Caducidad tarjeta sanitaria", (
                (profile.health_card_expires_on if profile else None) or minor.health_card_expires_on
            ).strftime("%d/%m/%Y") if ((profile and profile.health_card_expires_on) or minor.health_card_expires_on) else None),
        ]
        rows_html = "".join(
            f"<tr><th>{esc(label)}</th><td>{esc(value)}</td></tr>" for label, value in identity_rows
        )
        clinical = [
            ("Historial clínico", (profile.clinical_history if profile else None) or minor.clinical_history),
            ("Alergias", profile.allergies if profile else None),
            ("Condiciones relevantes", profile.relevant_conditions if profile else None),
            ("Instrucciones de emergencia", profile.emergency_instructions if profile else None),
        ]
        clinical_html = "".join(
            f"<h3>{esc(label)}</h3><p>{esc(value).replace(chr(10), '<br>')}</p>"
            for label, value in clinical
        )
        treatment_sections = []
        for plan in sorted(plans, key=lambda item: (item.starts_on, item.medication_name.casefold()), reverse=True):
            state = "Activa" if plan.active else "Inactiva / finalizada"
            end = plan.ends_on.strftime("%d/%m/%Y") if plan.ends_on else "Sin fecha final"
            schedule = ", ".join(
                f"{time_text} ({ {'morning':'mañana','afternoon':'tarde','night':'noche'}.get(shift,shift) })"
                for time_text, shift in plan_schedules.get(plan.id, [])
            ) or plan.schedule_text
            treatment_sections.append(
                f"<h3>{esc(plan.medication_name)} · {esc(state)}</h3>"
                f"<p><b>Dosis:</b> {esc(plan.prescribed_dose)} · <b>Pauta:</b> {esc(plan.schedule_text)}<br>"
                f"<b>Horarios:</b> {esc(schedule)}<br><b>Vigencia:</b> {plan.starts_on:%d/%m/%Y} – {esc(end)}<br>"
                f"<b>Prescripción:</b> {esc(plan.prescriber_reference)}<br>"
                f"<b>Instrucciones:</b> {esc(plan.instructions)}</p>"
            )
            versions = plan_versions.get(plan.id, [])
            if versions:
                treatment_sections.append(
                    "<p><b>Historial de cambios de la pauta:</b></p><ul>"
                    + "".join(
                        f"<li>{version.changed_at.strftime('%d/%m/%Y %H:%M')} · "
                        f"{esc(version.changed_by_name_snapshot)} · "
                        f"{esc(version.old_values.get('prescribed_dose', 'Alta inicial'))} → "
                        f"{esc(version.new_values.get('prescribed_dose', '—'))} · "
                        f"{esc(version.new_values.get('schedule_text', '—'))}</li>"
                        for version in versions
                    ) + "</ul>"
                )
            events = administrations.get(plan.id, [])
            if events:
                treatment_sections.append(
                    "<table><tr><th>Fecha/hora prevista</th><th>Resultado</th><th>Nota</th><th>Registrado por</th></tr>"
                    + "".join(
                        "<tr>"
                        f"<td>{event.scheduled_at.strftime('%d/%m/%Y %H:%M')}</td>"
                        f"<td>{esc({'administered':'Administrada','refused':'Rechazada','not_available':'No disponible'}.get(event.status,event.status))}</td>"
                        f"<td>{esc(event.note)}</td><td>{esc(event.recorded_by_name_snapshot)}</td></tr>"
                        for event in events
                    ) + "</table>"
                )
        vaccine_html = (
            "<table><tr><th>Vacuna</th><th>Fecha</th><th>Dosis</th><th>Fabricante / lote</th><th>Centro / profesional</th></tr>"
            + "".join(
                f"<tr><td>{esc(item.vaccine_name)}</td><td>{item.administered_on:%d/%m/%Y}</td>"
                f"<td>{esc(item.dose_reference)}</td><td>{esc(item.manufacturer)} / {esc(item.batch_number)}</td>"
                f"<td>{esc(item.administration_center)} / {esc(item.administering_professional)}</td></tr>"
                for item in vaccines
            ) + "</table>" if vaccines else "<p>No constan vacunas registradas.</p>"
        )
        html = f"""
        <html><head><meta charset="utf-8"><style>
        body {{ font-family: Arial; color: #243247; font-size: 10pt; }}
        h1 {{ color: #175c8e; }} h2 {{ color: #31536f; border-bottom: 1px solid #ccd7e2; }}
        h3 {{ color: #31536f; margin-bottom: 4px; }}
        table {{ border-collapse: collapse; width: 100%; margin: 8px 0 14px; }}
        th, td {{ border: 1px solid #d5dee8; padding: 6px; text-align: left; vertical-align: top; }}
        th {{ background: #edf2f7; }} p {{ margin-top: 3px; }}
        </style></head><body>
        <h1>Informe sanitario completo</h1>
        <p><b>Menor:</b> {esc(minor.given_names)} {esc(minor.family_names)} ·
        <b>Fecha de emisión:</b> {date.today():%d/%m/%Y}</p>
        <h2>Datos personales y sanitarios</h2><table>{rows_html}</table>
        <h2>Información clínica</h2>{clinical_html}
        <h2>Tratamientos actuales e históricos y administraciones</h2>
        {''.join(treatment_sections) if treatment_sections else '<p>No constan tratamientos registrados.</p>'}
        <h2>Historial de vacunación</h2>{vaccine_html}
        <p><i>Documento de consulta generado a partir de los registros de la aplicación. No sustituye una prescripción ni un informe emitido por un profesional sanitario.</i></p>
        </body></html>
        """
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Informe sanitario · {minor.given_names} {minor.family_names}")
        dialog.resize(980, 760)
        layout = QVBoxLayout(dialog)
        preview = QTextEdit()
        preview.setReadOnly(True)
        preview.setHtml(html)
        layout.addWidget(preview, 1)
        actions = QHBoxLayout()
        export = QPushButton("Guardar informe en PDF")
        close = QPushButton("Cerrar")
        export.clicked.connect(lambda: self._export_health_report_pdf(html))
        close.clicked.connect(dialog.accept)
        actions.addWidget(export)
        actions.addStretch(1)
        actions.addWidget(close)
        layout.addLayout(actions)
        dialog.exec()

    def _export_health_report_pdf(self, html):
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar informe sanitario", "Informe_sanitario.pdf", "Documento PDF (*.pdf)"
        )
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(path)
        document = QTextDocument()
        document.setHtml(html)
        document.print_(printer)
        QMessageBox.information(self, "Informe guardado", f"El informe se ha guardado en:\n{path}")

    def save_profile(self):
        if not self.stay.currentData():
            QMessageBox.information(self, "Selecciona residente", "Selecciona un residente antes de guardar.")
            return
        try:
            with session_scope(self.factory) as session:
                save_health_profile(
                    session, actor_account_id=self.actor_id, minor_id=self.stay.currentData(),
                    allergies=self.allergies.toPlainText(),
                    relevant_conditions=self.conditions.toPlainText(),
                    emergency_instructions=self.emergency.toPlainText(),
                    cip=self.cip.text(), health_center=self.health_center.currentText(),
                    physician=self.physician.currentText(), nurse=self.nurse.currentText(),
                    health_card_expires_on=(
                        None if self.no_health_card_expiry.isChecked()
                        else self.health_card_expiry.date().toPython()
                    ),
                    clinical_history=self.clinical_history.toPlainText(),
                )
            QMessageBox.information(self, "Ficha sanitaria", "Datos guardados y auditados.")
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo guardar", str(exc))

    def _read_schedules(self, text):
        schedules = []
        for line in text.splitlines():
            if not line.strip():
                continue
            parts = [part.strip() for part in line.split("|", 1)]
            if len(parts) != 2:
                raise ValueError("Usa el formato HH:MM|morning, HH:MM|afternoon o HH:MM|night.")
            schedules.append((parts[0], parts[1].lower()))
        if not schedules:
            raise ValueError("Indica al menos un horario prescrito.")
        return schedules

    def edit_plan(self):
        row = self.plans.currentRow()
        cell = self.plans.item(row, 0) if row >= 0 else None
        if not cell:
            QMessageBox.information(self, "Selecciona pauta", "Selecciona primero una pauta.")
            return
        self.add_plan(cell.data(Qt.ItemDataRole.UserRole))

    def add_plan(self, plan_id=None):
        existing = None
        schedule_rows = []
        if plan_id:
            try:
                with session_scope(self.factory) as session:
                    existing = session.get(MedicationPlan, plan_id)
                    if existing is None or existing.minor_id != self.stay.currentData():
                        raise ValueError("La pauta ya no existe o no corresponde al residente seleccionado.")
                    schedule_rows = [(item.time_of_day, item.shift) for item in existing.schedules]
                    values = {
                        "medication_name": existing.medication_name,
                        "prescribed_dose": existing.prescribed_dose,
                        "schedule_text": existing.schedule_text,
                        "prescriber_reference": existing.prescriber_reference,
                        "starts_on": existing.starts_on,
                        "ends_on": existing.ends_on,
                        "active": existing.active,
                        "instructions": existing.instructions or "",
                    }
            except (ValueError, PermissionError) as exc:
                QMessageBox.warning(self, "No se puede editar la pauta", str(exc))
                return
        dialog = QDialog(self)
        dialog.setWindowTitle("Editar pauta prescrita" if plan_id else "Registrar pauta prescrita")
        dialog.resize(560, 540)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        medication = QLineEdit()
        dose = QLineEdit()
        instructions = QTextEdit(); instructions.setMaximumHeight(75)
        extra_instructions = QTextEdit(); extra_instructions.setMaximumHeight(60)
        reference = QLineEdit()
        schedules = QTextEdit()
        schedules.setPlaceholderText("Una por línea: 08:00|morning")
        starts = QDateEdit(QDate.currentDate())
        starts.setCalendarPopup(True)
        ends = QDateEdit(QDate.currentDate())
        ends.setCalendarPopup(True)
        no_end = QCheckBox("Sin fecha final")
        no_end.setChecked(True)
        active = QCheckBox("Pauta activa")
        active.setChecked(True)
        if existing:
            medication.setText(values["medication_name"])
            dose.setText(values["prescribed_dose"])
            instructions.setPlainText(values["schedule_text"])
            extra_instructions.setPlainText(values["instructions"])
            reference.setText(values["prescriber_reference"])
            starts.setDate(QDate(values["starts_on"].year, values["starts_on"].month, values["starts_on"].day))
            if values["ends_on"]:
                ends.setDate(QDate(values["ends_on"].year, values["ends_on"].month, values["ends_on"].day))
                no_end.setChecked(False)
            active.setChecked(values["active"])
            schedules.setPlainText("\\n".join(f"{time_text}|{shift}" for time_text, shift in schedule_rows))
        no_end.toggled.connect(lambda checked: ends.setEnabled(not checked))
        ends.setEnabled(not no_end.isChecked())
        form.addRow("Medicamento", medication)
        form.addRow("Dosis prescrita", dose)
        form.addRow("Pauta / frecuencia prescrita", instructions)
        form.addRow("Instrucciones adicionales", extra_instructions)
        form.addRow("Referencia de prescripción", reference)
        form.addRow("Inicio de vigencia", starts)
        form.addRow("Fin de vigencia", ends)
        form.addRow("", no_end)
        form.addRow("", active)
        form.addRow("Horarios prescritos", schedules)
        layout.addLayout(form)
        hint = QLabel("Transcribe los datos de la prescripción vigente. La aplicación no prescribe ni modifica indicaciones clínicas.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if not self.stay.currentData():
            QMessageBox.information(self, "Selecciona residente", "Selecciona un residente antes de registrar una pauta.")
            return
        try:
            parsed_schedules = self._read_schedules(schedules.toPlainText())
            if not medication.text().strip() or not dose.text().strip() or not reference.text().strip():
                raise ValueError("Medicamento, dosis y referencia de prescripción son obligatorios.")
            with session_scope(self.factory) as session:
                if plan_id:
                    update_medication_plan(
                        session, actor_account_id=self.actor_id, plan_id=plan_id,
                        medication_name=medication.text().strip(),
                        prescribed_dose=dose.text().strip(),
                        schedule_text=instructions.toPlainText().strip(),
                        prescriber_reference=reference.text().strip(),
                        starts_on=starts.date().toPython(),
                        ends_on=None if no_end.isChecked() else ends.date().toPython(),
                        instructions=extra_instructions.toPlainText(),
                        schedules=parsed_schedules,
                        active=active.isChecked(),
                    )
                else:
                    active_stay = session.scalar(select(Stay).where(
                        Stay.minor_id == self.stay.currentData(), Stay.status == "active"
                    ))
                    if active_stay is None:
                        raise ValueError(
                            "Para registrar una pauta de medicación, el residente debe tener un ingreso activo."
                        )
                    add_medication_plan(
                        session, actor_account_id=self.actor_id, stay_id=active_stay.id,
                        medication_name=medication.text().strip(), prescribed_dose=dose.text().strip(),
                        schedule_text=instructions.toPlainText().strip(),
                        prescriber_reference=reference.text().strip(),
                        starts_on=starts.date().toPython(),
                        ends_on=None if no_end.isChecked() else ends.date().toPython(),
                        instructions=extra_instructions.toPlainText(),
                        schedules=parsed_schedules,
                    )
            self.refresh()
            QMessageBox.information(
                self, "Pauta actualizada" if plan_id else "Pauta registrada",
                "Se ha guardado una nueva versión de la pauta. El historial anterior se conserva."
                if plan_id else "La pauta y sus horarios han quedado registrados."
            )
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo guardar la pauta", str(exc))

    def show_plan_history(self):
        row = self.plans.currentRow()
        cell = self.plans.item(row, 0) if row >= 0 else None
        if not cell:
            QMessageBox.information(self, "Selecciona pauta", "Selecciona primero una pauta.")
            return
        plan_id = cell.data(Qt.ItemDataRole.UserRole)
        with session_scope(self.factory) as session:
            versions = list_medication_plan_versions(
                session, actor_account_id=self.actor_id, plan_id=plan_id
            )
        dialog = QDialog(self)
        dialog.setWindowTitle("Historial de la pauta de medicación")
        dialog.resize(980, 520)
        layout = QVBoxLayout(dialog)
        hint = QLabel(
            "Historial de cambios de la pauta prescrita. Las administraciones ya registradas "
            "se conservan como eventos independientes y no se modifican al cambiar horarios."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        table = QTableWidget(len(versions), 4)
        configure_table_auto_resize(table)
        table.setHorizontalHeaderLabels(["Fecha y hora", "Profesional", "Datos anteriores", "Datos guardados"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setWordWrap(True)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        labels = {
            "medication_name": "Medicamento", "prescribed_dose": "Dosis prescrita",
            "schedule_text": "Pauta", "prescriber_reference": "Referencia",
            "starts_on": "Inicio", "ends_on": "Fin", "instructions": "Instrucciones",
            "active": "Activa", "schedules": "Horarios",
        }
        for row_index, version in enumerate(versions):
            def display(values):
                translated = {labels.get(key, key): value for key, value in values.items()}
                return json.dumps(translated, ensure_ascii=False, indent=2)
            values = [
                version.changed_at.astimezone().strftime("%d/%m/%Y %H:%M"),
                version.changed_by_name_snapshot,
                display(version.old_values), display(version.new_values),
            ]
            for col, value in enumerate(values):
                table.setItem(row_index, col, QTableWidgetItem(value))
        layout.addWidget(table)
        close = QPushButton("Cerrar")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def configure_schedule(self):
        row = self.plans.currentRow()
        cell = self.plans.item(row, 0) if row >= 0 else None
        if not cell:
            QMessageBox.information(self, "Selecciona pauta", "Selecciona primero una pauta.")
            return
        schedule_text, ok = QInputDialog.getMultiLineText(
            self, "Horarios prescritos",
            "Una hora por línea: HH:MM|morning, HH:MM|afternoon o HH:MM|night",
        )
        if not ok:
            return
        try:
            schedules = self._read_schedules(schedule_text)
            with session_scope(self.factory) as session:
                set_medication_schedules(
                    session, actor_account_id=self.actor_id,
                    plan_id=cell.data(Qt.ItemDataRole.UserRole), schedules=schedules,
                )
            self.refresh()
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudieron configurar horarios", str(exc))

    def administer(self):
        row = self.administrations.currentRow()
        cell = self.administrations.item(row, 0) if row >= 0 else None
        if not cell:
            QMessageBox.information(self, "Selecciona dosis", "Selecciona una dosis prevista del cuadrante.")
            return
        plan_id, planned_iso, shift, existing_record_id = cell.data(Qt.ItemDataRole.UserRole)
        if existing_record_id:
            QMessageBox.information(self, "Ya registrada", "Esta dosis ya tiene un registro.")
            return
        label, ok = QInputDialog.getItem(
            self, "Administración", "Resultado:",
            ["Administrada", "Rechazada", "No disponible"], 0, False,
        )
        if not ok:
            return
        status = {
            "Administrada": "administered", "Rechazada": "refused",
            "No disponible": "not_available",
        }[label]
        note = ""
        if status != "administered":
            note, ok = QInputDialog.getMultiLineText(self, "Motivo", "Motivo obligatorio:")
            if not ok or not note.strip():
                return
        try:
            with session_scope(self.factory) as session:
                record_medication_administration(
                    session, actor_account_id=self.actor_id, plan_id=plan_id,
                    scheduled_at=datetime.fromisoformat(planned_iso),
                    status=status, shift=shift, note=note,
                )
            self.refresh()
            QMessageBox.information(self, "Administración", "Registro añadido.")
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo registrar", str(exc))


    def edit_administration(self):
        row = self.administrations.currentRow()
        cell = self.administrations.item(row, 0) if row >= 0 else None
        data = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if not data or not data[3]:
            QMessageBox.information(self, "Selecciona administración", "Selecciona un registro de administración ya guardado.")
            return
        administration_id = data[3]
        with session_scope(self.factory) as session:
            record = session.get(MedicationAdministration, administration_id)
            if record is None:
                QMessageBox.warning(self, "No disponible", "El registro ya no existe.")
                return
            values = (record.scheduled_at, record.status, record.shift, record.note or "")
        dialog = QDialog(self)
        dialog.setWindowTitle("Rectificar administración de medicación")
        form = QFormLayout(dialog)
        scheduled = QDateTimeEdit(QDateTime.fromPython(values[0].astimezone()))
        scheduled.setCalendarPopup(True)
        scheduled.setDisplayFormat("dd/MM/yyyy HH:mm")
        status = QComboBox()
        for label, key in [("Administrada", "administered"),
                           ("Rechazada", "refused"), ("No disponible", "not_available")]:
            status.addItem(label, key)
        status.setCurrentIndex(max(0, status.findData(values[1])))
        shift = QComboBox()
        for label, key in [("Mañana", "morning"), ("Tarde", "afternoon"),
                           ("Noche", "night"), ("Sin especificar", "unspecified")]:
            shift.addItem(label, key)
        shift.setCurrentIndex(max(0, shift.findData(values[2])))
        note = QTextEdit()
        note.setPlainText(values[3])
        form.addRow("Fecha y hora prevista", scheduled)
        form.addRow("Resultado", status)
        form.addRow("Turno", shift)
        form.addRow("Motivo / nota", note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        moment = scheduled.dateTime().toPython()
        moment = moment.astimezone(timezone.utc) if moment.tzinfo else moment.astimezone().astimezone(timezone.utc)
        try:
            with session_scope(self.factory) as session:
                update_medication_administration(
                    session, actor_account_id=self.actor_id,
                    administration_id=administration_id, scheduled_at=moment,
                    status=status.currentData(), shift=shift.currentData(),
                    note=note.toPlainText(),
                )
            self.refresh()
            QMessageBox.information(self, "Administración rectificada", "Se ha guardado la nueva versión y se conserva el registro anterior.")
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo rectificar", str(exc))

    def show_administration_history(self):
        row = self.administrations.currentRow()
        cell = self.administrations.item(row, 0) if row >= 0 else None
        data = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if not data or not data[3]:
            QMessageBox.information(self, "Selecciona administración", "Selecciona un registro guardado.")
            return
        with session_scope(self.factory) as session:
            versions = list_medication_administration_versions(
                session, actor_account_id=self.actor_id, administration_id=data[3]
            )
        dialog = QDialog(self)
        dialog.setWindowTitle("Historial de administraciones")
        dialog.resize(900, 500)
        layout = QVBoxLayout(dialog)
        table = QTableWidget(len(versions), 4)
        configure_table_auto_resize(table)
        table.setHorizontalHeaderLabels(["Fecha", "Profesional", "Datos anteriores", "Datos nuevos"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for index, version in enumerate(versions):
            values = [
                version.changed_at.astimezone().strftime("%d/%m/%Y %H:%M"),
                version.changed_by_name_snapshot,
                json.dumps(version.old_values, ensure_ascii=False, indent=2),
                json.dumps(version.new_values, ensure_ascii=False, indent=2),
            ]
            for col, value in enumerate(values):
                table.setItem(index, col, QTableWidgetItem(value))
        layout.addWidget(table)
        close = QPushButton("Cerrar")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def show_vaccine_catalog(self):
        """Consulta las ediciones documentales sin convertirlas en pautas automáticas."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Catálogos y calendarios de vacunación")
        dialog.resize(1120, 720)
        layout = QVBoxLayout(dialog)

        intro = QLabel(
            "Consulta de fuentes oficiales versionadas. Los calendarios son referencias documentales: "
            "no generan dosis pendientes ni sustituyen la valoración de un profesional sanitario."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        filters = QHBoxLayout()
        edition_filter = QComboBox()
        category_filter = QComboBox()
        category_filter.addItem("Todas las categorías", None)
        category_labels = {
            "systematic": "Sistemática", "catch_up": "Acelerada / rescate",
            "risk": "Grupos de riesgo", "campaign": "Campaña",
            "passive_immunization": "Inmunización pasiva",
        }
        for key, label in category_labels.items():
            category_filter.addItem(label, key)
        filters.addWidget(QLabel("Edición"))
        filters.addWidget(edition_filter, 3)
        filters.addWidget(QLabel("Categoría"))
        filters.addWidget(category_filter, 1)
        layout.addLayout(filters)

        source_label = QLabel()
        source_label.setWordWrap(True)
        source_label.setStyleSheet(
            "background: #EAF2F8; color: #31536F; padding: 8px 10px; border-radius: 6px;"
        )
        layout.addWidget(source_label)

        table = QTableWidget(0, 6)
        configure_table_auto_resize(table)
        table.setHorizontalHeaderLabels(["Vacuna", "Tipo de referencia", "Dosis / secuencia documental", "Edad / población", "Categoría", "Notas y condiciones de la fuente"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setAlternatingRowColors(True)
        table.setWordWrap(True)
        layout.addWidget(table)

        with session_scope(self.factory) as session:
            editions = session.scalars(
                select(VaccineCalendarEdition).order_by(
                    VaccineCalendarEdition.effective_from.desc(),
                    VaccineCalendarEdition.jurisdiction,
                    VaccineCalendarEdition.title,
                )
            ).all()
            edition_rows = []
            for edition in editions:
                items = list_vaccine_calendar_items(
                    session, actor_account_id=self.actor_id, edition_id=edition.id
                )
                edition_rows.append({
                    "id": edition.id,
                    "label": f"{edition.jurisdiction} · {edition.title} · {edition.edition_code}",
                    "title": edition.title,
                    "jurisdiction": edition.jurisdiction,
                    "effective_from": edition.effective_from,
                    "effective_until": edition.effective_until,
                    "source_title": edition.source_title,
                    "source_reference": edition.source_reference,
                    "source_url": edition.source_url,
                    "items": [
                        (item.display_name, item.entry_kind, item.dose_label, item.target_age_text,
                         item.category, item.documentary_note or "—", item.source_page or "—")
                        for item in items
                    ],
                })

        if not edition_rows:
            layout.addWidget(QLabel("Todavía no hay ediciones documentales cargadas."))
        else:
            for edition in edition_rows:
                edition_filter.addItem(edition["label"], edition["id"])
            def refresh_catalog():
                selected_id = edition_filter.currentData()
                selected = next((item for item in edition_rows if item["id"] == selected_id), None)
                if selected is None:
                    table.setRowCount(0)
                    source_label.setText("No hay una edición seleccionada.")
                    return
                end = selected["effective_until"].strftime("%d/%m/%Y") if selected["effective_until"] else "sin fecha final registrada"
                source_label.setText(
                    f"{selected['jurisdiction']} · Vigencia desde {selected['effective_from']:%d/%m/%Y} · "
                    f"Hasta {end}\nFuente: {selected['source_title']} · {selected['source_reference']}\n"
                    f"Documento: {selected['source_url']}"
                )
                category = category_filter.currentData()
                rows = [row for row in selected["items"] if category is None or row[4] == category]
                table.setRowCount(len(rows))
                for row_index, row in enumerate(rows):
                    values = [row[0], "Secuencia completa" if row[1] == "schedule" else "Dosis individual", row[2], row[3], category_labels.get(row[4], row[4]), row[5]]
                    for column, value in enumerate(values):
                        cell = QTableWidgetItem(str(value))
                        if column == 5 and row[6] != "—":
                            cell.setToolTip(f"Página de la fuente: {row[6]}")
                        table.setItem(row_index, column, cell)
                table.resizeRowsToContents()
            edition_filter.currentIndexChanged.connect(refresh_catalog)
            category_filter.currentIndexChanged.connect(refresh_catalog)
            refresh_catalog()

        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(dialog.reject)
        close.accepted.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def edit_vaccine(self):
        row = self.vaccines.currentRow()
        cell = self.vaccines.item(row, 0) if row >= 0 else None
        if not cell:
            QMessageBox.information(self, "Selecciona vacuna", "Selecciona primero un registro vacunal.")
            return
        self.add_vaccine(cell.data(Qt.ItemDataRole.UserRole))

    def show_vaccine_history(self):
        row = self.vaccines.currentRow()
        cell = self.vaccines.item(row, 0) if row >= 0 else None
        if not cell:
            QMessageBox.information(self, "Selecciona vacuna", "Selecciona primero un registro vacunal.")
            return
        with session_scope(self.factory) as session:
            versions = list_vaccine_record_versions(
                session, actor_account_id=self.actor_id,
                record_id=cell.data(Qt.ItemDataRole.UserRole)
            )
        dialog = QDialog(self)
        dialog.setWindowTitle("Historial del registro vacunal")
        dialog.resize(950, 520)
        layout = QVBoxLayout(dialog)
        table = QTableWidget(len(versions), 4)
        configure_table_auto_resize(table)
        table.setHorizontalHeaderLabels(["Fecha y hora", "Profesional", "Datos anteriores", "Datos guardados"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setWordWrap(True)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for row_index, version in enumerate(versions):
            values = [
                version.changed_at.astimezone().strftime("%d/%m/%Y %H:%M"),
                version.changed_by_name_snapshot,
                json.dumps(version.old_values, ensure_ascii=False, indent=2),
                json.dumps(version.new_values, ensure_ascii=False, indent=2),
            ]
            for col, value in enumerate(values):
                table.setItem(row_index, col, QTableWidgetItem(value))
        layout.addWidget(table)
        close = QPushButton("Cerrar")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def add_vaccine(self, record_id=None):
        minor_id = self.stay.currentData()
        if not minor_id:
            QMessageBox.information(self, "Selecciona residente", "Selecciona un residente antes de registrar una vacuna.")
            return
        existing = None
        if record_id:
            with session_scope(self.factory) as session:
                existing = session.get(VaccineRecord, record_id)
                if existing is None or existing.minor_id != minor_id:
                    QMessageBox.warning(self, "No se puede editar", "El registro vacunal ya no existe o no corresponde al residente.")
                    return
                existing_values = {
                    "vaccine_name": existing.vaccine_name,
                    "dose_reference": existing.dose_reference,
                    "calendar_item_id": existing.calendar_item_id,
                    "manufacturer": existing.manufacturer,
                    "product_name": existing.product_name,
                    "batch_number": existing.batch_number,
                    "administration_center": existing.administration_center,
                    "administering_professional": existing.administering_professional,
                    "source_document_id": existing.source_document_id,
                    "administered_on": existing.administered_on,
                }
        dialog = QDialog(self)
        dialog.setWindowTitle("Editar registro vacunal" if record_id else "Registrar administración de vacuna")
        form = QFormLayout(dialog)
        name = QLineEdit()
        dose = QLineEdit()
        administered = QDateEdit()
        administered.setCalendarPopup(True)
        catalog_item = QComboBox()
        catalog_item.addItem("Sin vincular a una dosis del catálogo", None)
        manufacturer = QLineEdit()
        product = QLineEdit()
        batch = QLineEdit()
        center = QLineEdit()
        professional = QLineEdit()
        source_document = QComboBox()
        source_document.addItem("Sin justificante adjunto", None)
        with session_scope(self.factory) as session:
            editions = session.scalars(select(VaccineCalendarEdition).order_by(VaccineCalendarEdition.effective_from.desc())).all()
            for edition in editions:
                for item in list_vaccine_calendar_items(session, actor_account_id=self.actor_id, edition_id=edition.id):
                    if item.entry_kind == "dose":
                        catalog_item.addItem(f"{edition.title} · {item.display_name} · {item.dose_label} · {item.target_age_text}", item.id)
            documents = session.scalars(
                select(PersonalDocument).join(Stay, PersonalDocument.stay_id == Stay.id)
                .where(Stay.minor_id == minor_id, PersonalDocument.category == "health")
                .order_by(PersonalDocument.created_at.desc())
            ).all()
            for document in documents:
                source_document.addItem(f"{document.title} · {document.original_filename}", document.id)
        if existing:
            name.setText(existing_values["vaccine_name"])
            dose.setText(existing_values["dose_reference"] or "")
            manufacturer.setText(existing_values["manufacturer"] or "")
            product.setText(existing_values["product_name"] or "")
            batch.setText(existing_values["batch_number"] or "")
            center.setText(existing_values["administration_center"] or "")
            professional.setText(existing_values["administering_professional"] or "")
            administered.setDate(QDate(
                existing_values["administered_on"].year,
                existing_values["administered_on"].month,
                existing_values["administered_on"].day,
            ))
            catalog_item.setCurrentIndex(max(0, catalog_item.findData(existing_values["calendar_item_id"])))
            source_document.setCurrentIndex(max(0, source_document.findData(existing_values["source_document_id"])))
        else:
            administered.setDate(QDate.currentDate())
        form.addRow("Vacuna", name)
        form.addRow("Dosis / referencia", dose)
        form.addRow("Dosis del calendario (opcional)", catalog_item)
        form.addRow("Fabricante", manufacturer)
        form.addRow("Nombre comercial / producto", product)
        form.addRow("Número de lote", batch)
        form.addRow("Centro sanitario", center)
        form.addRow("Profesional que administra", professional)
        form.addRow("Documento justificativo (opcional)", source_document)
        form.addRow("Fecha real de administración", administered)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted or not name.text().strip():
            return
        try:
            with session_scope(self.factory) as session:
                if record_id:
                    update_vaccine_record(
                        session, actor_account_id=self.actor_id, record_id=record_id,
                        vaccine_name=name.text().strip(), administered_on=administered.date().toPython(),
                        dose_reference=dose.text().strip() or None,
                        calendar_item_id=catalog_item.currentData(),
                        manufacturer=manufacturer.text(), product_name=product.text(),
                        batch_number=batch.text(), administration_center=center.text(),
                        administering_professional=professional.text(),
                        source_document_id=source_document.currentData(),
                    )
                else:
                    add_vaccine_record(
                        session, actor_account_id=self.actor_id, minor_id=minor_id,
                        vaccine_name=name.text().strip(), administered_on=administered.date().toPython(),
                        dose_reference=dose.text().strip() or None,
                        calendar_item_id=catalog_item.currentData(),
                        manufacturer=manufacturer.text(), product_name=product.text(),
                        batch_number=batch.text(), administration_center=center.text(),
                        administering_professional=professional.text(),
                        source_document_id=source_document.currentData(),
                    )
            self.refresh()
            QMessageBox.information(
                self, "Registro actualizado" if record_id else "Vacunación",
                "Se ha guardado una nueva versión del registro. El historial anterior se conserva."
                if record_id else "Registro añadido."
            )
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo guardar", str(exc))

    def add_vaccine_review(self):
        minor_id = self.stay.currentData()
        if not minor_id:
            QMessageBox.information(self, "Selecciona residente", "Selecciona un residente antes de añadir una revisión.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Revisión profesional de vacunación")
        form = QFormLayout(dialog)
        category = QComboBox()
        for label, value in [
            ("Calendario sistemático", "systematic"), ("Vacunación acelerada / rescate", "catch_up"),
            ("Grupo de riesgo", "risk"), ("Campaña estacional", "campaign"),
            ("Inmunización pasiva (VRS, por ejemplo)", "passive_immunization"),
        ]:
            category.addItem(label, value)
        calendar_item = QComboBox()
        calendar_item.addItem("Sin vincular a una dosis del catálogo", None)
        administration = QComboBox()
        administration.addItem("Sin enlazar administración", None)
        with session_scope(self.factory) as session:
            editions = session.scalars(
                select(VaccineCalendarEdition).order_by(VaccineCalendarEdition.effective_from.desc())
            ).all()
            for edition in editions:
                items = session.scalars(
                    select(VaccineCalendarItem).where(
                        VaccineCalendarItem.edition_id == edition.id,
                        VaccineCalendarItem.entry_kind == "dose",
                    ).order_by(VaccineCalendarItem.target_age_text, VaccineCalendarItem.display_name)
                ).all()
                for catalog_item in items:
                    label = f"{edition.title} · {catalog_item.display_name} · {catalog_item.dose_label} · {catalog_item.target_age_text}"
                    calendar_item.addItem(label, catalog_item.id)
                    calendar_item.setItemData(
                        calendar_item.count() - 1, catalog_item.category,
                        Qt.ItemDataRole.UserRole + 1,
                    )
            records = session.scalars(
                select(VaccineRecord).where(VaccineRecord.minor_id == minor_id)
                .order_by(VaccineRecord.administered_on.desc())
            ).all()
            for record in records:
                administration.addItem(
                    f"{record.vaccine_name} · {record.administered_on:%d/%m/%Y} · {record.dose_reference or 'sin referencia'}",
                    record.id,
                )
                administration.setItemData(administration.count() - 1, record.calendar_item_id, Qt.ItemDataRole.UserRole + 1)
        status = QComboBox()
        for label, value in [
            ("Sin verificar", "unverified"), ("Pendiente confirmado", "pending_confirmed"),
            ("Administrada", "administered"), ("Aplazada", "deferred"),
            ("No administrada", "not_administered"), ("No aplicable", "not_applicable"),
        ]:
            status.addItem(label, value)
        def apply_catalog_category(index):
            catalog_category = calendar_item.itemData(index, Qt.ItemDataRole.UserRole + 1)
            if catalog_category:
                category_index = category.findData(catalog_category)
                if category_index >= 0:
                    category.setCurrentIndex(category_index)

        def apply_linked_administration(index):
            record_id = administration.itemData(index)
            linked_item_id = administration.itemData(index, Qt.ItemDataRole.UserRole + 1)
            if record_id:
                administered_index = status.findData("administered")
                if administered_index >= 0:
                    status.setCurrentIndex(administered_index)
                catalog_index = calendar_item.findData(linked_item_id) if linked_item_id else 0
                calendar_item.setCurrentIndex(max(catalog_index, 0))
                calendar_item.setEnabled(False)
            else:
                calendar_item.setEnabled(True)

        calendar_item.currentIndexChanged.connect(apply_catalog_category)
        administration.currentIndexChanged.connect(apply_linked_administration)
        target = QDateEdit()
        target.setCalendarPopup(True)
        target.setDate(QDate.currentDate())
        target_check = QComboBox()
        target_check.addItem("Sin fecha orientativa", False)
        target_check.addItem("Indicar fecha orientativa", True)
        rationale = QTextEdit()
        rationale.setPlaceholderText("Indica la fuente revisada, antecedentes comprobados y motivo de la valoración profesional.")
        rationale.setMaximumHeight(100)
        notes = QLineEdit()
        form.addRow("Categoría", category)
        form.addRow("Dosis del catálogo (opcional)", calendar_item)
        form.addRow("Administración existente (opcional)", administration)
        form.addRow("Estado", status)
        form.addRow("Fecha orientativa", target_check)
        form.addRow("Fecha", target)
        form.addRow("Fundamento de la revisión", rationale)
        form.addRow("Observaciones", notes)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            with session_scope(self.factory) as session:
                record_vaccine_dose_review(
                    session, actor_account_id=self.actor_id, minor_id=minor_id,
                    category=category.currentData(), status=status.currentData(),
                    calendar_item_id=calendar_item.currentData(),
                    vaccine_record_id=administration.currentData(),
                    target_date=target.date().toPython() if target_check.currentData() else None,
                    rationale=rationale.toPlainText(), notes=notes.text().strip() or None,
                )
            self.refresh()
            QMessageBox.information(self, "Vacunación", "Revisión profesional registrada.")
        except (ValueError, PermissionError) as exc:
            QMessageBox.warning(self, "No se pudo registrar la revisión", str(exc))
