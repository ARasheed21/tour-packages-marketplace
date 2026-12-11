"""Tour lifecycle rules (design doc §8)."""

from app.modules.tours.models import TourStatus

S = TourStatus

EDITABLE = frozenset({S.draft, S.rejected, S.unpublished})
