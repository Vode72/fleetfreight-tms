"""Pickers for the order form (2C-1b): customers, their contacts, places and departments.

Every signed-in role may read. Archived rows (D72) are never offered: they cannot be chosen anew
on an order (an order keeps one that was chosen before it was archived).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AfterValidator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.auth.deps import AuthContext, current_context
from app.orders import schemas as s
from db.models import Contact, Customer, Department, Location
from db.session import get_session
from domain.listing import LIKE_ESCAPE, MAX_SEARCH_LENGTH, like_pattern, validate_search
from domain.locations import LocationType
from domain.parties import ContactRole

router = APIRouter(prefix="/lookups", tags=["orders"])

SessionDep = Annotated[Session, Depends(get_session)]
ReaderDep = Annotated[AuthContext, Depends(current_context)]
SearchQuery = Annotated[
    Annotated[str, AfterValidator(validate_search)] | None, Query(max_length=MAX_SEARCH_LENGTH)
]
# A picker shows a short list; the user narrows it by typing.
LookupLimit = Annotated[int, Query(ge=1, le=50)]


@router.get("/customers", response_model=s.LookupPage[s.CustomerLookup])
def lookup_customers(
    _: ReaderDep, session: SessionDep, search: SearchQuery = None, limit: LookupLimit = 20
) -> s.LookupPage[s.CustomerLookup]:
    """Active customers and the own company (an internal order, D54) by name."""
    query = select(Customer).where(Customer.archived_at.is_(None))
    pattern = like_pattern(search)
    if pattern is not None:
        query = query.where(Customer.name.ilike(pattern, escape=LIKE_ESCAPE))
    rows = session.scalars(query.order_by(Customer.name, Customer.id).limit(limit))
    return s.LookupPage(
        items=[s.CustomerLookup.model_validate(row, from_attributes=True) for row in rows]
    )


@router.get("/departments", response_model=s.LookupPage[s.DepartmentLookup])
def lookup_departments(_: ReaderDep, session: SessionDep) -> s.LookupPage[s.DepartmentLookup]:
    """The active departments (D141), in the list's own order: a short list, so no search."""
    rows = session.scalars(
        select(Department)
        .where(Department.archived_at.is_(None))
        .order_by(Department.sort_order, Department.name)
    )
    return s.LookupPage(items=[s.DepartmentLookup(id=row.id, name=row.name) for row in rows])


@router.get("/contacts", response_model=s.LookupPage[s.ContactLookup])
def lookup_contacts(
    _: ReaderDep,
    session: SessionDep,
    customer_id: Annotated[UUID, Query()],
    role: Annotated[ContactRole | None, Query()] = None,
    search: SearchQuery = None,
    limit: LookupLimit = 20,
) -> s.LookupPage[s.ContactLookup]:
    """The customer's active contacts (D123), the primary ones first."""
    query = select(Contact).where(Contact.customer_id == customer_id, Contact.archived_at.is_(None))
    if role is not None:
        query = query.where(Contact.role == role.value)
    pattern = like_pattern(search)
    if pattern is not None:
        query = query.where(Contact.name.ilike(pattern, escape=LIKE_ESCAPE))
    rows = session.scalars(
        query.order_by(Contact.is_primary.desc(), Contact.name, Contact.id).limit(limit)
    )
    return s.LookupPage(
        items=[s.ContactLookup.model_validate(row, from_attributes=True) for row in rows]
    )


@router.get("/locations", response_model=s.LookupPage[s.LocationLookup])
def lookup_locations(
    _: ReaderDep,
    session: SessionDep,
    search: SearchQuery = None,
    customer_id: Annotated[UUID | None, Query()] = None,
    type: Annotated[LocationType | None, Query()] = None,
    limit: LookupLimit = 20,
) -> s.LookupPage[s.LocationLookup]:
    """Active places by name, city or postal code, with the flags the order form shows:
    a time slot booking (D120) and the loading and unloading references (D138)."""
    query = select(Location).where(Location.archived_at.is_(None))
    if customer_id is not None:
        query = query.where(Location.customer_id == customer_id)
    if type is not None:
        query = query.where(Location.type == type.value)
    pattern = like_pattern(search)
    if pattern is not None:
        query = query.where(
            or_(
                Location.name.ilike(pattern, escape=LIKE_ESCAPE),
                Location.city.ilike(pattern, escape=LIKE_ESCAPE),
                Location.postal_code.ilike(pattern, escape=LIKE_ESCAPE),
            )
        )
    rows = session.scalars(query.order_by(Location.name, Location.id).limit(limit))
    return s.LookupPage(
        items=[s.LocationLookup.model_validate(row, from_attributes=True) for row in rows]
    )
