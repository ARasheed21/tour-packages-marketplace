"""Counting visits without knowing visitors (N§7.1).

A visit is one browser on one UTC day: a code made from the address, the browser's name and a
random secret of that day. The secret is deleted soon after the day has ended, and from then on
nobody can check a guess against the codes. Neither the address nor the browser is stored."""

import hashlib
import hmac
import re
import secrets
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.gateway import network_of
from app.modules.analytics.models import AnalyticsSalt

# An event may arrive this long after it happened. A day's secret is needed as long.
MAX_AGE = timedelta(hours=1)
# A day's totals are final this long after it ended. Later events are dropped.
CLOSE_AFTER = timedelta(hours=48)
CODE_BYTES = 12


def day_end(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), time(0), UTC)


def closes_at(day: date) -> datetime:
    return day_end(day) + CLOSE_AFTER


def visit_code(salt: bytes, address: str, user_agent: str) -> bytes:
    """IPv6 by /64: one home or phone changes the rest of its address all the time."""
    who = f"{network_of(address)}\n{user_agent}".encode("utf-8", "surrogatepass")
    return hmac.new(salt, who, hashlib.sha256).digest()[:CODE_BYTES]


class Salts:
    """The secrets of the days in use, kept in memory once they are committed."""

    def __init__(self) -> None:
        self._known: dict[date, bytes] = {}

    async def get(self, session: AsyncSession, day: date) -> bytes:
        """The day's secret, made if there is none. Everyone who asks at once gets the same.
        Call `remember` after the commit: before it, the row may still be undone."""
        if (known := self._known.get(day)) is not None:
            return known
        await session.execute(
            insert(AnalyticsSalt)
            .values(day=day, salt=secrets.token_bytes(32))
            .on_conflict_do_nothing()
        )
        stmt = select(AnalyticsSalt.salt).where(AnalyticsSalt.day == day)
        return (await session.execute(stmt)).scalar_one()

    def remember(self, found: dict[date, bytes]) -> None:
        self._known |= found

    async def forget_old(self, session: AsyncSession, now: datetime) -> int:
        """Delete the secrets of days whose last events can no longer arrive."""
        last_needed = (now - MAX_AGE).date()
        self._known = {day: salt for day, salt in self._known.items() if day >= last_needed}
        stmt = delete(AnalyticsSalt).where(AnalyticsSalt.day < last_needed)
        gone = await session.execute(stmt.returning(AnalyticsSalt.day))
        return len(gone.all())


# --- what else a call says about the visit. Only the category is kept, never the raw value. ---

_BOT = re.compile(
    r"bot\b|bot[/;_-]|crawl|spider|slurp|headless|phantom|lighthouse|pagespeed|preview|"
    r"facebookexternalhit|whatsapp|monitor|uptime|curl|wget|python|httpx|okhttp|java/|"
    r"go-http|node-fetch|axios|postman|scrapy|http-client",
    re.IGNORECASE,
)
_TABLET = re.compile(r"ipad|tablet|kindle|silk/|playbook", re.IGNORECASE)
_PHONE = re.compile(r"iphone|ipod|windows phone|mobile", re.IGNORECASE)
_COMPUTER = re.compile(r"windows nt|macintosh|x11|cros|linux", re.IGNORECASE)

_SEARCH = re.compile(
    r"(^|\.)(google|bing|yahoo|yandex|baidu|ecosia|qwant|startpage)\.[a-z.]{2,6}$|"
    r"(^|\.)(duckduckgo\.com|search\.brave\.com)$"
)
# Mail and sign-in pages of the companies that also have a search engine.
_NOT_SEARCH = re.compile(r"^(accounts|mail|login|docs)\.")
_SOCIAL = re.compile(
    r"(^|\.)(facebook|instagram|twitter|x|tiktok|linkedin|pinterest|reddit|youtube|whatsapp|"
    r"threads|snapchat|telegram)\.(com|net|org)$|(^|\.)(t\.co|t\.me|lnkd\.in|youtu\.be|fb\.com)$"
)


def is_bot(user_agent: str) -> bool:
    """Obvious robots, and callers that don't say what they are."""
    return not user_agent.strip() or bool(_BOT.search(user_agent))


def device_of(user_agent: str) -> str:
    if _TABLET.search(user_agent):
        return "tablet"
    if "Android" in user_agent and "Mobile" not in user_agent:
        return "tablet"  # what Android tablets leave out
    if _PHONE.search(user_agent):
        return "phone"
    return "computer" if _COMPUTER.search(user_agent) else "other"


def channel_of(referrer: str | None, own_hosts: frozenset[str] = frozenset()) -> str:
    """How the visitor found the site, from the referring site's host."""
    host = (referrer or "").strip().lower().rstrip(".")
    if not host or host in own_hosts:
        return "direct"
    if _SEARCH.search(host) and not _NOT_SEARCH.search(host):
        return "search"
    if _SOCIAL.search(host):
        return "social"
    return "other"
