"""Practice, professionals, rooms and appointment types: configuration derived from the practice."""

from itertools import count

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.applications import open_app
from skeleton.testing.derived import assert_derived_access_contract
from skeleton.testing.service_api import assert_cas_conflict, assert_service_contract, build_service_scenario

from ..models import AppointmentType, Practice, Professional, Room
from ..service_api import SchedulingService
from .helpers import as_admin, setup_patients, setup_practice

# The suite comes on whole (skeleton#1150), so every member is offered.
REQUIRED_APPS = ("med_patients", "med_records", "med_finance")


def service():
    return SchedulingService()


@pytest.fixture
def ready(clinic):
    setup_patients(clinic)
    setup_practice(clinic)
    return clinic


def test_service_contract():
    assert_service_contract(SchedulingService)


@pytest.mark.parametrize("model", [Professional, Room, AppointmentType])
def test_configuration_follows_the_practice(skeleton_db, model):
    for label in (*REQUIRED_APPS, "med_scheduling"):
        open_app(label)
    scenario = build_service_scenario(model, slug=f"practice-{model._meta.model_name}")
    numbers = count(1)

    def make_practice(*, organization, owner):
        practice = Practice(organization=organization, owner=owner, visibility="private", name=f"C{next(numbers)}")
        practice.save()
        return practice

    def make_row(practice):
        values = {"organization": practice.organization, "practice": practice}
        if model is Professional:
            row = Professional(display_name="Dra. Ana", **values)
        elif model is Room:
            row = Room(name="Sala 1", **values)
        else:
            row = AppointmentType(code=f"t{next(numbers)}", name="Consulta", **values)
        row.save()
        return row

    assert_derived_access_contract(child_model=model, make_anchor=make_practice, make_child=make_row, scenario=scenario)


def test_setup_once_and_only_by_the_administrator(clinic):
    setup_patients(clinic)
    with clinic.as_user(clinic.a.reception) as actor, pytest.raises(Forbidden):
        service().setup(actor=actor, practice_name="X", idempotency_key="k")
    first = setup_practice(clinic)
    assert setup_practice(clinic).sysid == first.sysid
    with as_admin(clinic) as admin:
        with pytest.raises(Conflict):
            service().setup(actor=admin, practice_name="Outro", idempotency_key="other")
        with pytest.raises(InvalidInput):
            service().setup(actor=admin, practice_name="X", timezone="Mars/Olympus", idempotency_key="tz")
    with clinic.as_user(clinic.a.reception) as actor:
        assert service().practice(actor=actor).name == "Consultório Central"
        assert not service().practice(actor=actor).writable
    with clinic.as_user(clinic.b.admin, clinic.org_b) as actor, pytest.raises(NotFound):
        service().practice(actor=actor)


def test_professionals_rooms_and_types(ready, subtests):
    with as_admin(ready) as admin:
        doctor = service().register_professional(
            actor=admin,
            display_name="Dra. Ana",
            council="crm",
            council_number="123456",
            council_state="SP",
            membership_user_id=ready.a.doctor.pk,
            idempotency_key="ana",
        )
        assert doctor.council_label == "CRM-SP 123456"
        again = service().register_professional(actor=admin, display_name="Dra. Ana", idempotency_key="ana")
        assert again.sysid == doctor.sysid
        with pytest.raises(Conflict):
            service().register_professional(actor=admin, display_name="Outra", membership_user_id=ready.a.doctor.pk)
        with pytest.raises(InvalidInput):
            service().register_professional(actor=admin, display_name="Fora", membership_user_id=ready.b.doctor.pk)
        room = service().add_room(actor=admin, name="Sala 1")
        consult = service().add_appointment_type(actor=admin, code="consulta", name="Consulta", duration_minutes=30)
        with pytest.raises(Conflict):
            service().add_appointment_type(actor=admin, code="consulta", name="Repetido")
        with pytest.raises(InvalidInput):
            service().add_appointment_type(actor=admin, code="Bad Code", name="X")
    with subtests.test("the kind says how it is paid for"), as_admin(ready) as admin:
        assert consult.payment_kind == "private"
        insured = service().add_appointment_type(actor=admin, code="unimed", name="Unimed", payment_kind="insurance")
        assert insured.payment_kind == "insurance"
        changed = service().update_appointment_type(
            actor=admin,
            type_id=insured.sysid,
            changes=(("payment_kind", "courtesy"), ("duration_minutes", 20)),
            expected_revision=insured.revision,
        )
        assert (changed.payment_kind, changed.duration_minutes) == ("courtesy", 20)
        with pytest.raises(InvalidInput) as error:
            service().add_appointment_type(actor=admin, code="vale", name="Vale", payment_kind="voucher")
        assert set(error.value.errors) == {"payment_kind"}
        with pytest.raises(InvalidInput) as error:
            service().update_appointment_type(
                actor=admin, type_id=insured.sysid, changes=(("payment_kind", ""),), expected_revision=changed.revision
            )
        assert set(error.value.errors) == {"payment_kind"}
        assert [row.payment_kind for row in service().appointment_types(actor=admin)] == ["private", "courtesy"]
    with subtests.test("my professional"), ready.as_user(ready.a.doctor) as actor:
        assert service().my_professional(actor=actor).sysid == doctor.sysid
    with subtests.test("reception reads and does not change"), ready.as_user(ready.a.reception) as actor:
        assert [row.sysid for row in service().professionals(actor=actor)] == [doctor.sysid]
        assert [row.sysid for row in service().rooms(actor=actor)] == [room.sysid]
        assert [row.code for row in service().appointment_types(actor=actor)] == ["consulta", "unimed"]
        assert service().my_professional(actor=actor) is None
        with pytest.raises(Forbidden):
            service().add_room(actor=actor, name="Sala 2")
        with pytest.raises(Forbidden):
            service().update_appointment_type(
                actor=actor, type_id=consult.sysid, changes=(("name", "X"),), expected_revision=1
            )
        with pytest.raises(Forbidden):
            service().update_appointment_type(
                actor=actor, type_id=consult.sysid, changes=(("payment_kind", "insurance"),), expected_revision=1
            )
    with subtests.test("CAS"):

        def rename(name):
            def call():
                with as_admin(ready) as admin:
                    return service().update_room(
                        actor=admin, room_id=room.sysid, changes=(("name", name),), expected_revision=1
                    )

            return call

        assert assert_cas_conflict(rename("Sala A"), rename("Sala B")).name == "Sala A"
    with subtests.test("deactivate"), as_admin(ready) as admin:
        service().set_professional_active(actor=admin, professional_id=doctor.sysid, active=False, expected_revision=1)
        assert service().professionals(actor=admin) == ()
        assert len(service().professionals(actor=admin, active_only=False)) == 1
    with subtests.test("audit redacts the professional"), as_admin(ready) as admin:
        from skeleton.service_api.audit import AuditService

        entries = AuditService().history(actor=admin, table_key="med_scheduling.professional", record_id=doctor.sysid)
        values = {str(change.new) for entry in entries.items for change in entry.changes}
        assert "Dra. Ana" not in values and "123456" not in values


def test_a_council_by_region_takes_its_region_not_the_uf(ready, subtests):
    """#210: CRN, CREFITO, CRP and CRFa are by numbered region ("CRN-3 54321"); CRM, CRO, COREN by UF."""
    from ..models import REGIONAL_COUNCILS
    from ..services import clean_professional

    with subtests.test("the label of each kind of council"):
        assert REGIONAL_COUNCILS == {"crn", "crefito", "crp", "crfa"}
        for council, place, label in (
            ("crn", {"council_region": 3}, "CRN-3 54321"),
            ("crefito", {"council_region": "3"}, "CREFITO-3 54321"),
            ("crm", {"council_state": "sp"}, "CRM-SP 54321"),
            ("cro", {"council_state": "RJ", "council_region": 5}, "CRO-RJ 54321"),
        ):
            clean = clean_professional(
                {"display_name": "X", "council": council, "council_number": "54321", **place}, partial=False
            )
            row = Professional(**clean)
            assert (row.council_label, row.council_needs_region) == (label, False), council
    with as_admin(ready) as admin:
        with subtests.test("CRN with region 3"):
            nutri = service().register_professional(
                actor=admin,
                display_name="Nutricionista",
                council="crn",
                council_number="54321",
                council_region=3,
                idempotency_key="nutri",
            )
            assert (nutri.council_label, nutri.council_region, nutri.council_state) == ("CRN-3 54321", 3, "")
        with subtests.test("CRM with UF SP is as before"):
            doctor = service().register_professional(
                actor=admin, display_name="Médica", council="crm", council_number="123456", council_state="SP"
            )
            assert (doctor.council_label, doctor.council_region) == ("CRM-SP 123456", None)
        with subtests.test("CRN with UF and no region is refused, on the region"):
            with pytest.raises(InvalidInput) as error:
                service().register_professional(
                    actor=admin, display_name="Errada", council="crn", council_number="1", council_state="SP"
                )
            assert set(error.value.errors) == {"council_region"}
            assert "região" in error.value.errors["council_region"][0]
        with subtests.test("a region out of 1 to 99 is refused"):
            for region in (0, 100, -1, "x"):
                with pytest.raises(InvalidInput) as error:
                    service().register_professional(
                        actor=admin, display_name="Fora", council="crn", council_number="1", council_region=region
                    )
                assert set(error.value.errors) == {"council_region"}, region
        with subtests.test("the database refuses a region out of range too"):
            from django.core.exceptions import ValidationError

            row = Professional.objects.get(pk=nutri.sysid)
            row.council_region = 100
            with pytest.raises(ValidationError):
                row.save()
    with subtests.test("an old CRN-SP stays listed and asks for its region"):
        # As registered before #210: a UF in a council by region.
        with as_admin(ready) as admin:
            old = service().register_professional(actor=admin, display_name="Antiga", council="crn")
            row = Professional.objects.get(pk=old.sysid)
            row.council_number, row.council_state = "54321", "SP"
            row.save()
        with as_admin(ready) as admin:
            listed = {item.sysid: item for item in service().professionals(actor=admin)}[old.sysid]
            assert (listed.council_label, listed.council_needs_region) == ("CRN-SP 54321", True)
            renamed = service().update_professional(
                actor=admin,
                professional_id=old.sysid,
                changes=(("display_name", "Antiga renomeada"),),
                expected_revision=listed.revision,
            )
            assert renamed.council_needs_region  # A change that leaves the council alone keeps it valid.
            with pytest.raises(InvalidInput) as error:
                service().update_professional(
                    actor=admin,
                    professional_id=old.sysid,
                    changes=(("council_number", "54322"),),
                    expected_revision=renamed.revision,
                )
            assert set(error.value.errors) == {"council_region"}
            fixed = service().update_professional(
                actor=admin,
                professional_id=old.sysid,
                changes=(("council_region", 3),),
                expected_revision=renamed.revision,
            )
            assert (fixed.council_label, fixed.council_state, fixed.council_needs_region) == (
                "CRN-3 54321",
                "",
                False,
            )


def test_an_active_room_never_takes_the_name_of_another(ready, subtests):
    """#211: "consultório 1 " is "Consultório 1"; an inactive room frees its name."""
    from ..services import room_key

    with subtests.test("the name of a room as two names compare"):
        assert room_key(" consultório   1 ") == room_key("Consultório 1") == "consultório 1"
        assert room_key("Consultório 1") != room_key("Consultório 2")
    with as_admin(ready) as admin:
        first = service().add_room(actor=admin, name="Consultório 1", idempotency_key="one")
        with subtests.test("a second active room with the same name is refused, on the name"):
            with pytest.raises(InvalidInput) as error:
                service().add_room(actor=admin, name="consultório 1 ")
            assert set(error.value.errors) == {"name"}
            assert service().add_room(actor=admin, name="Consultório 1", idempotency_key="one").sysid == first.sysid
        second = service().add_room(actor=admin, name="Consultório 2")
        with subtests.test("renaming onto another active room is refused"):
            with pytest.raises(InvalidInput) as error:
                service().update_room(
                    actor=admin, room_id=second.sysid, changes=(("name", "CONSULTÓRIO 1"),), expected_revision=1
                )
            assert set(error.value.errors) == {"name"}
        with subtests.test("an inactive room frees its name, and cannot come back over it"):
            off = service().update_room(
                actor=admin, room_id=first.sysid, changes=(("is_active", False),), expected_revision=first.revision
            )
            assert [room.sysid for room in service().rooms(actor=admin)] == [second.sysid]
            renamed = service().update_room(
                actor=admin, room_id=second.sysid, changes=(("name", "Consultório  1"),), expected_revision=1
            )
            assert renamed.name == "Consultório 1"
            with pytest.raises(InvalidInput):
                service().update_room(
                    actor=admin, room_id=first.sysid, changes=(("is_active", True),), expected_revision=off.revision
                )


def test_the_professional_keeps_the_cns_the_rnds_asks_for(ready):
    """#447: optional, checked by its digit, read with the professional."""
    with as_admin(ready) as admin:
        plain = service().register_professional(actor=admin, display_name="Dr. Sem CNS")
        assert plain.cns == ""
        with pytest.raises(InvalidInput) as error:
            service().register_professional(actor=admin, display_name="Dr. Errado", cns="700000000000004")
        assert set(error.value.errors) == {"cns"}
        with_card = service().register_professional(actor=admin, display_name="Dra. Ana", cns="700 0000 0000 0005")
        assert with_card.cns == "700000000000005"
        changed = service().update_professional(
            actor=admin,
            professional_id=plain.sysid,
            changes=(("cns", "900000000000008"),),
            expected_revision=plain.revision,
        )
        assert changed.cns == "900000000000008"
        with pytest.raises(InvalidInput):
            service().update_professional(
                actor=admin, professional_id=plain.sysid, changes=(("cns", "1"),), expected_revision=changed.revision
            )
    with ready.as_user(ready.a.reception) as actor:
        assert service().professional(actor=actor, professional_id=with_card.sysid).cns == "700000000000005"
