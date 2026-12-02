from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from gestion_centro.auth.service import Role, create_professional_account
from gestion_centro.domain.models import Event, EventStayLink, Stay
from gestion_centro.domain.service import close_stay, create_minor, open_stay, record_event
from gestion_centro.persistence.base import Base


def make_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def test_minor_has_unique_nif_nie_and_only_one_active_stay():
    with make_session() as session:
        actor = create_professional_account(session, display_name="Prueba", username="p1", password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        minor = create_minor(session, actor_account_id=actor.id, nif_nie="X0000001A", given_names="Caso", family_names="Ficticio")
        open_stay(session, actor_account_id=actor.id, minor_id=minor.id, started_on=date(2026, 1, 1))
        with pytest.raises(ValueError, match="estancia activa"):
            open_stay(session, actor_account_id=actor.id, minor_id=minor.id, started_on=date(2026, 2, 1))
        with pytest.raises(ValueError, match="Ya existe"):
            create_minor(session, actor_account_id=actor.id, nif_nie="x0000001a", given_names="Otro", family_names="Caso")


def test_reentry_creates_new_stay_and_history_is_preserved():
    with make_session() as session:
        actor = create_professional_account(session, display_name="Prueba", username="p2", password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        minor = create_minor(session, actor_account_id=actor.id, nif_nie="X0000002B", given_names="Caso", family_names="Ficticio")
        first = open_stay(session, actor_account_id=actor.id, minor_id=minor.id, started_on=date(2026, 1, 1))
        close_stay(session, actor_account_id=actor.id, stay_id=first.id, ended_on=date(2026, 1, 5), reason="Fin de estancia ficticia")
        second = open_stay(session, actor_account_id=actor.id, minor_id=minor.id, started_on=date(2026, 3, 1))
        assert second.sequence_number == 2
        assert session.scalar(select(Stay).where(Stay.minor_id == minor.id).order_by(Stay.sequence_number)).id == first.id


def test_shared_event_is_one_record_with_multiple_minor_links_and_snapshots():
    with make_session() as session:
        account = create_professional_account(session, display_name="Profesional de prueba",
            username="educador", password="contraseña de prueba segura", role=Role.EDUCATOR)
        first = create_minor(session, actor_account_id=account.id, nif_nie="X0000003C", given_names="Caso Uno", family_names="Ficticio")
        second = create_minor(session, actor_account_id=account.id, nif_nie="X0000004D", given_names="Caso Dos", family_names="Ficticio")
        stay1 = open_stay(session, actor_account_id=account.id, minor_id=first.id, started_on=date(2026, 1, 1))
        stay2 = open_stay(session, actor_account_id=account.id, minor_id=second.id, started_on=date(2026, 1, 1))
        event = record_event(session, author_account_id=account.id, title="Actividad grupal",
            description="Descripción ficticia", happened_at=datetime.now(timezone.utc),
            stay_ids=[stay1.id, stay2.id])
        assert session.scalar(select(Event.id).where(Event.id == event.id)) == event.id
        links = session.scalars(select(EventStayLink).where(EventStayLink.event_id == event.id)).all()
        assert len(links) == 2
        assert {link.minor_code_snapshot for link in links} == {"X0000003C", "X0000004D"}


def test_event_requires_active_author_and_valid_stays():
    with make_session() as session:
        with pytest.raises(PermissionError):
            record_event(session, author_account_id="missing", title="x", description="y",
                happened_at=datetime.now(timezone.utc), stay_ids=[])


def test_diary_closure_blocks_new_entries_but_allows_traceable_revision():
    from gestion_centro.domain.models import DiaryEntry
    from gestion_centro.domain.service import close_diary_day, correct_diary_entry, record_diary_entry
    with make_session() as session:
        actor = create_professional_account(session, display_name="Prueba", username="diary", password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        day = date(2026, 4, 1)
        entry = record_diary_entry(session, actor_account_id=actor.id, diary_date=day,
            shift="morning", category="general", content="Nota ficticia",
            happened_at=datetime(2026, 4, 1, 10, tzinfo=timezone.utc),
            now=datetime(2026, 4, 1, 12, tzinfo=timezone.utc))
        close_diary_day(session, actor_account_id=actor.id, diary_date=day,
            now=datetime(2026, 4, 2, 10, tzinfo=timezone.utc))
        with pytest.raises(ValueError, match="cerrado"):
            record_diary_entry(session, actor_account_id=actor.id, diary_date=day,
                shift="morning", category="general", content="No debe entrar",
                happened_at=datetime(2026, 4, 1, 11, tzinfo=timezone.utc))
        correction = correct_diary_entry(session, actor_account_id=actor.id,
            original_entry_id=entry.id, content="Texto corregido", reason="Aclaración",
            happened_at=datetime(2026, 4, 2, 11, tzinfo=timezone.utc))
        assert correction.correction_of_id == entry.id
        assert correction.content == "Texto corregido"
        assert correction.happened_at == datetime(2026, 4, 2, 11, tzinfo=timezone.utc)
        assert session.get(DiaryEntry, entry.id).content == "Nota ficticia"


def test_incident_participants_have_roles_and_auditable_closure_reopening():
    from gestion_centro.domain.models import Incident
    from gestion_centro.domain.service import close_incident, record_incident, reopen_incident
    with make_session() as session:
        actor = create_professional_account(session, display_name="Prueba", username="incident", password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        minor = create_minor(session, actor_account_id=actor.id, nif_nie="X0000099Z", given_names="Caso", family_names="Ficticio")
        stay = open_stay(session, actor_account_id=actor.id, minor_id=minor.id, started_on=date(2026, 1, 1))
        happened = datetime(2026, 4, 1, 10, tzinfo=timezone.utc)
        incident = record_incident(session, actor_account_id=actor.id, diary_date=date(2026, 4, 1),
            title="Incidencia ficticia", description="Descripción objetiva", incident_type="safety",
            severity="medium", happened_at=happened, participants=[(stay.id, "witness", "Nota factual")],
            now=datetime(2026, 4, 1, 12, tzinfo=timezone.utc))
        close_incident(session, actor_account_id=actor.id, incident_id=incident.id, note="Seguimiento completado")
        assert session.get(Incident, incident.id).status == "closed"
        reopen_incident(session, actor_account_id=actor.id, incident_id=incident.id, reason="Nueva información")
        assert session.get(Incident, incident.id).status == "open"


def test_diary_auto_closes_at_48_hour_deadline_and_rejects_late_entry():
    from gestion_centro.domain.models import DiaryDay
    from gestion_centro.domain.service import record_diary_entry
    with make_session() as session:
        actor = create_professional_account(session, display_name="Prueba", username="late-diary",
            password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        day_date = date(2026, 4, 1)
        with pytest.raises(ValueError, match="cerrado"):
            record_diary_entry(session, actor_account_id=actor.id, diary_date=day_date,
                shift="night", category="general", content="Anotación tardía",
                happened_at=datetime(2026, 4, 1, 23, tzinfo=timezone.utc),
                now=datetime(2026, 4, 3, 0, 0, tzinfo=timezone.utc))
        day = session.scalar(select(DiaryDay).where(DiaryDay.diary_date == day_date))
        assert day is not None
        assert day.closed_at.replace(tzinfo=timezone.utc) == datetime(2026, 4, 3, 0, 0, tzinfo=timezone.utc)
        assert day.closed_by_account_id is None


def test_invalid_diary_participant_does_not_leave_partial_entry():
    from gestion_centro.domain.models import DiaryEntry
    from gestion_centro.domain.service import record_diary_entry
    with make_session() as session:
        actor = create_professional_account(session, display_name="Prueba", username="atomic-diary",
            password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        with pytest.raises(ValueError, match="no existe"):
            record_diary_entry(session, actor_account_id=actor.id, diary_date=date(2026, 4, 1),
                shift="morning", category="general", content="Nota ficticia",
                happened_at=datetime(2026, 4, 1, 10, tzinfo=timezone.utc), stay_ids=["missing"],
                now=datetime(2026, 4, 1, 12, tzinfo=timezone.utc))
        assert session.scalar(select(DiaryEntry.id)) is None


def test_startup_sweep_closes_only_diaries_past_deadline():
    from gestion_centro.domain.models import DiaryDay
    from gestion_centro.domain.service import close_expired_diary_days
    with make_session() as session:
        old_day = DiaryDay(diary_date=date(2026, 4, 1))
        recent_day = DiaryDay(diary_date=date(2026, 4, 2))
        session.add_all([old_day, recent_day])
        session.flush()
        closed = close_expired_diary_days(
            session, now=datetime(2026, 4, 3, 12, tzinfo=timezone.utc))
        assert closed == 1
        assert old_day.closed_at == datetime(2026, 4, 3, 0, 0, tzinfo=timezone.utc)
        assert recent_day.closed_at is None


def test_team_task_is_shared_and_can_be_completed_by_another_educator():
    from gestion_centro.domain.models import AgendaItem
    from gestion_centro.domain.service import create_agenda_item, set_agenda_item_status, list_agenda_items
    with make_session() as session:
        first = create_professional_account(session, display_name="Educador Uno",
            username="agenda-one", password="contraseña de prueba segura", role=Role.EDUCATOR)
        second = create_professional_account(session, display_name="Educador Dos",
            username="agenda-two", password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        starts = datetime(2026, 5, 4, 9, tzinfo=timezone.utc)
        item = create_agenda_item(session, actor_account_id=first.id, kind="task",
            title="Revisar material ficticio", starts_at=starts, assignment_scope="team")
        assert item.assigned_account_id is None
        assert len(list_agenda_items(session, actor_account_id=first.id, start=starts, end=starts)) == 1
        done = set_agenda_item_status(session, actor_account_id=second.id,
            item_id=item.id, status="done", now=datetime(2026, 5, 4, 10, tzinfo=timezone.utc))
        assert done.status == "done"
        assert done.completed_by_account_id == second.id
        assert session.get(AgendaItem, item.id).completed_at == datetime(2026, 5, 4, 10, tzinfo=timezone.utc)


def test_individual_agenda_assignment_requires_active_assignee_and_valid_interval():
    from gestion_centro.domain.service import create_agenda_item
    with make_session() as session:
        actor = create_professional_account(session, display_name="Educador",
            username="agenda-actor", password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        starts = datetime(2026, 5, 4, 12, tzinfo=timezone.utc)
        with pytest.raises(ValueError, match="responsable"):
            create_agenda_item(session, actor_account_id=actor.id, kind="appointment",
                title="Cita ficticia", starts_at=starts, assignment_scope="individual")
        with pytest.raises(ValueError, match="finalización"):
            create_agenda_item(session, actor_account_id=actor.id, kind="event",
                title="Evento ficticio", starts_at=starts,
                ends_at=datetime(2026, 5, 4, 11, tzinfo=timezone.utc))


def test_any_educator_can_create_traceable_revision_of_another_authors_closed_entry():
    from gestion_centro.domain.models import DiaryEntry
    from gestion_centro.domain.service import close_diary_day, record_diary_entry, revise_diary_entry
    with make_session() as session:
        author = create_professional_account(session, display_name="Autora",
            username="diary-author", password="contraseña de prueba segura", role=Role.EDUCATOR)
        other = create_professional_account(session, display_name="Otro profesional",
            username="diary-other", password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        day = date(2026, 6, 1)
        original = record_diary_entry(session, actor_account_id=author.id,
            diary_date=day, shift="morning", category="general",
            content="Texto original", happened_at=datetime(2026, 6, 1, 10, tzinfo=timezone.utc),
            now=datetime(2026, 6, 1, 12, tzinfo=timezone.utc))
        close_diary_day(session, actor_account_id=author.id, diary_date=day,
            now=datetime(2026, 6, 1, 14, tzinfo=timezone.utc))
        revised = revise_diary_entry(session, actor_account_id=other.id,
            original_entry_id=original.id, content="Texto corregido por otro educador",
            reason="Corrección de un dato", shift="night", category="negative",
            happened_at=datetime(2026, 6, 1, 11, tzinfo=timezone.utc),
            now=datetime(2026, 6, 4, 12, tzinfo=timezone.utc))
        assert revised.correction_of_id == original.id
        assert revised.content == "Texto corregido por otro educador"
        assert revised.shift == "night"
        assert revised.category == "negative"
        assert revised.happened_at == datetime(2026, 6, 1, 11, tzinfo=timezone.utc)
        assert revised.author_account_id == other.id
        assert revised.author_name_snapshot == "Otro profesional"
        assert session.get(DiaryEntry, original.id).content == "Texto original"
        with pytest.raises(ValueError, match="versión posterior"):
            revise_diary_entry(session, actor_account_id=author.id,
                original_entry_id=original.id, content="Segunda corrección",
                now=datetime(2026, 6, 4, 13, tzinfo=timezone.utc))


def test_create_minor_persists_optional_personal_and_health_details():
    with make_session() as session:
        actor = create_professional_account(session, display_name="Prueba",
            username="complete-file", password="contraseña de prueba segura", role=Role.EDUCATOR)
        actor.health_access = True
        minor = create_minor(
            session, actor_account_id=actor.id,
            given_names="Caso", family_names="Ficticio",
            birth_country="España", locality="Lorca", nationality="Española",
            birth_date=date(2010, 5, 20), nif_nie="X1234567A",
            passport_number="P123456", cip="CIP-001", address="Dirección ficticia",
            health_center="Centro de Salud de prueba", physician="Facultativo ficticio",
            nurse="Enfermera ficticia", health_card_expires_on=date(2027, 5, 20),
            clinical_history="Historial de prueba", email="caso@example.test",
        )
        assert minor.birth_country == "España"
        assert minor.locality == "Lorca"
        assert minor.nationality == "Española"
        assert minor.birth_date == date(2010, 5, 20)
        assert minor.nif_nie == "X1234567A"
        assert minor.passport_number == "P123456"
        assert minor.cip == "CIP-001"
        assert minor.health_card_expires_on == date(2027, 5, 20)
        assert minor.clinical_history == "Historial de prueba"
        assert minor.email == "caso@example.test"
        assert minor.age == date.today().year - 2010 - ((date.today().month, date.today().day) < (5, 20))


def test_minor_rejects_future_birth_date_and_invalid_email():
    with make_session() as session:
        actor = create_professional_account(session, display_name="Prueba",
            username="invalid-file", password="contraseña de prueba segura", role=Role.EDUCATOR)
        with pytest.raises(ValueError, match="nacimiento"):
            create_minor(session, actor_account_id=actor.id, nif_nie="X0000100A",
                given_names="Caso", family_names="Ficticio",
                birth_date=date.today().replace(year=date.today().year + 1))
        with pytest.raises(ValueError, match="correo"):
            create_minor(session, actor_account_id=actor.id, nif_nie="X0000101B",
                given_names="Caso", family_names="Ficticio", email="correo-invalido")



def test_agenda_read_requires_active_actor_and_is_audited():
    from gestion_centro.auth.models import AccessAudit
    from gestion_centro.domain.service import list_agenda_items
    with make_session() as session:
        actor = create_professional_account(session, display_name="Educador",
            username="agenda-reader", password="contraseña de prueba segura", role=Role.EDUCATOR)
        session.flush()
        starts = datetime(2026, 5, 4, 9, tzinfo=timezone.utc)
        assert list_agenda_items(session, actor_account_id=actor.id,
            start=starts, end=starts) == []
        assert session.scalar(select(AccessAudit).where(
            AccessAudit.event == "agenda_accessed")) is not None
        with pytest.raises(PermissionError):
            list_agenda_items(session, actor_account_id="no-existe",
                start=starts, end=starts)

def test_all_educators_can_consult_and_record_health_diary_entries():
    from gestion_centro.domain.service import (
        record_diary_entry, record_incident, list_diary_records,
        revise_diary_entry, close_incident,
    )
    with make_session() as session:
        actor = create_professional_account(session, display_name="Prueba sanitaria",
            username="diary-health", password="contraseña de prueba segura", role=Role.EDUCATOR)
        actor.health_access = True
        day = date(2026, 11, 6)
        moment = datetime(2026, 11, 6, 12, tzinfo=timezone.utc)
        health_entry = record_diary_entry(session, actor_account_id=actor.id,
            diary_date=day, shift="morning", category="health",
            content="Anotación sanitaria ficticia", happened_at=moment, now=moment)
        record_diary_entry(session, actor_account_id=actor.id, diary_date=day,
            shift="morning", category="general", content="Anotación general ficticia",
            happened_at=moment, now=moment)
        incident = record_incident(session, actor_account_id=actor.id,
            diary_date=day, title="Incidencia sanitaria ficticia",
            description="Descripción ficticia", incident_type="health", severity="low",
            happened_at=moment, participants=[], now=moment)
        actor.health_access = False
        _day, entries, incidents = list_diary_records(
            session, actor_account_id=actor.id, diary_date=day)
        assert {entry.category for entry in entries} == {"health", "general"}
        assert len(incidents) == 1
        record_diary_entry(session, actor_account_id=actor.id, diary_date=day,
            shift="morning", category="health", content="Registro adicional",
            happened_at=moment, now=moment)
        revise_diary_entry(session, actor_account_id=actor.id,
            original_entry_id=health_entry.id, content="Corrección ficticia", now=moment)
        close_incident(session, actor_account_id=actor.id, incident_id=incident.id,
            note="Seguimiento realizado", now=moment)

def test_vaccine_agenda_items_are_visible_to_all_educators():
    from gestion_centro.domain.service import (
        create_agenda_item, list_agenda_items, set_agenda_item_status,
    )
    with make_session() as session:
        actor = create_professional_account(session, display_name="Educador autorizado",
            username="agenda-health", password="contraseña de prueba segura", role=Role.EDUCATOR)
        actor.health_access = True
        starts = datetime(2026, 11, 7, 10, tzinfo=timezone.utc)
        vaccine = create_agenda_item(session, actor_account_id=actor.id, kind="vaccine",
            title="Cita de vacunación ficticia", starts_at=starts)
        actor.health_access = False
        assert list_agenda_items(session, actor_account_id=actor.id,
            start=starts, end=starts) == [vaccine]
        assert list_agenda_items(session, actor_account_id=actor.id,
            start=starts, end=starts, kind="vaccine") == [vaccine]
        set_agenda_item_status(session, actor_account_id=actor.id,
            item_id=vaccine.id, status="done")
        another = create_agenda_item(session, actor_account_id=actor.id, kind="vaccine",
            title="Segunda cita ficticia", starts_at=starts)
        assert another is not None




def test_incident_report_drafts_issue_and_rectification_are_versioned_and_shared():
    from gestion_centro.domain.incident_reports import IncidentReportVersion
    from gestion_centro.domain.incident_reports_service import (
        get_incident_report, list_incident_reports, save_incident_report,
    )
    from gestion_centro.domain.service import record_diary_entry
    with make_session() as session:
        author = create_professional_account(session, display_name="Autora",
            username="incident-report-author", password="contraseña de prueba segura",
            role=Role.EDUCATOR)
        editor = create_professional_account(session, display_name="Segundo educador",
            username="incident-report-editor", password="contraseña de prueba segura",
            role=Role.EDUCATOR)
        moment = datetime(2026, 6, 1, 10, tzinfo=timezone.utc)
        entry = record_diary_entry(session, actor_account_id=author.id,
            diary_date=date(2026, 6, 1), shift="morning", category="negative",
            content="Hecho ficticio de prueba", happened_at=moment, now=moment)
        draft = save_incident_report(session, actor_account_id=author.id,
            title="Informe de prueba", recipient="Organismo de prueba",
            content="Versión inicial", entry_ids=[entry.id])
        draft_id = draft.id
        assert draft.status == "draft"
        save_incident_report(session, actor_account_id=editor.id,
            title="Informe revisado", recipient="Organismo de prueba",
            content="Versión definitiva", entry_ids=[entry.id], report_id=draft_id,
            issue=True)
        report = get_incident_report(session, actor_account_id=author.id, report_id=draft_id)
        assert report.status == "issued"
        assert [version.version_number for version in report.versions] == [1, 2]
        assert report.versions[0].content == "Versión inicial"
        assert report.versions[0].title == "Informe de prueba"
        assert report.versions[0].recipient == "Organismo de prueba"
        assert report.versions[1].content == "Versión definitiva"
        assert report.versions[1].title == "Informe revisado"
        assert report.versions[1].created_by_name_snapshot == "Segundo educador"
        assert [link.entry_id for link in report.versions[1].entries] == [entry.id]
        with pytest.raises(ValueError, match="no se modifica"):
            save_incident_report(session, actor_account_id=author.id,
                title="Cambio indebido", recipient=None, content="No debe sustituir",
                entry_ids=[entry.id], report_id=draft_id)
        save_incident_report(session, actor_account_id=author.id,
            title="Informe rectificado", recipient="Organismo de prueba",
            content="Versión rectificada", entry_ids=[entry.id], report_id=draft_id,
            issue=True)
        report = get_incident_report(session, actor_account_id=author.id, report_id=draft_id)
        assert report.status == "rectified"
        assert [version.status for version in report.versions] == [
            "draft", "issued", "rectified"
        ]
        assert report.versions[1].content == "Versión definitiva"
        assert report.versions[1].title == "Informe revisado"
        assert report.versions[2].content == "Versión rectificada"
        assert report.versions[2].title == "Informe rectificado"
        assert len(list_incident_reports(session, actor_account_id=editor.id)) == 1



def test_incident_report_rejects_superseded_diary_entry_and_uses_latest_revision():
    from gestion_centro.domain.incident_reports_service import save_incident_report
    from gestion_centro.domain.service import record_diary_entry, revise_diary_entry
    with make_session() as session:
        actor = create_professional_account(session, display_name="Educador",
            username="report-correction", password="contraseña de prueba segura",
            role=Role.EDUCATOR)
        moment = datetime(2026, 6, 2, 10, tzinfo=timezone.utc)
        original = record_diary_entry(session, actor_account_id=actor.id,
            diary_date=date(2026, 6, 2), shift="morning", category="general",
            content="Texto original", happened_at=moment, now=moment)
        latest = revise_diary_entry(session, actor_account_id=actor.id,
            original_entry_id=original.id, content="Texto corregido",
            reason="Corrección de prueba", now=moment)
        with pytest.raises(ValueError, match="versión sustituida"):
            save_incident_report(session, actor_account_id=actor.id,
                title="Informe", recipient=None, content="Informe incorrecto",
                entry_ids=[original.id])
        report = save_incident_report(session, actor_account_id=actor.id,
            title="Informe", recipient=None, content="Informe correcto",
            entry_ids=[latest.id])
        assert report.versions[0].entries[0].entry_id == latest.id



def test_any_educator_can_correct_stay_dates_and_keep_overlap_rules():
    from gestion_centro.domain.service import update_stay
    with make_session() as session:
        author = create_professional_account(session, display_name="Autora",
            username="stay-author", password="contraseña de prueba segura", role=Role.EDUCATOR)
        other = create_professional_account(session, display_name="Segundo educador",
            username="stay-editor", password="contraseña de prueba segura", role=Role.EDUCATOR)
        minor = create_minor(session, actor_account_id=author.id,
            given_names="Caso", family_names="Estancias")
        stay = open_stay(session, actor_account_id=author.id, minor_id=minor.id,
            started_on=date(2026, 1, 1))
        updated = update_stay(session, actor_account_id=other.id, stay_id=stay.id,
            started_on=date(2026, 1, 2), status="closed",
            ended_on=date(2026, 2, 1), closure_reason="Cierre corregido")
        assert updated.started_on == date(2026, 1, 2)
        assert updated.ended_on == date(2026, 2, 1)
        assert updated.status == "closed"
        with pytest.raises(ValueError, match="fecha final"):
            update_stay(session, actor_account_id=other.id, stay_id=stay.id,
                started_on=date(2026, 1, 2), status="closed",
                ended_on=None, closure_reason="")
        next_stay = open_stay(session, actor_account_id=author.id, minor_id=minor.id,
            started_on=date(2026, 2, 2))
        assert next_stay.sequence_number == 2


def test_any_educator_can_revise_event_and_preserve_participant_links():
    from gestion_centro.domain.models import EventStayLink
    from gestion_centro.domain.service import record_event, revise_event
    with make_session() as session:
        author = create_professional_account(session, display_name="Autora",
            username="event-author", password="contraseña de prueba segura", role=Role.EDUCATOR)
        other = create_professional_account(session, display_name="Segundo educador",
            username="event-editor", password="contraseña de prueba segura", role=Role.EDUCATOR)
        minor = create_minor(session, actor_account_id=author.id,
            given_names="Caso", family_names="Acontecimiento")
        stay = open_stay(session, actor_account_id=author.id, minor_id=minor.id,
            started_on=date(2026, 1, 1))
        original = record_event(session, author_account_id=author.id,
            title="Acontecimiento inicial", description="Descripción inicial",
            happened_at=datetime(2026, 2, 1, 10, tzinfo=timezone.utc),
            stay_ids=[stay.id])
        revised = revise_event(session, actor_account_id=other.id, event_id=original.id,
            title="Acontecimiento corregido", description="Descripción revisada",
            happened_at=datetime(2026, 2, 1, 11, tzinfo=timezone.utc),
            reason="Corrección factual")
        assert revised.correction_of_id == original.id
        assert revised.author_name_snapshot == "Segundo educador"
        assert revised.title == "Acontecimiento corregido"
        assert len(session.scalars(select(EventStayLink).where(
            EventStayLink.event_id == revised.id
        )).all()) == 1
        assert original.title == "Acontecimiento inicial"
        with pytest.raises(ValueError, match="versión posterior"):
            revise_event(session, actor_account_id=author.id, event_id=original.id,
                title="Otra corrección", description="Otra descripción",
                happened_at=datetime(2026, 2, 1, 12, tzinfo=timezone.utc),
                reason="No crear una rama")



def test_diary_revision_can_correct_linked_minor_and_stay():
    from gestion_centro.domain.models import DiaryEntryStayLink
    from gestion_centro.domain.service import record_diary_entry, revise_diary_entry
    with make_session() as session:
        actor=create_professional_account(session,display_name="Educador",
            username="diary-links",password="contraseña de prueba segura",role=Role.EDUCATOR)
        minor=create_minor(session,actor_account_id=actor.id,given_names="Caso",family_names="Vínculos")
        first=open_stay(session,actor_account_id=actor.id,minor_id=minor.id,started_on=date(2026,1,1))
        close_stay(session,actor_account_id=actor.id,stay_id=first.id,
            ended_on=date(2026,2,1),reason="Fin ficticio")
        second=open_stay(session,actor_account_id=actor.id,minor_id=minor.id,started_on=date(2026,2,2))
        moment=datetime(2026,2,3,10,tzinfo=timezone.utc)
        original=record_diary_entry(session,actor_account_id=actor.id,
            diary_date=date(2026,2,3),shift="morning",category="observation",
            content="Hecho ficticio",happened_at=moment,stay_ids=[first.id],now=moment)
        revised=revise_diary_entry(session,actor_account_id=actor.id,
            original_entry_id=original.id,content="Hecho vinculado correctamente",
            reason="Corrección de participantes",stay_ids=[second.id])
        links=session.scalars(select(DiaryEntryStayLink).where(
            DiaryEntryStayLink.entry_id==revised.id)).all()
        assert [link.stay_id for link in links]==[second.id]
        old_links=session.scalars(select(DiaryEntryStayLink).where(
            DiaryEntryStayLink.entry_id==original.id)).all()
        assert [link.stay_id for link in old_links]==[first.id]


def test_simple_minor_fields_and_daily_shift_details_are_persisted_and_audited():
    from gestion_centro.auth.models import AccessAudit
    from gestion_centro.domain.models import DiaryDay
    from gestion_centro.domain.service import update_diary_day_details

    with make_session() as session:
        actor = create_professional_account(
            session, display_name="Educadora de prueba",
            username="simple-fields-test",
            password="contraseña de prueba segura", role=Role.EDUCATOR,
        )
        minor = create_minor(
            session, actor_account_id=actor.id,
            given_names="Menor", family_names="Prueba",
            sex="female", postal_code="52001", mobile_phone="600000000",
            health_card_issued_on=date(2026, 1, 10),
        )
        assert minor.sex == "female"
        assert minor.postal_code == "52001"
        assert minor.mobile_phone == "600000000"
        assert minor.health_card_issued_on == date(2026, 1, 10)

        day = update_diary_day_details(
            session, actor_account_id=actor.id, diary_date=date(2026, 11, 23),
            morning_staff="Educador A", afternoon_staff="Educadora B",
            night_staff="Educador C", morning_activities="Actividad mañana",
            afternoon_activities="Actividad tarde", night_activities="Actividad noche",
        )
        assert isinstance(day, DiaryDay)
        assert day.morning_staff == "Educador A"
        assert day.afternoon_staff == "Educadora B"
        assert day.night_staff == "Educador C"
        assert day.morning_activities == "Actividad mañana"
        assert day.afternoon_activities == "Actividad tarde"
        assert day.night_activities == "Actividad noche"
        assert session.scalar(select(AccessAudit).where(
            AccessAudit.event == "diary_day_details_updated"
        )) is not None
        from gestion_centro.domain.service import record_diary_entry, close_diary_day
        moment = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)
        high = record_diary_entry(
            session, actor_account_id=actor.id, diary_date=date(2026, 11, 23),
            shift="morning", category="admission", content="Alta ficticia",
            happened_at=moment, now=moment,
        )
        low = record_diary_entry(
            session, actor_account_id=actor.id, diary_date=date(2026, 11, 23),
            shift="afternoon", category="discharge", content="Baja ficticia",
            happened_at=moment, now=moment,
        )
        assert high.category == "admission"
        assert low.category == "discharge"
        close_diary_day(
            session, actor_account_id=actor.id, diary_date=date(2026, 11, 23),
            now=moment,
        )
        with pytest.raises(ValueError, match="motivo"):
            update_diary_day_details(
                session, actor_account_id=actor.id, diary_date=date(2026, 11, 23),
                morning_staff="Cambio sin motivo",
            )
        update_diary_day_details(
            session, actor_account_id=actor.id, diary_date=date(2026, 11, 23),
            morning_staff="Cambio justificado", reason="Rectificación de prueba",
        )
