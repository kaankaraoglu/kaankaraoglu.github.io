import sys
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import icalendar
import pytest
import requests

sys.path.insert(0, str(Path(__file__).parents[1]))

import feeds  # noqa: E402
from app import create_app  # noqa: E402

TZ = ZoneInfo("Europe/Stockholm")
PASSWORD = "a long test password"


def ics(*events: str) -> bytes:
    body = "".join(
        f"BEGIN:VEVENT\nUID:{i}\nDTSTAMP:20260101T000000Z\n{event.strip()}\nEND:VEVENT\n"
        for i, event in enumerate(events)
    )
    return f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:test\n{body}END:VCALENDAR\n".replace("\n", "\r\n").encode()


def on(day: date, *events: str):
    return feeds.events_on(icalendar.Calendar.from_ical(ics(*events)), "Work", day, TZ)


def label(event, day):
    return event.time_label(*feeds.day_bounds(day, TZ))


def test_converts_utc_to_local_time():
    day = date(2026, 7, 1)
    (event,) = on(day, "SUMMARY:A\nDTSTART:20260701T080000Z\nDTEND:20260701T090000Z")
    assert label(event, day) == "10:00–11:00"


def test_event_near_midnight_lands_on_the_local_day():
    event = "SUMMARY:A\nDTSTART:20260701T223000Z\nDTEND:20260701T230000Z"
    assert on(date(2026, 7, 1), event) == []
    assert len(on(date(2026, 7, 2), event)) == 1


def test_all_day_event_covers_only_its_day():
    event = "SUMMARY:A\nDTSTART;VALUE=DATE:20260701\nDTEND;VALUE=DATE:20260702"
    assert [len(on(date(2026, 7, d), event)) for d in (1, 2)] == [1, 0]
    assert on(date(2026, 6, 30), event) == []
    assert label(on(date(2026, 7, 1), event)[0], date(2026, 7, 1)) == "All day"


def test_weekly_event_keeps_local_time_across_dst_and_honours_changes():
    weekly = (
        "SUMMARY:Weekly\nDTSTART;TZID=Europe/Stockholm:20261019T090000\n"
        "DTEND;TZID=Europe/Stockholm:20261019T093000\nRRULE:FREQ=WEEKLY\n"
        "EXDATE;TZID=Europe/Stockholm:20261102T090000"
    )
    for day in (date(2026, 10, 19), date(2026, 10, 26)):
        assert label(on(day, weekly)[0], day) == "09:00–09:30"
    assert on(date(2026, 11, 2), weekly) == []


def test_moved_occurrence_replaces_the_original():
    raw = ics(
        "SUMMARY:W\nDTSTART:20260706T080000Z\nDTEND:20260706T090000Z\nRRULE:FREQ=WEEKLY",
        "SUMMARY:Moved\nRECURRENCE-ID:20260713T080000Z\nDTSTART:20260714T080000Z\nDTEND:20260714T090000Z",
    ).replace(b"UID:1", b"UID:0")
    calendar = icalendar.Calendar.from_ical(raw)
    assert feeds.events_on(calendar, "Work", date(2026, 7, 13), TZ) == []
    assert [e.title for e in feeds.events_on(calendar, "Work", date(2026, 7, 14), TZ)] == ["Moved"]


def test_multi_day_event_labels():
    event = "SUMMARY:Trip\nDTSTART:20260701T100000Z\nDTEND:20260703T100000Z"
    labels = [label(on(date(2026, 7, d), event)[0], date(2026, 7, d)) for d in (1, 2, 3)]
    assert labels == ["From 12:00", "All day", "Until 12:00"]


def test_cancelled_event_is_hidden():
    assert on(date(2026, 7, 1), "SUMMARY:A\nSTATUS:CANCELLED\nDTSTART:20260701T080000Z") == []


def test_plain_text():
    assert feeds.plain_text("Hi<br>a &amp; b") == "Hi\na & b"
    assert feeds.plain_text('<a href="https://x.test/">Join</a>') == "Join (https://x.test/)"
    assert feeds.plain_text("Join <https://x.test/>") == "Join <https://x.test/>"


def test_failed_refresh_keeps_old_events_and_hides_the_link(monkeypatch, caplog):
    class Response:
        content = ics("SUMMARY:A\nDTSTART:20260701T080000Z\nDTEND:20260701T090000Z")

        def raise_for_status(self):
            pass

    feed = feeds.Feed("Work", "webcal://x.test/secret-token")
    urls = []
    monkeypatch.setattr(requests, "get", lambda url, timeout: urls.append(url) or Response())
    events, failed = feeds.agenda([feed], date(2026, 7, 1), TZ)
    assert (len(events), failed, urls) == (1, [], ["https://x.test/secret-token"])

    def broken(url, timeout):
        raise requests.ConnectionError(url)

    monkeypatch.setattr(requests, "get", broken)
    feed._checked_at = None
    events, failed = feeds.agenda([feed], date(2026, 7, 1), TZ)
    assert (len(events), failed) == (1, ["Work"])
    assert "secret-token" not in caplog.text


@pytest.fixture
def make_client(tmp_path):
    def make(password=PASSWORD, use_cookies=True, **kwargs):
        env = {"PAGE_PASSWORD": password, "DATA_DIR": str(tmp_path)}
        return create_app(env, **kwargs).test_client(use_cookies=use_cookies)

    return make


def sign_in(client, password=PASSWORD):
    return client.post("/login", data={"password": password})


def test_events_need_a_login(make_client):
    client = make_client()
    response = client.get("/")
    assert response.status_code == 302 and b"Dentist" not in response.data
    assert sign_in(client, "wrong").status_code == 401
    assert client.get("/").status_code == 302
    assert sign_in(client).status_code == 302
    response = client.get("/")
    assert b"Dentist" in response.data and response.headers["Cache-Control"] == "no-store"
    client.post("/logout")
    assert client.get("/").status_code == 302


def test_repeated_wrong_passwords_are_blocked(make_client):
    client = make_client()
    for _ in range(10):
        sign_in(client, "wrong")
    assert sign_in(client).status_code == 429


def test_login_survives_restart_but_not_password_change(make_client):
    first = make_client()
    cookie = sign_in(first).headers["Set-Cookie"].split(";")[0]
    # The test client drops a hand-written Cookie header unless its own jar is off.
    restarted = make_client(use_cookies=False)
    assert restarted.get("/", headers={"Cookie": cookie}).status_code == 200
    changed = make_client("another long password", use_cookies=False)
    assert changed.get("/", headers={"Cookie": cookie}).status_code == 302


def test_event_text_is_escaped(make_client):
    class Hostile:
        name = "Work"

        def events(self, day, tz):
            start, end = feeds.day_bounds(day, tz)
            return [feeds.Event("Work", "<script>x</script>", start, end, True, "javascript:x", "<img src=x>")], True

    client = make_client(feeds=[Hostile()])
    sign_in(client)
    page = client.get("/").data
    assert b"<script" not in page and b"<img" not in page and b'href="javascript' not in page


def test_short_password_is_refused(make_client):
    with pytest.raises(SystemExit):
        make_client("short")
