"""The department register (D141, D148): list, add, rename, order, archive and restore.

Every signed-in role reads. Only admins write: departments are the company's structure, like its
terminals. A row is archived, not deleted (D72). Every change goes to `audit_log` in the same
transaction (D129).

Archiving takes the department out of the choices: a customer's or a user's archived department
is no longer suggested, and a draft in it cannot be confirmed before another one is chosen.
Confirmed orders keep theirs.

Errors: 404 `department not found`; 409 `name_taken`, `name_taken_archived` (an archived
department has the name: restore it instead), `row_archived`, `departments_changed` (the active
departments are not the ones being ordered: reload the list).
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import AuthContext
from app.registers.editing import (
    AdminDep,
    ArchiveState,
    ReaderDep,
    SessionDep,
    Text100,
    _commit,
    _not_archived,
    _utc,
)
from app.registers.router import (
    IncludeArchivedQuery,
    LimitQuery,
    OffsetQuery,
    Page,
    SearchQuery,
    _count,
)
from db.audit_log import write_audit
from db.models import Department
from domain.audit import AuditEntityType, AuditEntry, create_entry, new_request_id, update_entries
from domain.listing import DEFAULT_LIMIT, LIKE_ESCAPE, MAX_LIMIT, like_pattern
from domain.parties import validate_name
from domain.registers import archive

router = APIRouter(tags=["registers"])

_LOGGED = ("name", "sort_order", "archived_at")


class DepartmentFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[Text100, AfterValidator(validate_name)]


class DepartmentOrder(BaseModel):
    """Every active department, in the order of the lists."""

    model_config = ConfigDict(extra="forbid")

    department_ids: Annotated[list[UUID], Field(max_length=MAX_LIMIT)]


class DepartmentItem(BaseModel):
    id: UUID
    name: str
    sort_order: int
    archived_at: datetime | None


class DepartmentPage(Page):
    items: list[DepartmentItem]


def _item(row: Department) -> DepartmentItem:
    return DepartmentItem(
        id=row.id, name=row.name, sort_order=row.sort_order, archived_at=_utc(row.archived_at)
    )


def _values(row: Department) -> dict[str, object]:
    return {name: getattr(row, name) for name in _LOGGED}


def _locked(session: Session, department_id: UUID) -> Department:
    row = session.get(Department, department_id, with_for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "department not found")
    return row


def _lock_list(session: Session) -> None:
    """One writer at a time: the name check and the next position read the other rows."""
    session.execute(select(func.pg_advisory_xact_lock(func.hashtext("departments"))))


def _check_name(session: Session, name: str, own_id: UUID | None = None) -> None:
    """The same name in other letter case is the same department for the reader."""
    _lock_list(session)
    query = select(Department).where(func.lower(Department.name) == func.lower(name))
    if own_id is not None:
        query = query.where(Department.id != own_id)
    taken = session.scalars(query.limit(1)).first()
    if taken is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "name_taken" if taken.archived_at is None else "name_taken_archived",
        )


def _next_position(session: Session) -> int:
    _lock_list(session)
    last = session.scalar(
        select(func.max(Department.sort_order)).where(Department.archived_at.is_(None))
    )
    return (last or 0) + 1


def _save(session: Session, ctx: AuthContext, entries: Sequence[AuditEntry]) -> None:
    write_audit(session, entries, changed_by=ctx.user.id, request_id=new_request_id())
    _commit(session)


def _changes(row: Department, before: dict[str, object]) -> list[AuditEntry]:
    return update_entries(AuditEntityType.DEPARTMENT, row.id, before, _values(row))


@router.get("/departments", response_model=DepartmentPage)
def list_departments(
    _: ReaderDep,
    session: SessionDep,
    search: SearchQuery = None,
    include_archived: IncludeArchivedQuery = False,
    limit: LimitQuery = DEFAULT_LIMIT,
    offset: OffsetQuery = 0,
) -> DepartmentPage:
    """The departments in the order of the lists, archived ones last."""
    query = select(Department)
    if not include_archived:
        query = query.where(Department.archived_at.is_(None))
    pattern = like_pattern(search)
    if pattern is not None:
        query = query.where(Department.name.ilike(pattern, escape=LIKE_ESCAPE))
    rows = session.scalars(
        query.order_by(
            Department.archived_at.is_not(None),
            Department.sort_order,
            Department.name,
            Department.id,
        )
        .limit(limit)
        .offset(offset)
    ).all()
    return DepartmentPage(
        items=[_item(row) for row in rows],
        total=_count(session, query),
        limit=limit,
        offset=offset,
    )


@router.post("/departments", response_model=DepartmentItem, status_code=status.HTTP_201_CREATED)
def create_department(body: DepartmentFields, ctx: AdminDep, session: SessionDep) -> DepartmentItem:
    """Add a department at the end of the list."""
    _check_name(session, body.name)
    row = Department(id=uuid.uuid4(), name=body.name, sort_order=_next_position(session))
    session.add(row)
    _commit(session, flush_only=True)
    _save(session, ctx, [create_entry(AuditEntityType.DEPARTMENT, row.id, _values(row))])
    return _item(row)


@router.put("/departments/order", response_model=DepartmentPage)
def order_departments(body: DepartmentOrder, ctx: AdminDep, session: SessionDep) -> DepartmentPage:
    """Set the order of the active departments."""
    rows = {
        row.id: row
        for row in session.scalars(
            select(Department)
            .where(Department.archived_at.is_(None))
            .order_by(Department.id)
            .with_for_update()
        )
    }
    if len(set(body.department_ids)) != len(body.department_ids) or set(rows) != set(
        body.department_ids
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "departments_changed")
    entries: list[AuditEntry] = []
    for position, department_id in enumerate(body.department_ids, start=1):
        row = rows[department_id]
        before = _values(row)
        row.sort_order = position
        entries += _changes(row, before)
    _save(session, ctx, entries)
    return DepartmentPage(
        items=[_item(rows[i]) for i in body.department_ids],
        total=len(rows),
        limit=MAX_LIMIT,
        offset=0,
    )


@router.patch("/departments/{department_id}", response_model=DepartmentItem)
def rename_department(
    department_id: UUID, body: DepartmentFields, ctx: AdminDep, session: SessionDep
) -> DepartmentItem:
    row = _locked(session, department_id)
    _not_archived(row.archived_at)
    _check_name(session, body.name, own_id=row.id)
    before = _values(row)
    row.name = body.name
    _commit(session, flush_only=True)
    _save(session, ctx, _changes(row, before))
    return _item(row)


@router.post("/departments/{department_id}/archive", response_model=ArchiveState)
def archive_department(department_id: UUID, ctx: AdminDep, session: SessionDep) -> ArchiveState:
    row = _locked(session, department_id)
    before = _values(row)
    row.archived_at = archive(row.archived_at, datetime.now(UTC))
    _save(session, ctx, _changes(row, before))
    return ArchiveState(id=row.id, archived_at=_utc(row.archived_at))


@router.post("/departments/{department_id}/unarchive", response_model=ArchiveState)
def unarchive_department(department_id: UUID, ctx: AdminDep, session: SessionDep) -> ArchiveState:
    """Restore a department at the end of the list."""
    row = _locked(session, department_id)
    if row.archived_at is not None:
        before = _values(row)
        row.sort_order = _next_position(session)
        row.archived_at = None
        _save(session, ctx, _changes(row, before))
    return ArchiveState(id=row.id, archived_at=None)
