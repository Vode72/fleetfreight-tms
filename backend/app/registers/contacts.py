"""Contact persons of customers, carriers and places (D123, D150), and the carrier list.

Every signed-in role reads. Admins and planners add, edit, archive and restore; the own company's
contacts (its customer row and its own carrier, D73) are an admin's. A viewer does not see phone
numbers and email addresses: the answer leaves them out and says so (`contact_details_visible`).

At most one primary contact per subject and role: choosing a new one takes the mark from the old
one in the same save. An archived contact is not primary, no other one is chosen in its place, and
a restored one is not primary again. Orders keep an archived contact (D72).

Every change goes to `audit_log` in the same transaction (D129), without personal data: of the
name, title, phone and email the log tells only that they changed (`domain.audit`).

Codes in `detail`: 403 `own_company_admin_only`; 404; 409 `row_archived`, `subject_archived`;
422 with a list of fields, each with a stable `type`.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import AuthContext
from app.registers.customers import Name, _blank_is_none, _coded
from app.registers.editing import (
    ArchiveState,
    EditorDep,
    ReaderDep,
    SessionDep,
    Text30,
    Text100,
    _commit,
    _merge,
    _no_control_chars,
    _not_archived,
    _utc,
    _validated,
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
from db.models import Carrier, Contact, Customer, Location
from domain.audit import AuditEntityType, AuditEntry, create_entry, new_request_id, update_entries
from domain.carrier_rates import CarrierAgreement
from domain.languages import MESSAGE_LANGUAGES, usual_language
from domain.listing import DEFAULT_LIMIT, LIKE_ESCAPE, like_pattern
from domain.parties import (
    EMAIL_MAX_LENGTH,
    CarrierType,
    ContactRole,
    CustomerType,
    carrier_display_name,
    validate_email,
    validate_language,
    validate_phone,
)
from domain.registers import archive
from domain.roles import Role, may_see_contact_details

router = APIRouter(tags=["registers"])

_SUBJECT_MODELS: dict[str, type[Customer] | type[Carrier] | type[Location]] = {
    "customer_id": Customer,
    "carrier_id": Carrier,
    "location_id": Location,
}
_SUBJECTS = tuple(_SUBJECT_MODELS)
_EDITABLE = ("name", "title", "role", "phone", "email", "language", "is_primary")
_LOGGED = (*_SUBJECTS, *_EDITABLE, "archived_at")


# --- schemas


Phone = Annotated[Text30, AfterValidator(_coded("phone", validate_phone))]
Email = Annotated[
    str,
    Field(max_length=EMAIL_MAX_LENGTH),
    AfterValidator(_no_control_chars),
    AfterValidator(_coded("email", validate_email)),
]
Language = Annotated[
    str, Field(max_length=2), AfterValidator(_coded("language", validate_language))
]


class ContactFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # A person, or a function when the address is shared (e.g. the dispatch office).
    name: Name
    title: Annotated[Text100, AfterValidator(_blank_is_none)] | None = None
    role: ContactRole
    phone: Phone | None = None
    email: Email | None = None
    # Language of messages (ISO 639-1); None = not known.
    language: Language | None = None
    is_primary: bool = False


class ContactCreate(ContactFields):
    """Exactly one subject."""

    customer_id: UUID | None = None
    carrier_id: UUID | None = None
    location_id: UUID | None = None

    @model_validator(mode="after")
    def _one_subject(self) -> Self:
        if sum(getattr(self, name) is not None for name in _SUBJECTS) != 1:
            raise ValueError("a contact has exactly one subject")
        return self


class ContactPatch(BaseModel):
    """Any subset of ContactFields; the merged row is validated as a whole."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    title: Text100 | None = None
    role: ContactRole | None = None
    phone: Phone | None = None
    email: Email | None = None
    language: Language | None = None
    is_primary: bool | None = None


class ContactItem(BaseModel):
    id: UUID
    name: str
    title: str | None
    role: ContactRole
    # None for a viewer: `contact_details_visible` tells it from a missing one.
    phone: str | None
    email: str | None
    contact_details_visible: bool
    language: str | None
    is_primary: bool
    archived_at: datetime | None


class ContactList(BaseModel):
    """All the contacts of one subject, with what the form needs."""

    items: list[ContactItem]
    # The signed-in user may change these contacts now.
    can_edit: bool
    # From the subject's country, when it is unambiguous.
    suggested_language: str | None
    languages: list[str]


class CarrierItem(BaseModel):
    id: UUID
    name: str
    type: CarrierType
    # None = the own carrier (D98).
    agreement: CarrierAgreement | None
    country: str
    archived_at: datetime | None


class CarrierPage(Page):
    items: list[CarrierItem]


# --- the subject: a customer, a carrier or a place


@dataclass(frozen=True)
class _Subject:
    column: str
    id: UUID
    country: str | None
    archived: bool
    own_company: bool


def _subject(session: Session, column: str, row_id: UUID, *, lock: bool = False) -> _Subject:
    """The row the contacts belong to. Locked for a change: one writer at a time decides the
    primary contact, and the subject is not archived meanwhile."""
    model: type[Any] = _SUBJECT_MODELS[column]
    row: Customer | Carrier | Location | None = session.get(
        model,
        row_id,
        with_for_update={"key_share": True} if lock else None,
        populate_existing=lock,
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "subject not found")
    country = row.country
    if isinstance(row, Carrier) and row.customer_id is not None:
        owner = session.get(Customer, row.customer_id)
        country = owner.country if owner is not None else None
    return _Subject(
        column,
        row_id,
        country,
        row.archived_at is not None,
        own_company=row.type in (CustomerType.OWN_COMPANY.value, CarrierType.OWN.value)
        and not isinstance(row, Location),
    )


def _may_edit(ctx: AuthContext, subject: _Subject) -> bool:
    role = Role(ctx.user.role)
    return role is Role.ADMIN or (role is Role.PLANNER and not subject.own_company)


def _editable_subject(session: Session, ctx: AuthContext, column: str, row_id: UUID) -> _Subject:
    subject = _subject(session, column, row_id, lock=True)
    if not _may_edit(ctx, subject):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "own_company_admin_only")
    if subject.archived:
        raise HTTPException(status.HTTP_409_CONFLICT, "subject_archived")
    return subject


# --- rows


def _item(row: Contact, ctx: AuthContext) -> ContactItem:
    visible = may_see_contact_details(Role(ctx.user.role))
    return ContactItem(
        id=row.id,
        name=row.name,
        title=row.title,
        role=ContactRole(row.role),
        phone=row.phone if visible else None,
        email=row.email if visible else None,
        contact_details_visible=visible,
        language=row.language,
        is_primary=row.is_primary,
        archived_at=_utc(row.archived_at),
    )


def _values(row: Contact) -> dict[str, object]:
    return {name: getattr(row, name) for name in _LOGGED}


def _changes(row: Contact, before: dict[str, object]) -> list[AuditEntry]:
    return update_entries(AuditEntityType.CONTACT, row.id, before, _values(row))


def _save(session: Session, ctx: AuthContext, entries: Iterable[AuditEntry]) -> None:
    write_audit(session, entries, changed_by=ctx.user.id, request_id=new_request_id())
    _commit(session)


def _locked(session: Session, ctx: AuthContext, contact_id: UUID) -> tuple[Contact, _Subject]:
    row = session.get(Contact, contact_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "contact not found")
    # A contact never changes its subject, so the subject can be locked first.
    column = next(name for name in _SUBJECTS if getattr(row, name) is not None)
    subject = _editable_subject(session, ctx, column, getattr(row, column))
    session.refresh(row, with_for_update=True)
    return row, subject


def _release_primary(
    session: Session, subject: _Subject, role: ContactRole, own_id: UUID
) -> list[AuditEntry]:
    """The old primary contact of the role gives way. Flushed before the new one is saved: the
    database allows only one at a time."""
    rows = session.scalars(
        select(Contact)
        .where(
            getattr(Contact, subject.column) == subject.id,
            Contact.role == role.value,
            Contact.is_primary.is_(True),
            Contact.archived_at.is_(None),
            Contact.id != own_id,
        )
        .with_for_update()
    ).all()
    entries: list[AuditEntry] = []
    for row in rows:
        before = _values(row)
        row.is_primary = False
        entries += _changes(row, before)
    session.flush()
    return entries


# --- contacts


@router.get("/contacts", response_model=ContactList)
def list_contacts(
    ctx: ReaderDep,
    session: SessionDep,
    customer_id: Annotated[UUID | None, Query()] = None,
    carrier_id: Annotated[UUID | None, Query()] = None,
    location_id: Annotated[UUID | None, Query()] = None,
    include_archived: IncludeArchivedQuery = False,
) -> ContactList:
    """The contacts of one customer, carrier or place by role, the primary ones first and the
    archived ones last."""
    given = {"customer_id": customer_id, "carrier_id": carrier_id, "location_id": location_id}
    subjects = [(name, value) for name, value in given.items() if value is not None]
    if len(subjects) != 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give exactly one subject")
    subject = _subject(session, *subjects[0])
    query = select(Contact).where(getattr(Contact, subject.column) == subject.id)
    if not include_archived:
        query = query.where(Contact.archived_at.is_(None))
    order = {role.value: position for position, role in enumerate(ContactRole)}
    rows = sorted(
        session.scalars(query),
        key=lambda c: (
            c.archived_at is not None,
            order[c.role],
            not c.is_primary,
            c.name.casefold(),
            str(c.id),
        ),
    )
    return ContactList(
        items=[_item(row, ctx) for row in rows],
        can_edit=_may_edit(ctx, subject) and not subject.archived,
        suggested_language=usual_language(subject.country),
        languages=list(MESSAGE_LANGUAGES),
    )


@router.post("/contacts", response_model=ContactItem, status_code=status.HTTP_201_CREATED)
def create_contact(body: ContactCreate, ctx: EditorDep, session: SessionDep) -> ContactItem:
    column = next(name for name in _SUBJECTS if getattr(body, name) is not None)
    subject = _editable_subject(session, ctx, column, getattr(body, column))
    row = Contact(id=uuid.uuid4(), **body.model_dump())
    entries = _release_primary(session, subject, body.role, row.id) if body.is_primary else []
    session.add(row)
    _commit(session, flush_only=True)
    _save(session, ctx, [*entries, create_entry(AuditEntityType.CONTACT, row.id, _values(row))])
    return _item(row, ctx)


@router.patch("/contacts/{contact_id}", response_model=ContactItem)
def update_contact(
    contact_id: UUID, body: ContactPatch, ctx: EditorDep, session: SessionDep
) -> ContactItem:
    """Change a contact. `is_primary: true` takes the mark from the role's old primary contact."""
    row, subject = _locked(session, ctx, contact_id)
    _not_archived(row.archived_at)
    before = _values(row)
    current: dict[str, Any] = {name: getattr(row, name) for name in _EDITABLE}
    data = _validated(ContactFields, _merge(current, body, {"name", "role", "is_primary"}))
    entries: list[AuditEntry] = []
    if data.is_primary:
        entries = _release_primary(session, subject, data.role, row.id)
    for name, value in data.model_dump().items():
        setattr(row, name, value)
    _commit(session, flush_only=True)
    _save(session, ctx, [*entries, *_changes(row, before)])
    return _item(row, ctx)


@router.post("/contacts/{contact_id}/archive", response_model=ArchiveState)
def archive_contact(contact_id: UUID, ctx: EditorDep, session: SessionDep) -> ArchiveState:
    """Archive a contact; it stops being primary and no other one is chosen in its place."""
    row, _ = _locked(session, ctx, contact_id)
    before = _values(row)
    row.archived_at = archive(row.archived_at, datetime.now(UTC))
    row.is_primary = False
    _save(session, ctx, _changes(row, before))
    return ArchiveState(id=row.id, archived_at=_utc(row.archived_at))


@router.post("/contacts/{contact_id}/unarchive", response_model=ArchiveState)
def unarchive_contact(contact_id: UUID, ctx: EditorDep, session: SessionDep) -> ArchiveState:
    """Restore a contact. It is not primary: the user chooses."""
    row, _ = _locked(session, ctx, contact_id)
    before = _values(row)
    row.archived_at = None
    # A row archived in some other way may still have the mark.
    row.is_primary = row.is_primary and before["archived_at"] is None
    _save(session, ctx, _changes(row, before))
    return ArchiveState(id=row.id, archived_at=None)


# --- carriers: read only, for their contacts


@router.get("/carriers", response_model=CarrierPage)
def list_carriers(
    _: ReaderDep,
    session: SessionDep,
    search: SearchQuery = None,
    include_archived: IncludeArchivedQuery = False,
    limit: LimitQuery = DEFAULT_LIMIT,
    offset: OffsetQuery = 0,
) -> CarrierPage:
    """The own carrier first, then the subcontractors by name. The own carrier has the name and
    country of the own company (D73)."""
    name = func.coalesce(Carrier.name, Customer.name)
    query: Any = select(Carrier, Customer).outerjoin(Customer, Customer.id == Carrier.customer_id)
    if not include_archived:
        query = query.where(Carrier.archived_at.is_(None))
    pattern = like_pattern(search)
    if pattern is not None:
        query = query.where(name.ilike(pattern, escape=LIKE_ESCAPE))
    rows = session.execute(
        query.order_by(Carrier.type != CarrierType.OWN.value, func.lower(name), Carrier.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return CarrierPage(
        items=[
            CarrierItem(
                id=carrier.id,
                name=carrier_display_name(carrier.name, owner.name if owner else None),
                type=CarrierType(carrier.type),
                agreement=CarrierAgreement(carrier.agreement) if carrier.agreement else None,
                country=carrier.country or owner.country,
                archived_at=_utc(carrier.archived_at),
            )
            for carrier, owner in rows
        ],
        total=_count(session, query),
        limit=limit,
        offset=offset,
    )
