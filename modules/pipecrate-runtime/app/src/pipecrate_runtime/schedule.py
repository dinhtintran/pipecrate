"""Connection schedules: what users pick, and when the next run is due.

A schedule is stored on the connection as JSON, in one of four shapes:

    {"kind": "manual"}                                       only Run now
    {"kind": "every", "minutes": 60}                         every N minutes from midnight
    {"kind": "daily", "times": ["06:00"], "days": [0, 4]}    0 = Monday ... 6 = Sunday
    {"kind": "cron", "expression": "0 6 * * 1-5"}            five-field cron

Times are wall-clock times in the app's timezone (`config.timezone`). Every shape compiles
to one or more cron-like specs, so there is a single "next time" algorithm.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, TypeAdapter, ValidationError, field_validator

from pipecrate_runtime.connectors import ConfigError

EVERY_MINUTES = (5, 10, 15, 30, 60, 120, 180, 240, 360, 480, 720)
MIN_GAP = timedelta(minutes=5)
SEARCH_DAYS = 366 * 8 + 2  # "29 February" fits in any eight-year window
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class Manual(BaseModel, extra="forbid"):
    kind: Literal["manual"]


class Every(BaseModel, extra="forbid"):
    kind: Literal["every"]
    minutes: int

    @field_validator("minutes")
    @classmethod
    def _allowed(cls, value: int) -> int:
        if value not in EVERY_MINUTES:
            raise ValueError("Choose one of the listed intervals.")
        return value


class Daily(BaseModel, extra="forbid"):
    kind: Literal["daily"]
    times: list[str] = Field(min_length=1, max_length=24)
    days: list[int] = Field(default=[0, 1, 2, 3, 4, 5, 6], min_length=1, max_length=7)

    @field_validator("times")
    @classmethod
    def _times(cls, values: list[str]) -> list[str]:
        bad = [v for v in values if not TIME_RE.match(v)]
        if bad:
            raise ValueError(f"Use 24-hour HH:MM times, such as 06:30 (not {bad[0]!r}).")
        return sorted(set(values))

    @field_validator("days")
    @classmethod
    def _days(cls, values: list[int]) -> list[int]:
        if any(not 0 <= d <= 6 for d in values):
            raise ValueError("Days are 0 (Monday) to 6 (Sunday).")
        return sorted(set(values))


class Cron(BaseModel, extra="forbid"):
    kind: Literal["cron"]
    expression: str = Field(min_length=1, max_length=120)

    @field_validator("expression")
    @classmethod
    def _parse(cls, value: str) -> str:
        value = " ".join(value.split())
        parse_cron(value)  # raises ValueError with a readable message
        return value


Schedule = Annotated[Manual | Every | Daily | Cron, Field(discriminator="kind")]
_ADAPTER: TypeAdapter = TypeAdapter(Schedule)
MANUAL = {"kind": "manual"}


def parse_schedule(raw: dict | None, tz: ZoneInfo) -> dict:
    """Validated schedule as stored JSON. Raises ConfigError with a `schedule` field."""
    if raw is None:
        return dict(MANUAL)
    try:
        model = _ADAPTER.validate_python(raw)
    except ValidationError as exc:
        error = exc.errors()[0]
        text = "Choose how often to run." if error["type"] in (
            "union_tag_invalid", "union_tag_not_found", "model_attributes_type") \
            else error["msg"].removeprefix("Value error, ")
        raise ConfigError({"schedule": text}) from exc
    schedule = model.model_dump()
    times = upcoming(schedule, datetime.now(UTC), tz, 12)
    if schedule["kind"] != "manual" and not times:
        raise ConfigError({"schedule": "This schedule never runs."})
    if any(b - a < MIN_GAP for a, b in zip(times, times[1:], strict=False)):
        raise ConfigError({"schedule": "Runs can start at most every 5 minutes."})
    return schedule


# -- compiled specs -------------------------------------------------------------------

@dataclass(frozen=True)
class Spec:
    minutes: tuple[int, ...]
    hours: tuple[int, ...]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Monday
    any_day: bool = True
    any_weekday: bool = True

    def matches(self, day: date) -> bool:
        if day.month not in self.months:
            return False
        dom, dow = day.day in self.days, day.weekday() in self.weekdays
        if self.any_day and self.any_weekday:
            return True
        if self.any_day:
            return dow
        if self.any_weekday:
            return dom
        return dom or dow  # cron: either field may match when both are restricted


ALL_DAYS, ALL_MONTHS = frozenset(range(1, 32)), frozenset(range(1, 13))
ALL_WEEKDAYS = frozenset(range(7))


def compile_specs(schedule: dict) -> list[Spec]:
    kind = schedule["kind"]
    if kind == "every":
        n = schedule["minutes"]
        minutes = tuple(range(0, 60, n)) if n < 60 else (0,)
        hours = tuple(range(24)) if n < 60 else tuple(range(0, 24, n // 60))
        return [Spec(minutes, hours, ALL_DAYS, ALL_MONTHS, ALL_WEEKDAYS)]
    if kind == "daily":
        weekdays = frozenset(schedule["days"])
        return [Spec((int(t[3:]),), (int(t[:2]),), ALL_DAYS, ALL_MONTHS, weekdays,
                     any_weekday=len(weekdays) == 7) for t in schedule["times"]]
    if kind == "cron":
        return [parse_cron(schedule["expression"])]
    return []


MACROS = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *",
          "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *"}
MONTH_NAMES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
               "dec")
CRON_DAY_NAMES = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
FIELDS = (("minute", 0, 59, ()), ("hour", 0, 23, ()), ("day of month", 1, 31, ()),
          ("month", 1, 12, MONTH_NAMES), ("day of week", 0, 7, CRON_DAY_NAMES))


def parse_cron(expression: str) -> Spec:
    text = MACROS.get(expression.strip().lower(), expression)
    parts = text.split()
    if len(parts) != 5:
        raise ValueError("A cron expression has five fields: minute hour day month weekday "
                         "(for example 0 6 * * 1-5).")
    values = [_field(part, *spec) for part, spec in zip(parts, FIELDS, strict=True)]
    # Cron weekdays: 0 and 7 are Sunday. Python: Monday is 0.
    weekdays = frozenset((d - 1) % 7 for d in values[4])
    return Spec(tuple(sorted(values[0])), tuple(sorted(values[1])), frozenset(values[2]),
                frozenset(values[3]), weekdays, any_day=parts[2] == "*",
                any_weekday=parts[4] == "*")


def _field(text: str, name: str, low: int, high: int, names: tuple[str, ...]) -> set[int]:
    def number(token: str) -> int:
        token = token.lower()
        if token in names:
            return names.index(token) + (1 if name == "month" else 0)
        if not token.isdigit():
            raise ValueError(f"Cron {name}: {token!r} is not a number.")
        value = int(token)
        if not low <= value <= high:
            raise ValueError(f"Cron {name} must be between {low} and {high}.")
        return value

    out: set[int] = set()
    for item in text.split(","):
        body, _, step_text = item.partition("/")
        step = number(step_text) if step_text else 1
        if step < 1:
            raise ValueError(f"Cron {name}: the step must be at least 1.")
        if body == "*":
            start, end = low, high
        elif "-" in body:
            first, _, last = body.partition("-")
            start, end = number(first), number(last)
            if start > end:
                raise ValueError(f"Cron {name}: {body} goes backwards.")
        else:
            start = number(body)
            end = high if step_text else start
        out.update(range(start, end + 1, step))
    return out


# -- next times -----------------------------------------------------------------------

def upcoming(schedule: dict | None, after: datetime, tz: ZoneInfo, count: int = 1) \
        -> list[datetime]:
    """The next `count` run times (UTC) strictly after `after`."""
    specs = compile_specs(schedule or MANUAL)
    out: list[datetime] = []
    cursor = after
    while specs and len(out) < count:
        found = _next(specs, cursor, tz)
        if found is None:
            break
        out.append(found)
        cursor = found
    return out


def next_run(schedule: dict | None, after: datetime, tz: ZoneInfo) -> datetime | None:
    found = upcoming(schedule, after, tz, 1)
    return found[0] if found else None


def _next(specs: list[Spec], after: datetime, tz: ZoneInfo) -> datetime | None:
    day = after.astimezone(tz).date()
    for _ in range(SEARCH_DAYS):
        best: datetime | None = None
        for spec in specs:
            if spec.matches(day):
                found = _first_in_day(spec, day, after, tz)
                if found and (best is None or found < best):
                    best = found
        if best:
            return best
        day += timedelta(days=1)
    return None


def _first_in_day(spec: Spec, day: date, after: datetime, tz: ZoneInfo) -> datetime | None:
    for hour in spec.hours:
        for minute in spec.minutes:
            local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
            moment = local.astimezone(UTC)
            if moment.astimezone(tz).replace(tzinfo=None) != local.replace(tzinfo=None):
                continue  # skipped by a daylight-saving change
            if moment > after:
                return moment
    return None


# -- text -----------------------------------------------------------------------------

def describe(schedule: dict | None) -> str:
    schedule = schedule or MANUAL
    kind = schedule["kind"]
    if kind == "every":
        n = schedule["minutes"]
        if n < 60:
            return f"Every {n} minutes"
        return "Every hour" if n == 60 else f"Every {n // 60} hours"
    if kind == "daily":
        times = ", ".join(schedule["times"])
        return f"{_days_text(schedule['days'])} at {times}"
    if kind == "cron":
        return f"Cron {schedule['expression']}"
    return "Only when you press Run now"


def _days_text(days: list[int]) -> str:
    if len(days) == 7:
        return "Every day"
    if days == [0, 1, 2, 3, 4]:
        return "Mon–Fri"
    if days == [5, 6]:
        return "Sat–Sun"
    return ", ".join(DAY_NAMES[d] for d in days)
