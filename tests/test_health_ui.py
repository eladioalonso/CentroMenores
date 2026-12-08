from datetime import date\n\nfrom PySide6.QtWidgets import QApplication
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from gestion_centro.auth.service import Role, create_professional_account
from gestion_centro.care_ui import HealthDialog, TreatmentsDialog
from gestion_centro.domain.service import create_minor
from gestion_centro.domain.health_service import add_medication_plan
from gestion_centro.persistence.base import Base


_APP = None


def _application():
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


def test_health_module_lists_inactive_minors_without_special_health_flag():
    _application()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as session:
        actor = create_professional_account(
            session, display_name="Educadora ficticia", username="health-inactive-ui",
            password="contraseña de prueba segura", role=Role.EDUCATOR,
        )
        minor = create_minor(
            session, actor_account_id=actor.id,
            given_names="Caso histórico", family_names="Ficticio",
        )
        minor.active = False
        actor_id, minor_id = actor.id, minor.id
        session.commit()

    dialog = HealthDialog(factory, actor_id)
    try:
        assert dialog.stay.count() == 2
        assert dialog.stay.itemData(1) == minor_id
        assert dialog.stay.itemText(1).endswith("· Inactivo")
        assert dialog.stay.currentData() is None
    finally:
        dialog.close()
        engine.dispose()



def test_health_dialog_preselects_minor_when_opened_from_workspace_without_active_stay():
    _application()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as session:
        actor = create_professional_account(
            session, display_name="Educador ficticio", username="health-preselect-ui",
            password="contraseña de prueba segura", role=Role.EDUCATOR,
        )
        minor = create_minor(
            session, actor_account_id=actor.id,
            given_names="Caso sin estancia", family_names="Ficticio",
        )
        actor_id, minor_id = actor.id, minor.id
        session.commit()

    dialog = HealthDialog(factory, actor_id, minor_id=minor_id)
    try:
        assert dialog.stay.currentData() == minor_id
    finally:
        dialog.close()
        engine.dispose()


def test_treatments_workspace_shows_full_names_for_linked_minors():
    _application()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as session:
        actor = create_professional_account(
            session, display_name="Educador ficticio", username="treatments-workspace",
            password="contraseña de prueba segura", role=Role.EDUCATOR,
        )
        first = create_minor(
            session, actor_account_id=actor.id, given_names="Amina", family_names="Ejemplo",
        )
        second = create_minor(
            session, actor_account_id=actor.id, given_names="Bilal", family_names="Prueba",
        )
        for minor in (first, second):
            add_medication_plan(
                session, actor_account_id=actor.id, minor_id=minor.id,
                medication_name="Tratamiento compartido", prescribed_dose="1 unidad",
                schedule_text="Dos veces al día", prescriber_reference="Prescripción de prueba",
                starts_on=date(2026, 1, 1),
                schedules=[("08:00", "morning"), ("20:00", "night")],
            )
        actor_id = actor.id
        session.commit()

    dialog = TreatmentsDialog(factory, actor_id)
    try:
        assert dialog.table.rowCount() == 1
        assert dialog.table.item(0, 0).text() == "Tratamiento compartido"
        linked_names = dialog.table.item(0, 1).text()
        assert "Amina Ejemplo" in linked_names
        assert "Bilal Prueba" in linked_names
        assert "2 pauta(s)" in dialog.table.item(0, 3).text()
    finally:
        dialog.close()
        engine.dispose()
