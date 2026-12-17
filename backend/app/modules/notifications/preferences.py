"""Categories and their email defaults (D§8.4). In-app is never off: it is the record.

N2 uses the defaults only; stored preferences come in N3."""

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


def email_enabled(category: Category, stored: bool | None = None) -> bool:
    if category not in EMAIL_ALLOWED:
        return False
    if category in LOCKED or stored is None:
        return DEFAULT_EMAIL[category]
    return stored
