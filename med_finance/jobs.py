"""Jobs of the finance app."""

from __future__ import annotations


def generate_recurring_bills() -> int:
    """Create the bills of the recurrences due in the next 30 days (ADR-009); one organization per job.

    Runs in the system context of one organization, as the core's periodic scheduler enqueues it, and is
    idempotent: one bill per recurrence and month. The answer is how many bills it created.
    """
    from .payables import generate_due_bills

    return generate_due_bills()
