"""Reads calendar links (iCal) and lists the events of one day."""

import html
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import icalendar
import recurring_ical_events
import requests

log = logging.getLogger(__name__)

CACHE_SECONDS = 300
FETCH_TIMEOUT = 15

_LINE_BREAK = re.compile(r"<(?:br|/p|/div|/li|/h\d)\b[^>]*>", re.I)
_ANCHOR = re.compile(r"<a\b[^>]*?href=[\"']([^\"']*)[\"'][^>]*>(.*?)</a>", re.I | re.S)
# Only real formatting tags, so that a plain-text "<https://...>" survives.
_TAG = re.compile(
    r"</?(?:a|b|i|u|s|p|div|span|font|ul|ol|li|strong|em|h\d|html-blob|table|tbody|tr|td|img|hr)\b[^>]*>",
    re.I,
)


@dataclass(frozen=True)
class Event:
    calendar: str
    title: str
    start: datetime
    end: datetime
    all_day: bool
    location: str = ""
    description: str = ""

    def time_label(self, day_start: datetime, day_end: datetime) -> str:
        if self.all_day:
            return "All day"
        starts_today = self.start >= day_start
        ends_today = self.end <= day_end
        if starts_today and ends_today:
            if self.start == self.end:
                return f"{self.start:%H:%M}"
            return f"{self.start:%H:%M}–{self.end:%H:%M}"
        if starts_today:
            return f"From {self.start:%H:%M}"
        if ends_today:
            return f"Until {self.end:%H:%M}"
        return "All day"


def plain_text(value: str) -> str:
    """Google sends descriptions as HTML. Reduce them to text; keep link targets."""

    def anchor(match):
        url, text = match.group(1), _TAG.sub("", match.group(2)).strip()
        return url if not text or html.unescape(text) == html.unescape(url) else f"{text} ({url})"

    value = _ANCHOR.sub(anchor, value)
    value = _LINE_BREAK.sub("\n", value)
    value = html.unescape(_TAG.sub("", value)).replace("\xa0", " ")
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", value).strip()


def day_bounds(day: date, tz) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=tz)
    following = day + timedelta(days=1)
    return start, datetime(following.year, following.month, following.day, tzinfo=tz)


def _localize(value, tz) -> datetime:
    if not isinstance(value, datetime):
        return datetime(value.year, value.month, value.day, tzinfo=tz)
    return value.replace(tzinfo=tz) if value.tzinfo is None else value.astimezone(tz)


def events_on(calendar: icalendar.Calendar, name: str, day: date, tz) -> list[Event]:
    day_start, day_end = day_bounds(day, tz)
    # Ask for a wider window, then filter here: all-day and floating events
    # carry no time zone, so their edges must be judged in ours.
    found = recurring_ical_events.of(calendar, skip_bad_series=True).between(
        day_start - timedelta(days=1), day_end + timedelta(days=1)
    )
    events = []
    for item in found:
        if str(item.get("STATUS", "")).upper() == "CANCELLED":
            continue
        raw_start = item.start
        start, end = _localize(raw_start, tz), _localize(item.end, tz)
        inside = day_start <= start < day_end if start == end else start < day_end and end > day_start
        if not inside:
            continue
        events.append(
            Event(
                calendar=name,
                title=str(item.get("SUMMARY", "")).strip() or "Busy",
                start=start,
                end=end,
                all_day=not isinstance(raw_start, datetime),
                location=str(item.get("LOCATION", "")).strip(),
                description=plain_text(str(item.get("DESCRIPTION", ""))),
            )
        )
    return events


class Feed:
    """One calendar link. Keeps the last good copy for when a refresh fails."""

    def __init__(self, name: str, url: str):
        self.name = name
        self._url = re.sub(r"^webcal://", "https://", url, flags=re.I)
        self._calendars: list[icalendar.Calendar] = []
        self._checked_at: float | None = None
        self._failed = False
        self._lock = threading.Lock()

    def _refresh(self) -> None:
        if self._checked_at is not None and time.monotonic() - self._checked_at < CACHE_SECONDS:
            return
        try:
            response = requests.get(self._url, timeout=FETCH_TIMEOUT)
            response.raise_for_status()
            calendars = icalendar.Calendar.from_ical(response.content, multiple=True)
            if not calendars:
                raise ValueError("no calendar in response")
            self._calendars = calendars
            self._failed = False
        except Exception as error:
            # The link is a secret and appears in error messages: log the type only.
            log.warning("Could not refresh a %s calendar: %s", self.name, type(error).__name__)
            self._failed = True
        self._checked_at = time.monotonic()

    def events(self, day: date, tz) -> tuple[list[Event], bool]:
        """Return the day's events and whether they are up to date."""
        with self._lock:
            self._refresh()
            calendars, fresh = self._calendars, not self._failed
        try:
            return [e for c in calendars for e in events_on(c, self.name, day, tz)], fresh
        except Exception as error:
            log.warning("Could not read a %s calendar: %s", self.name, type(error).__name__)
            return [], False


class SampleFeed:
    """Made-up events, shown until calendar links are set."""

    name = "Sample"

    def events(self, day: date, tz) -> tuple[list[Event], bool]:
        def at(hour, minute=0):
            return datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)

        start, end = day_bounds(day, tz)
        return [
            Event("Personal", "Water the plants", start, end, True),
            Event("Work", "Team standup", at(9, 30), at(9, 45), False, "https://meet.example.com/standup"),
            Event("Work", "Project review", at(11), at(12), False, "Room 4", "Agenda:\n- Progress\n- Next steps"),
            Event("Personal", "Dentist", at(16, 30), at(17), False, "Example Street 1"),
            Event("Personal", "Dinner with friends", at(19), at(21), False),
        ], True


def agenda(feeds, day: date, tz) -> tuple[list[Event], list[str]]:
    """Return all events of the day in order, and the names of calendars that failed."""
    events, failed = [], []
    for feed in feeds:
        found, fresh = feed.events(day, tz)
        events += found
        if not fresh and feed.name not in failed:
            failed.append(feed.name)
    events.sort(key=lambda e: (not e.all_day, e.start, e.end, e.title))
    return events, failed
