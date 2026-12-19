"""Test double for a utility notice provider. The outbox lives only inside the test."""

from contextlib import contextmanager
from contextvars import ContextVar

from skeleton.service_api import Conflict

_outbox: ContextVar[dict] = ContextVar("example_notice_outbox")


@contextmanager
def capture_notices():
    outbox = {}
    token = _outbox.set(outbox)
    try:
        yield outbox
    finally:
        _outbox.reset(token)


def queue_notice(*, actor, patient_id, purpose, channel, destination, text, idempotency_key):
    outbox = _outbox.get()
    message = (patient_id, purpose, channel, destination, text)
    if idempotency_key in outbox:
        if outbox[idempotency_key] != message:
            raise Conflict("idempotency_mismatch")
        return "duplicate"
    outbox[idempotency_key] = message
    return "queued"
