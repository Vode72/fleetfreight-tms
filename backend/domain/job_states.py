"""Job state chain (R3, D50). Pure domain module.

    open -> assigned -> confirmed -> in_progress -> done
    open, assigned, confirmed -> cancelled

A cancelled Job's legs stay without a Job, ready for a new one (D50). Confirming opens the Job in
the sense of D98: the carrier is chosen and the price is locked (domain.jobs, D151).
"""

from enum import StrEnum


class JobStatus(StrEnum):
    OPEN = "open"
    ASSIGNED = "assigned"
    CONFIRMED = "confirmed"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class ForbiddenJobTransition(ValueError):
    code = "forbidden_transition"

    def __init__(self, current: JobStatus, target: JobStatus) -> None:
        super().__init__(f"a Job cannot go from {current.value} to {target.value}")
        self.current = current
        self.target = target


# From confirmation on the price is locked (D98, D151).
LOCKED_STATES: frozenset[JobStatus] = frozenset(
    {JobStatus.CONFIRMED, JobStatus.IN_PROGRESS, JobStatus.DONE}
)

_ALLOWED: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.OPEN: frozenset({JobStatus.ASSIGNED, JobStatus.CANCELLED}),
    JobStatus.ASSIGNED: frozenset({JobStatus.CONFIRMED, JobStatus.CANCELLED}),
    JobStatus.CONFIRMED: frozenset({JobStatus.IN_PROGRESS, JobStatus.CANCELLED}),
    JobStatus.IN_PROGRESS: frozenset({JobStatus.DONE}),
    JobStatus.DONE: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}


def can_transition(current: JobStatus, target: JobStatus) -> bool:
    return target in _ALLOWED[current]


def transition(current: JobStatus, target: JobStatus) -> JobStatus:
    if not can_transition(current, target):
        raise ForbiddenJobTransition(current, target)
    return target
