"""Blocks of a room or a piece of equipment (#432): the booking respects them, the owning app blocks from the system."""

from __future__ import annotations

from datetime import timedelta

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..models import RoomBlock
from ..service_api import SchedulingService
from .booking import at, book, prepare
from .helpers import as_admin


@pytest.fixture
def ready(clinic):
    prepared = prepare(clinic)
    with as_admin(prepared) as admin:
        prepared.device = SchedulingService().add_room(
            actor=admin, name="Ultrassom", kind="equipment", idempotency_key="device"
        )
    return prepared


def test_an_open_block_refuses_the_booking_until_it_is_released(ready, subtests):
    with as_admin(ready) as admin:
        block = SchedulingService().block_room(
            actor=admin, room_id=ready.device.sysid, starts_at=at(ready, 8), reason="maintenance", idempotency_key="b"
        )
        assert block.ends_at is None and block.origin_app == ""
        again = SchedulingService().block_room(
            actor=admin, room_id=ready.device.sysid, starts_at=at(ready, 8), reason="maintenance", idempotency_key="b"
        )
        assert again.sysid == block.sysid
    with subtests.test("over the open block"), pytest.raises(Conflict) as error:
        book(ready, 9, room_id=ready.device.sysid)
    assert error.value.code == "room_unavailable"
    with subtests.test("without the equipment the schedule still books"):
        assert book(ready, 9, key="no-room").room_id is None
    with as_admin(ready) as admin:
        released = SchedulingService().release_room_block(actor=admin, block_id=block.sysid, ends_at=at(ready, 10))
        assert released.ends_at == at(ready, 10)
        later = SchedulingService().release_room_block(actor=admin, block_id=block.sysid, ends_at=at(ready, 11))
        assert later.ends_at == at(ready, 10)  # A block already ended stays as it is.
        assert [item.sysid for item in SchedulingService().room_blocks(actor=admin, room_id=ready.device.sysid)] == [
            block.sysid
        ]
    with subtests.test("across the end of the block"), pytest.raises(Conflict):
        book(ready, 9, 45, key="across", room_id=ready.device.sysid)
    with subtests.test("after the block"):
        assert book(ready, 10, key="after", room_id=ready.device.sysid).room_id == ready.device.sysid


def test_the_owning_app_blocks_by_its_origin_from_the_system(ready):
    service = SchedulingService()
    with ready.as_system() as system:
        block = service.block_room(
            actor=system,
            room_id=ready.device.sysid,
            starts_at=at(ready, 8),
            ends_at=at(ready, 12),
            reason="calibration",
            origin_key="order-1",
        )
        assert (block.origin_app, block.origin_key) == ("med_scheduling", "order-1")
        same = service.block_room(
            actor=system, room_id=ready.device.sysid, starts_at=at(ready, 9), reason="other", origin_key="order-1"
        )
        assert same.sysid == block.sysid and same.reason == "calibration"
        with pytest.raises(InvalidInput):
            service.block_room(actor=system, room_id=ready.device.sysid, starts_at=at(ready, 8))
    with pytest.raises(Conflict):
        book(ready, 11, room_id=ready.device.sysid)
    with ready.as_system() as system:
        service.release_room_block(actor=system, block_id=block.sysid, ends_at=at(ready, 9))
    assert book(ready, 9, key="free", room_id=ready.device.sysid).room_id == ready.device.sysid


def test_who_does_not_change_the_practice_is_refused(ready, subtests):
    service = SchedulingService()
    with subtests.test("reading only"), ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises((Forbidden, NotFound)):
            service.block_room(actor=doctor, room_id=ready.device.sysid, starts_at=at(ready, 8))
        with pytest.raises((Forbidden, NotFound)):
            service.set_room_active(actor=doctor, room_id=ready.device.sysid, active=False)
    with subtests.test("another organization"), as_admin(ready, ready.b) as admin:
        with pytest.raises(NotFound):
            service.block_room(actor=admin, room_id=ready.device.sysid, starts_at=at(ready, 8))
        with pytest.raises(NotFound):
            service.room_blocks(actor=admin, room_id=ready.device.sysid)
    with subtests.test("a wrong period or reason"), as_admin(ready) as admin:
        with pytest.raises(InvalidInput):
            service.block_room(actor=admin, room_id=ready.device.sysid, starts_at=at(ready, 9), ends_at=at(ready, 8))
        with pytest.raises(InvalidInput):
            service.block_room(actor=admin, room_id=ready.device.sysid, starts_at=at(ready, 9), reason="broken")


def test_the_system_turns_the_equipment_off_and_on(ready):
    service = SchedulingService()
    with ready.as_system() as system:
        assert service.set_room_active(actor=system, room_id=ready.device.sysid, active=False).is_active is False
    with as_admin(ready) as admin:
        assert ready.device.sysid not in {item.sysid for item in service.rooms(actor=admin)}
    with ready.as_system() as system:
        assert service.set_room_active(actor=system, room_id=ready.device.sysid, active=True).is_active is True


def test_a_block_not_started_ends_after_its_start_and_nothing_is_deleted(ready):
    with as_admin(ready) as admin:
        block = SchedulingService().block_room(
            actor=admin, room_id=ready.device.sysid, starts_at=at(ready, 11), idempotency_key="future"
        )
        released = SchedulingService().release_room_block(actor=admin, block_id=block.sysid, ends_at=at(ready, 8))
    assert released.ends_at == at(ready, 11) + timedelta(seconds=1)
    with ready.as_system():
        assert RoomBlock.objects.filter(pk=block.sysid).exists()
