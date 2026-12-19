"""Categories and their email defaults (D§8.4). In-app is never off: it is the record.

Only differences from the defaults need a stored row; a missing one means the default."""

from collections.abc import Mapping

from app.contracts.notifications import Category, Priority

DEFAULT_EMAIL: dict[Category, bool] = {
    Category.account: True,
    Category.bookings: True,
    Category.tours: True,
    Category.reviews: True,
    Category.reminders: True,
    Category.announcements: False,
}
# Email that cannot be turned off.
LOCKED: frozenset[Category] = frozenset({Category.account})
# Categories that may be emailed at all. One announcement to everyone would use up the day's
# sending quota, so announcements are in-app only.
EMAIL_ALLOWED: frozenset[Category] = frozenset(Category) - {Category.announcements}

PRIORITY: dict[Category, Priority] = {
    Category.account: Priority.high,
    Category.bookings: Priority.high,
    Category.tours: Priority.normal,
    Category.reviews: Priority.normal,
    Category.reminders: Priority.normal,
    Category.announcements: Priority.low,
}


# What a person sees and sets, in this order. Announcements are never emailed, so there is
# nothing to choose.
SHOWN: tuple[Category, ...] = tuple(c for c in Category if c in EMAIL_ALLOWED)


def email_enabled(category: Category, stored: bool | None = None) -> bool:
    if category not in EMAIL_ALLOWED:
        return False
    if category in LOCKED or stored is None:
        return DEFAULT_EMAIL[category]
    return stored


def can_set_email(category: Category, enabled: bool) -> bool:
    """Whether a person may ask for this. Asking for what is already fixed is fine."""
    changeable = category in EMAIL_ALLOWED and category not in LOCKED
    return changeable or enabled == email_enabled(category)


def effective(stored: Mapping[Category, bool]) -> list[tuple[Category, bool, bool]]:
    """(category, email on, locked) for every category shown."""
    return [(c, email_enabled(c, stored.get(c)), c in LOCKED) for c in SHOWN]
