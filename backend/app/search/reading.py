"""From a sentence to filters. `checked` guards what a model answers, and `read_by_rules` does
without one. Both look at the sentence itself: a number, a month or a category counts only if it is
there.

The words are English and Arabic. In another language a model still finds places and features, but
no month, and a price only with a unit it knows, such as "$"."""

import math
import re
import unicodedata
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from typing import Any, Literal

from app.search.ports import Resolve
from app.search.types import Choice, Filter, Reading

Direction = Literal["most", "least", "low", "high"]
Span = tuple[int, int]

MAX_WORDS = 200  # characters, of a sentence and of what is left of it
_MOST_NUMBERS = 12  # looked at in one sentence, so that a list of digits can't keep us busy
_LONGEST_NAME = 4  # words of a place or category that the rules look for

_MOST = ("under", "below", "less than", "fewer than", "cheaper than", "up to", "max", "maximum",
         "at most", "within", "no more than", "not more than", "budget",
         "اقل من", "ارخص من", "تحت", "بحد اقصى", "لا يزيد عن", "لا تزيد عن", "حتى", "ميزانيه",
         "ميزانيتي", "في حدود")  # fmt: skip
_LEAST = ("over", "above", "more than", "at least", "min", "minimum", "from", "no less than",
          "not less than", "اكثر من", "اعلى من", "فوق", "لا يقل عن", "لا تقل عن")  # fmt: skip
_MOST_AFTER = ("or less", "or under", "or below", "or fewer", "or cheaper", "and under",
               "and below", "max", "maximum", "at most", "tops", "budget", "او اقل", "كحد اقصى",
               "بحد اقصى")  # fmt: skip
_LEAST_AFTER = ("or more", "or above", "or longer", "and up", "and above", "and more", "min",
                "minimum", "at least", "او اكثر", "على الاقل")  # fmt: skip

# What may stand before a bare number so that it is a limit; for `Filter.before`. "between" and
# "from" start a range, and the other end of it is on the other side.
AT_MOST = (*_MOST, "between", "from", "بين", "من")
AT_LEAST = (*_LEAST, "between", "بين", "من")

_AGES = ("kid", "kids", "child", "children", "toddler", "toddlers", "baby", "aged", "age", "ages",
         "anyone", "people", "اطفال", "طفل", "عمر", "سن", "اعمار")  # fmt: skip
_NOT = ("no", "not", "without", "non", "isn't", "don't need", "بدون", "بلا", "غير", "ليس")
# Words that may follow a number without being what is counted.
_SMALL = (
    "a an the and or but in on at to of for from with near by per each pp that which is are we i me"
    " my our us it any some please want need looking around about during including plus if where"
    " what show find get go going there this do can would like have between"
    " في من الى على عن مع او و ب ل كل للشخص للفرد اريد نريد ابحث التي الذي هل"
)
_SMALL_WORDS = frozenset(_SMALL.split())
_ONE_TO_TWELVE = "one two three four five six seven eight nine ten eleven twelve"
_NUMBER_WORDS = {
    **{word: number for number, word in enumerate(_ONE_TO_TWELVE.split(), 1)},
    "ثلاثه": 3, "ثلاث": 3, "اربعه": 4, "اربع": 4, "خمسه": 5, "خمس": 5, "سته": 6, "ست": 6,
    "سبعه": 7, "سبع": 7, "ثمانيه": 8, "ثماني": 8, "تسعه": 9, "تسع": 9, "عشره": 10, "عشر": 10,
}  # fmt: skip
_MONTHS = tuple(
    tuple(names.split())
    for names in (
        "january jan يناير", "february feb فبراير", "march mar مارس", "april apr ابريل",
        "may مايو", "june jun يونيو يونيه", "july jul يوليو يوليه", "august aug اغسطس",
        "september sept sep سبتمبر", "october oct اكتوبر", "november nov نوفمبر",
        "december dec ديسمبر",
    )
)  # fmt: skip

# --- text ---------------------------------------------------------------------------

_SEPARATORS = str.maketrans({"٬": ",", "٫": ".", "،": ","})
_ARABIC_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"})


def normalised(sentence: str) -> str:
    """The same sentence however it was typed: digits 0-9, single spaces, lower case."""
    text = unicodedata.normalize("NFKC", sentence).translate(_SEPARATORS).lower()
    # Every decimal digit there is, Arabic and Persian ones among them.
    text = "".join(str(unicodedata.digit(c)) if c.isdecimal() else c for c in text)
    # Cut here: one character can become 18, and what comes after this takes longer for more text.
    return " ".join(re.sub(r"[\x00-\x1f\x7f\ud800-\udfff]", " ", text).split())[:MAX_WORDS].strip()


def folded(text: str) -> str:
    """`normalised`, and one spelling for the Arabic letters that people write in several ways."""
    text = normalised(text).replace("’", "'").replace("ـ", "")
    text = "".join(c for c in text if not "\u064b" <= c <= "\u065f")  # vowel marks
    return text.translate(_ARABIC_LETTERS)


def _alternatives(phrases: Iterable[str]) -> str:
    """A pattern for any of these phrases, longest first, as whole words. Arabic writes "and",
    "with", "for" and "the" together with the next word."""
    parts = []
    for phrase in sorted({folded(p) for p in phrases} - {""}, key=lambda p: (-len(p), p)):
        words = r"[\s-]+".join(re.escape(w) for w in re.split(r"[\s-]+", phrase))
        if phrase[0].isalnum():
            # A digit may stand right before it: "200usd".
            words = r"(?<![^\W\d])(?:[وف]?(?:لل|[بلك]?ال|[بلك])|[وف])?" + words
        # A sign with a number right behind it belongs to that number: "for 2 $200".
        words += r"(?!\w)" if phrase[-1].isalnum() else r"(?!\d)"
        parts.append(words)
    return "(?:" + "|".join(parts) + ")" if parts else r"(?!)"


@lru_cache(maxsize=512)
def _anywhere(phrases: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(_alternatives(phrases))


def _holds(text: str, phrases: tuple[str, ...]) -> bool:
    return _anywhere(phrases).search(text) is not None


# --- numbers ------------------------------------------------------------------------

_DIGITS = re.compile(r"(?<![\d])(?<!\d[.,/])\d+(?:[.,]\d+)*")
_THOUSAND = re.compile(r"k(?!\w)")
_FILLER = r"(?:\s+(?:of|is|about|around|a|only|just))*\s*:?\s*"


def _value(digits: str) -> float | None:
    """ "1,000", "1.000" and "1,000.50" as people mean them; None for "12.03.2027"."""
    groups = re.split(r"[.,]", digits)
    marks = re.sub(r"\d", "", digits)
    if len(groups[0]) > 12:
        return None
    if not marks:
        return float(digits)
    thousands = len(groups[0]) <= 3 and groups[0] != "0" and all(len(g) == 3 for g in groups[1:])
    if thousands and len(set(marks)) == 1:
        return float("".join(groups))
    if len(set(marks[:-1])) > 1 or any(len(g) != 3 for g in groups[1:-1]):
        return None
    if len(marks) > 1 and marks[-1] == marks[0]:
        return None
    return float("".join(groups[:-1]) + "." + groups[-1])


@dataclass(frozen=True)
class _Number:
    value: float
    start: int
    end: int


@lru_cache(maxsize=64)
def _numbers(text: str) -> tuple[_Number, ...]:
    found = []
    for match in _DIGITS.finditer(text):
        value, end = _value(match[0]), match.end()
        if value is not None and (k := _THOUSAND.match(text, end)):
            value, end = value * 1000, k.end()
        if value is not None:
            found.append(_Number(value, match.start(), end))
    for match in _anywhere(tuple(_NUMBER_WORDS)).finditer(text):
        word = next((w for w in _NUMBER_WORDS if match[0].endswith(w)), None)
        if word is not None:
            found.append(_Number(float(_NUMBER_WORDS[word]), match.start(), match.end()))
    return tuple(sorted(found, key=lambda n: n.start)[:_MOST_NUMBERS])


@dataclass(frozen=True)
class _Claim:
    """A number as one filter sees it."""

    value: float
    span: Span
    unit: Literal["own", "other", "none"]
    direction: Direction | None
    introduced: bool  # bare, but after one of the filter's words


class _Units:
    """The patterns of one filter."""

    def __init__(self, item: Filter) -> None:
        self.factors = {folded(word): factor for word, factor in item.multiples}
        own = _alternatives((*item.units, *self.factors))
        self.multiple = re.compile(_alternatives(self.factors))
        self.own_after = re.compile(rf"\s*\+?[\s-]*({own})")
        self.own_before = re.compile(rf"{_alternatives(item.units)}\s*$")
        other = _alternatives(item.other_units)
        self.other_after = re.compile(rf"\s*\+?[\s-]*{other}")
        self.other_before = re.compile(rf"{other}\s*$")
        self.before = re.compile(rf"{_alternatives(item.before)}{_FILLER}$")
        sign = rf"(?:{_alternatives((*item.units, *item.other_units))}\s*)?"
        self.limit = re.compile(
            rf"(?:(?P<most>{_alternatives(_MOST)})|(?P<least>{_alternatives(_LEAST)}))"
            rf"{_FILLER}{sign}$"
        )
        joined = rf"\s*\+?[\s-]*(?:{_alternatives((*item.units, *item.other_units))})?"
        self.limit_after = re.compile(
            rf"(?:(?P<plus>\s*\+)|{joined}\s*"
            rf"(?:(?P<most>{_alternatives(_MOST_AFTER)})|"
            rf"(?P<least>{_alternatives(_LEAST_AFTER)}|\+)))"
        )
        self.between = re.compile(
            rf"\s*(?:{own})?\s*(?P<joined>-|–|—|to|and|or|الي|او|و)\s*"
            rf"(?:{_alternatives(item.units)})?\s*"
        )
        self.starts_range = re.compile(rf"{_alternatives(('between', 'بين'))}{_FILLER}{sign}$")


@lru_cache(maxsize=128)
def _units(item: Filter) -> _Units:
    return _Units(item)


_AGE_BEFORE = re.compile(
    rf"{_alternatives(_AGES)}\s+(?:{_alternatives((*_MOST, *_LEAST))}){_FILLER}$"
    rf"|{_alternatives(('aged', 'age', 'ages', 'عمر', 'سن'))}{_FILLER}$"
)
_NOT_THIS_LONG_BEFORE = re.compile(r"(?:next|this|last|every|per|any|times an?)\s+$")
_NOT_THIS_LONG_AFTER = re.compile(r"\s+(?:القادم|المقبل|الجاي)")


def _counts_something(text: str, end: int) -> bool:
    """Whether a noun follows, so that a bare number counts that: "under 20 minutes"."""
    follows = re.match(r"[\s-]*(\+?)([^\W\d_]+|[$€£¥%](?!\d))", text[end:])
    if follows is None:
        return False
    if _anywhere((*_MOST_AFTER, *_LEAST_AFTER, *_MOST, *_LEAST)).match(
        text, end + follows.start(2)
    ):
        return False
    return follows[2] not in _SMALL_WORDS or follows.start(2) == 0


def _claims(item: Filter, text: str) -> list[_Claim]:
    units, numbers = _units(item), _numbers(text)
    claims: list[_Claim] = []
    for number in numbers:
        before, start, end, value = text[: number.start], number.start, number.end, number.value
        unit: Literal["own", "other", "none"] = "none"
        attached = before[-1:].strip() and units.own_before.search(before)
        if attached and not units.other_before.search(before):
            unit = "own"  # whatever follows: "$200 try quad biking" has nothing to do with lira
        elif (match := units.other_after.match(text, end)) or units.other_before.search(before):
            unit = "other"
            end = match.end() if match else end
        elif match := units.own_after.match(text, end):
            unit, end = "own", match.end()
            word = units.multiple.fullmatch(match[1])
            if word:
                value *= _factor(units, match[1])
        elif units.own_before.search(before):
            unit = "own"
        direction: Direction | None = None
        if limit := units.limit.search(before):
            direction = "most" if limit["most"] else "least"
            start = limit.start()
        elif limit := units.limit_after.match(text, number.end):
            direction = "most" if limit["most"] else "least"
            end = max(end, limit.end())
        introduced = bool(units.before.search(before)) and not _counts_something(text, number.end)
        if _AGE_BEFORE.search(before) and unit == "none":
            introduced = False
        claims.append(_Claim(value, (start, end), unit, direction, introduced))
    claims = _ranges(units, text, numbers, claims)
    for match in units.multiple.finditer(text):
        # "a week", "يومين": the word is the number.
        taken = any(c.span[0] <= match.start() < c.span[1] for c in claims)
        if (
            not taken
            and not _NOT_THIS_LONG_BEFORE.search(text[: match.start()])
            and not _NOT_THIS_LONG_AFTER.match(text, match.end())
        ):
            ahead = units.limit.search(re.sub(r"\ban?\s+$", "", text[: match.start()]))
            behind = None if ahead else units.limit_after.match(text, match.end())
            limit = ahead or behind
            side: Direction | None = None
            if limit:
                side = "most" if limit["most"] else "least"
            start = ahead.start() if ahead else match.start()
            end = behind.end() if behind else match.end()
            value = float(_factor(units, match[0]))
            claims.append(_Claim(value, (start, end), "own", side, False))
    return claims


def _factor(units: _Units, word: str) -> int:
    word = re.sub(r"[\s-]+", " ", word)
    return next(f for known, f in units.factors.items() if word.endswith(known))


def _ranges(
    units: _Units, text: str, numbers: Sequence[_Number], claims: list[_Claim]
) -> list[_Claim]:
    """ "100 to 200 dollars": both numbers are dollars, one the low end and one the high end."""
    result = list(claims)
    for i in range(len(result) - 1):
        first, second = result[i], result[i + 1]
        if not units.between.fullmatch(text, numbers[i].end, numbers[i + 1].start):
            continue
        noun = _counts_something(text, numbers[i + 1].end)
        if not _is_range(units, text, numbers[i], numbers[i + 1], first, second, noun):
            continue
        if first.unit == "none" and second.unit != "none":
            by = second.value / numbers[i + 1].value if numbers[i + 1].value else 1
            first = replace(first, unit=second.unit, value=first.value * by)
        elif second.unit == "none" and first.unit != "none":
            second = replace(second, unit=first.unit)
        # The words before the range and the noun behind it hold for both numbers.
        introduced = bool(units.before.search(text[: numbers[i].start])) and not noun
        if first.value < second.value and second.direction in (None, "most"):
            result[i] = replace(first, direction="low", introduced=introduced)
            result[i + 1] = replace(second, direction="high", introduced=introduced)
    return result


def _is_range(
    units: _Units,
    text: str,
    low: _Number,
    high: _Number,
    first: _Claim,
    second: _Claim,
    noun: bool,
) -> bool:
    """Not when they count two things: "2 days and 4 people", "under $200 or 5,000 pounds"."""
    if first.unit != "none" and (noun if second.unit == "none" else second.unit != first.unit):
        return False
    match = units.between.fullmatch(text, low.end, high.start)
    joined = match["joined"] if match else ""
    if joined in ("and", "و"):
        return units.starts_range.search(text[: low.start]) is not None
    return joined not in ("or", "او") or first.direction != "most"


def _fits(item: Filter, claim: _Claim) -> bool:
    if claim.direction is None:
        return item.plain
    if item.kind == "at_most":
        return claim.direction in ("most", "high")
    return claim.direction in ("least", "low") or (item.plain and claim.direction == "high")


def _allowed(item: Filter, text: str) -> list[_Claim]:
    """The numbers of the sentence that this filter may use."""
    return [
        c
        for c in _claims(item, text)
        if (c.unit == "own" or (c.unit == "none" and c.introduced))
        and _fits(item, c)
        and item.low <= c.value <= item.high
        and (not item.whole or c.value == int(c.value))
    ]


def _as_number(raw: Any) -> float | None:
    if isinstance(raw, str):
        text = folded(raw).strip(" $")
        return _value(text) if re.fullmatch(r"\d+(?:[.,]\d+)*", text) else None
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return None
    try:
        value = float(raw)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _plain_number(value: float) -> int | float:
    return int(value) if value == int(value) else value


def _other_currency(filters: Sequence[Filter], text: str) -> tuple[str, ...]:
    """Filters whose number stands beside a unit that isn't ours."""
    names = []
    for item in filters:
        if item.kind not in ("at_most", "at_least") or not item.other_units:
            continue
        for claim in _claims(item, text):
            if claim.unit == "other" and (
                _fits(item, claim) and (item.kind == "at_most" or claim.direction is not None)
            ):
                names.append(item.name)
                break
    return tuple(names)


# --- months -------------------------------------------------------------------------

_IN_MONTH = re.compile(r"(?:in|during|early|late|mid|next|this|of|for|until|by|and|or|to|[,-])\s*$")
_YEAR = re.compile(r"[\s,/-]*(20\d\d)(?!\d)")
_WRITTEN = re.compile(r"(?<![\d/-])(?:(20\d\d)[-/](\d\d?)|(\d\d?)[-/](20\d\d))(?![\d/-])")
_NEXT_MONTH = ("next month", "الشهر القادم", "الشهر المقبل", "الشهر الجاي")
_THIS_MONTH = ("this month", "هذا الشهر", "الشهر الحالي", "الشهر ده")


def _months(text: str, today: date) -> dict[str, Span]:
    """The months that the sentence names, from this one on, as "2027-03"."""
    found: dict[str, Span] = {}

    def add(month: int, year: int | None, span: Span) -> None:
        if year is None:
            year = today.year + (month < today.month)
        if 1 <= month <= 12 and (today.year, today.month) <= (year, month):
            found.setdefault(f"{year}-{month:02d}", span)

    for number, names in enumerate(_MONTHS, 1):
        for match in _anywhere(names).finditer(text):
            year = _YEAR.match(text, match.end())
            if match[0] == "may" and not year and not _IN_MONTH.search(text[: match.start()]):
                continue  # "we may bring a dog"
            span = (match.start(), year.end() if year else match.end())
            add(number, int(year[1]) if year else None, span)
    for match in _WRITTEN.finditer(text):
        year_first = match[1] is not None
        month, written = (match[2], match[1]) if year_first else (match[3], match[4])
        add(int(month), int(written), match.span())
    for phrases, later in ((_THIS_MONTH, 0), (_NEXT_MONTH, 1)):
        for match in _anywhere(phrases).finditer(text):
            years, month_index = divmod(today.month - 1 + later, 12)
            add(month_index + 1, today.year + years, match.span())
    return found


def _month_number(raw: Any) -> int | None:
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if not isinstance(raw, str):
        return None
    text = folded(raw)
    if match := re.fullmatch(r"(?:20\d\d-)?(\d\d?)(?:-\d\d?)?", text):
        return int(match[1])
    first = text.split()[0] if text else ""
    return next((n for n, names in enumerate(_MONTHS, 1) if first in map(folded, names)), None)


# --- the two readers ----------------------------------------------------------------


def _phrases(choice: Choice) -> tuple[str, ...]:
    return (choice.label, *choice.words)


async def checked(
    raw: Any,
    sentence: str,
    filters: Sequence[Filter],
    resolve: Resolve,
    today: date,
    left: str | None = None,
) -> Reading:
    """What a model answered, without anything that the sentence does not say or that nobody may
    ask for. Numbers and months that stand in the sentence but not in the answer are added: models
    leave out one end of a range now and then. `left` is what to look for when the model names
    nothing, as it does when the rest of the sentence became a filter; otherwise the sentence."""
    text = folded(sentence)
    answer = raw if isinstance(raw, dict) else {}
    kept: dict[str, Any] = {}
    unknown: list[str] = []
    for item in filters:
        given = answer.get(item.name)
        value = None if given is None else await _checked_value(item, given, text, resolve, today)
        if value is None and item.kind == "lookup" and not item.named_only:
            unknown += _short_text(given)
        if value is None:
            value = _stated(item, text, today)[0]
        if value is not None:
            kept[item.name] = value
    words = answer.get("words")
    wanted = normalised(words) if isinstance(words, str) else ""
    wanted = wanted or (normalised(sentence) if left is None else left)
    for name in unknown:
        # A place that isn't one of ours can still be in a text: "Mount Sinai".
        if not _holds(folded(wanted), (name,)):
            wanted = normalised(f"{wanted} {name}")
    return Reading(kept, wanted, _other_currency(filters, text))


def _short_text(given: Any) -> list[str]:
    name = folded(given) if isinstance(given, str) and len(given) <= MAX_WORDS else ""
    return [name] if re.search(r"[^\W_]", name) else []


def _stated(item: Filter, text: str, today: date) -> tuple[Any, list[Span]]:
    """The number or month that the sentence gives for this filter, and where."""
    if item.kind == "month":
        months = _months(text, today)
        return (next(iter(months)), list(months.values())) if len(months) == 1 else (None, [])
    if item.kind not in ("at_most", "at_least"):
        return None, []
    claims = _allowed(item, text)
    spans = [c.span for c in claims]
    spans += [c.span for c in _claims(item, text) if c.unit == "other"]
    if not claims:
        return None, spans
    highest = item.kind == "at_most" or item.plain
    return _plain_number((max if highest else min)(c.value for c in claims)), spans


async def _checked_value(item: Filter, given: Any, text: str, resolve: Resolve, today: date) -> Any:
    if item.kind in ("at_most", "at_least"):
        number = _as_number(given)
        if number is None or not any(math.isclose(number, c.value) for c in _allowed(item, text)):
            return None
        return _plain_number(number)
    if item.kind == "month":
        wanted = _month_number(given)
        return next((m for m in _months(text, today) if int(m[5:]) == wanted), None)
    if item.kind == "any_of":
        keys = [given] if isinstance(given, str) else given
        if not isinstance(keys, list):
            return None
        refused = _only_refused(item, text)
        return [c.key for c in item.choices if c.key in keys and c.key not in refused] or None
    if not isinstance(given, str) or not given.strip() or len(given) > MAX_WORDS:
        return None
    if item.kind == "one_of":
        choice = next((c for c in item.choices if c.key == given), None)
        if choice is None or (item.named_only and not _holds(text, _phrases(choice))):
            return None
        return choice.key
    if item.named_only and not _holds(text, (given,)):
        return None
    if key := await resolve(item.name, " ".join(given.split())):
        return key
    # "Petra, Jordan" or "Siwa Oasis": one of our names among other words.
    return None if item.named_only else (await _named(item, folded(given), resolve))[0]


async def read_by_rules(
    sentence: str,
    filters: Sequence[Filter],
    resolve: Resolve,
    today: date,
    ignored_words: Collection[str] = (),
) -> Reading:
    """The same without a model: numbers with their units, months, and the words of the choices and
    of the project's own names. It misses what is said in other words, but it invents nothing."""
    text = folded(sentence)
    kept: dict[str, Any] = {}
    used: list[Span] = []
    for item in filters:
        value: Any = None
        spans: list[Span] = []
        if item.kind in ("at_most", "at_least", "month"):
            value, spans = _stated(item, text, today)
        elif item.kind == "lookup":
            value, spans = await _named(item, text, resolve)
        else:
            keys, spans = _chosen(item, text)
            if item.kind == "any_of":
                value = keys or None
            elif len(keys) == 1:
                value = keys[0]
        if value is not None:
            kept[item.name] = value
        used += spans
    left = _left(text, used, ignored_words)
    return Reading(kept, left, _other_currency(filters, text))


def _refused(text: str, start: int) -> bool:
    return re.search(rf"{_alternatives(_NOT)}\s*(?:an?\s+)?$", text[:start]) is not None


def _only_refused(item: Filter, text: str) -> set[str]:
    """What the sentence names only to say no to it: "without kids"."""
    matches = [
        (c.key, m.start()) for c in item.choices for m in _anywhere(_phrases(c)).finditer(text)
    ]
    wanted = {key for key, start in matches if not _refused(text, start)}
    return {key for key, _ in matches} - wanted


def _chosen(item: Filter, text: str) -> tuple[list[str], list[Span]]:
    matches = [
        (match.span(), choice.key)
        for choice in item.choices
        for match in _anywhere(_phrases(choice)).finditer(text)
    ]
    # The longest first: "airport pickup" is not also a pickup from the hotel.
    matches.sort(key=lambda m: (m[0][0] - m[0][1], m[0][0]))
    taken: list[Span] = []
    keys = set()
    for (start, end), key in matches:
        if any(start < b and a < end for a, b in taken):
            continue
        taken.append((start, end))
        if not _refused(text, start):
            keys.add(key)
    return [c.key for c in item.choices if c.key in keys], taken


async def _named(item: Filter, text: str, resolve: Resolve) -> tuple[str | None, list[Span]]:
    """A name of the project's own. With two different ones we choose none: either would hide what
    the other finds. "From Cairo" is where the trip starts, unless it is the only place."""
    words = list(re.finditer(r"[^\W_]+(?:'[^\W_]+)?", text))
    found: list[tuple[str, Span, bool]] = []
    i = 0
    while i < len(words):
        step = 1
        for size in range(min(_LONGEST_NAME, len(words) - i), 0, -1):
            name = " ".join(w[0] for w in words[i : i + size])
            if name in _SMALL_WORDS or name.isdigit():
                continue
            if key := await resolve(item.name, name):
                span = (words[i].start(), words[i + size - 1].end())
                starts_there = i > 0 and words[i - 1][0] in ("from", "leaving", "من")
                found.append((key, span, starts_there))
                step = size
                break
        i += step
    wanted = [f for f in found if not f[2]] or found
    if len({key for key, _, _ in wanted}) != 1:
        return None, []
    return wanted[0][0], [span for _, span, _ in wanted]


def to_look_for(words: str, ignored_words: Collection[str] = ()) -> str:
    """Without the words that say nothing about an item. Empty for "the" or an emoji."""
    return _left(folded(words), (), ignored_words)


def _left(text: str, used: Iterable[Span], ignored_words: Collection[str]) -> str:
    letters = list(text)
    for start, end in used:
        letters[start:end] = " " * (end - start)
    without = _SMALL_WORDS | {folded(w) for w in ignored_words}
    words = re.findall(r"[^\W_]+(?:'[^\W_]+)?", "".join(letters))
    return " ".join(w for w in words if w not in without)[:MAX_WORDS].strip()
