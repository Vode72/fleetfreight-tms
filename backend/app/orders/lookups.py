"""Pickers for the order form (2C-1b): customers, their contacts, places and departments.

Every signed-in role may read. Archived rows (D72) are never offered: they cannot be chosen anew
on an order (an order keeps one that was chosen before it was archived).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AfterValidator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import AuthContext, current_context
from app.orders import schemas as s
from app.search import match_rank, matches
from db.models import Contact, Customer, Department, Location, Order
from db.session import get_session
from domain.listing import MAX_SEARCH_LENGTH, search_patterns, validate_search
from domain.locations import LocationType
from domain.order_states import CONFIRMED_STATES, OrderStatus
from domain.parties import ContactRole
from domain.roles import Role, may_see_contact_details

router = APIRouter(prefix="/lookups", tags=["orders"])

SessionDep = Annotated[Session, Depends(get_session)]
ReaderDep = Annotated[AuthContext, Depends(current_context)]
SearchQuery = Annotated[
    Annotated[str, AfterValidator(validate_search)] | None, Query(max_length=MAX_SEARCH_LENGTH)
]
# A picker shows a short list; the user narrows it by typing.
LookupLimit = Annotated[int, Query(ge=1, le=50)]
EARLIER_CONSIGNEES = 5


@router.get("/customers", response_model=s.LookupPage[s.OrdererLookup])
def lookup_customers(
    _: ReaderDep, session: SessionDep, search: SearchQuery = None, limit: LookupLimit = 20
) -> s.LookupPage[s.OrdererLookup]:
    """Active customers and the own company (an internal order, D54) by name, city, postal code
    or business ID (D138). The best name matches come first, then the other fields' matches.
    The primary contact for orders comes along, so the form can fill it in at once (D150)."""
    query = (
        select(Customer, Contact)
        .outerjoin(
            Contact,
            (Contact.customer_id == Customer.id)
            & (Contact.role == ContactRole.ORDERS.value)
            & Contact.is_primary
            & Contact.archived_at.is_(None),
        )
        .where(Customer.archived_at.is_(None))
    )
    patterns = search_patterns(search)
    if patterns is not None:
        others = (Customer.city, Customer.postal_code, Customer.business_id)
        query = query.where(matches(patterns, Customer.name, *others)).order_by(
            match_rank(patterns, Customer.name), match_rank(patterns, *others)
        )
    rows = session.execute(query.order_by(Customer.name, Customer.id).limit(limit)).tuples()
    return s.LookupPage(
        items=[
            s.OrdererLookup(
                **s.CustomerLookup.model_validate(customer, from_attributes=True).model_dump(),
                orders_contact=s.OrdersContact(
                    id=contact.id, name=contact.name, title=contact.title
                )
                if contact
                else None,
            )
            for customer, contact in rows
        ]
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
    ctx: ReaderDep,
    session: SessionDep,
    customer_id: Annotated[UUID, Query()],
    role: Annotated[ContactRole | None, Query()] = None,
    search: SearchQuery = None,
    limit: LookupLimit = 20,
) -> s.LookupPage[s.ContactLookup]:
    """The customer's active contacts (D123), those for orders first and the primary ones first in
    them; in a search the best name matches first (D138). A viewer does not get phone numbers
    and email addresses (D150)."""
    visible = may_see_contact_details(Role(ctx.user.role))
    query = select(Contact).where(Contact.customer_id == customer_id, Contact.archived_at.is_(None))
    if role is not None:
        query = query.where(Contact.role == role.value)
    patterns = search_patterns(search)
    if patterns is not None:
        query = query.where(matches(patterns, Contact.name)).order_by(
            match_rank(patterns, Contact.name)
        )
    rows = session.scalars(
        query.order_by(
            Contact.role != ContactRole.ORDERS.value,
            Contact.is_primary.desc(),
            Contact.name,
            Contact.id,
        ).limit(limit)
    )
    return s.LookupPage(
        items=[
            s.ContactLookup(
                id=row.id,
                name=row.name,
                title=row.title,
                role=ContactRole(row.role),
                phone=row.phone if visible else None,
                email=row.email if visible else None,
                contact_details_visible=visible,
                language=row.language,
                is_primary=row.is_primary,
            )
            for row in rows
        ]
    )


@router.get("/earlier-consignees", response_model=s.LookupPage[s.EarlierConsignee])
def lookup_earlier_consignees(
    _: ReaderDep, session: SessionDep, shipper_customer_id: Annotated[UUID, Query()]
) -> s.LookupPage[s.EarlierConsignee]:
    """The latest consignee and delivery place pairs of the shipper's orders (D149). Only orders
    that were confirmed and not cancelled count, and archived rows are not offered."""
    states = [state.value for state in CONFIRMED_STATES - {OrderStatus.CANCELLED}]
    pairs = (
        select(
            Order.consignee_customer_id.label("consignee"),
            Order.delivery_location_id.label("place"),
            func.max(Order.confirmed_at).label("latest"),
        )
        .where(Order.shipper_customer_id == shipper_customer_id, Order.status.in_(states))
        .group_by(Order.consignee_customer_id, Order.delivery_location_id)
        .subquery()
    )
    rows = session.execute(
        select(Customer, Location)
        .join(pairs, pairs.c.consignee == Customer.id)
        .join(Location, Location.id == pairs.c.place)
        .where(Customer.archived_at.is_(None), Location.archived_at.is_(None))
        .order_by(pairs.c.latest.desc(), Customer.name, Location.name)
        .limit(EARLIER_CONSIGNEES)
    )
    return s.LookupPage(
        items=[
            s.EarlierConsignee(
                consignee=s.CustomerLookup.model_validate(customer, from_attributes=True),
                delivery_location=s.LocationLookup.model_validate(place, from_attributes=True),
            )
            for customer, place in rows
        ]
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
    a time slot booking (D120) and the loading and unloading references (D138). The best name
    matches come first, then the city's and the postal code's."""
    query = select(Location).where(Location.archived_at.is_(None))
    if customer_id is not None:
        query = query.where(Location.customer_id == customer_id)
    if type is not None:
        query = query.where(Location.type == type.value)
    patterns = search_patterns(search)
    if patterns is not None:
        others = (Location.city, Location.postal_code)
        query = query.where(matches(patterns, Location.name, *others)).order_by(
            match_rank(patterns, Location.name), match_rank(patterns, *others)
        )
    rows = session.scalars(query.order_by(Location.name, Location.id).limit(limit))
    return s.LookupPage(
        items=[s.LocationLookup.model_validate(row, from_attributes=True) for row in rows]
    )
