"""User roles. Pure domain module (no framework or database imports)."""

from enum import StrEnum


class Role(StrEnum):
    """Application roles. The values are stored in the database (see the users CHECK constraint)."""

    ADMIN = "admin"
    PLANNER = "planner"
    VIEWER = "viewer"


def may_see_contact_details(role: Role) -> bool:
    """Phone numbers and email addresses of people, contacts and users alike, are personal data
    that a viewer does not need for reading (D150)."""
    return role in (Role.ADMIN, Role.PLANNER)
