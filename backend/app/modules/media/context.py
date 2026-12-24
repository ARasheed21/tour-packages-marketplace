"""Everything the media service runs with, built once by the host (app/main.py)."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, Request

from app.contracts.media import PurposeSpec, Visibility
from app.core.clock import utc_now
from app.core.storage import Storage
from app.modules.media.ports import AuditRecorder, MediaAccess, RemovedHook

UPLOAD_LINK_TTL = timedelta(minutes=10)  # presigned upload forms
PRIVATE_LINK_TTL = timedelta(minutes=10)  # presigned download links
PENDING_TTL = timedelta(hours=1)  # an upload that never completes is removed after this
IDEMPOTENCY_WINDOW = timedelta(hours=1)
# A pending upload can ask for its form again within the window, and that one lasts its TTL.
FORM_USABLE = IDEMPOTENCY_WINDOW + UPLOAD_LINK_TTL
MAX_ATTEMPTS = 3  # at processing one upload


@dataclass
class MediaContext:
    purposes: Mapping[str, PurposeSpec]
    public: Storage  # processed public variants
    private: Storage  # raw uploads in quarantine, and private files
    access: MediaAccess
    mode: Literal["direct", "proxy"] = "proxy"
    wake: Callable[[], None] = lambda: None  # wakes the worker after a complete
    clock: Callable[[], datetime] = field(default=utc_now)
    api_prefix: str = "/api/v1"
    # What the admin page measures usage against (the free storage of the host's bucket).
    budget_bytes: int = 5 * 1024**3
    audit: AuditRecorder | None = None  # admin removals are recorded here
    # Per attached_type, what the owning feature does when an admin removes its item.
    removed_hooks: dict[str, RemovedHook] = field(default_factory=dict)

    def store(self, visibility: str) -> Storage:
        return self.public if visibility == Visibility.PUBLIC else self.private


def get_media(request: Request) -> MediaContext:
    media: MediaContext = request.app.state.media
    return media


MediaDep = Annotated[MediaContext, Depends(get_media)]
