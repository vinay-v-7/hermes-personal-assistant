from lib.gcal import (
    SEND_UPDATES,
    create_event,
    event_body,
    flag_conflicts,
    list_events,
    mark_cancelled,
    mark_done,
    update_event,
)
import pytest
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")


class FakeExecute:
    def __init__(self, payload):
        self.payload = payload

    def execute(self):
        return self.payload


class FakeEvents:
    def __init__(self, recorder):
        self.recorder = recorder
        self.store = {
            "evt-1": {"id": "evt-1", "summary": "Call the bank"},
        }

    def insert(self, calendarId, body, sendUpdates):
        self.recorder.append(
            {"op": "insert", "calendarId": calendarId, "body": body, "sendUpdates": sendUpdates}
        )
        assert "attendees" not in body
        assert sendUpdates == SEND_UPDATES
        created = {"id": "evt-new", "summary": body.get("summary"), "htmlLink": "https://cal.example/x"}
        self.store[created["id"]] = created
        return FakeExecute(created)

    def patch(self, calendarId, eventId, body, sendUpdates):
        self.recorder.append(
            {
                "op": "patch",
                "calendarId": calendarId,
                "eventId": eventId,
                "body": body,
                "sendUpdates": sendUpdates,
            }
        )
        assert "attendees" not in body
        assert sendUpdates == SEND_UPDATES
        current = dict(self.store.get(eventId) or {"id": eventId})
        current.update(body)
        self.store[eventId] = current
        return FakeExecute(current)

    def get(self, calendarId, eventId):
        return FakeExecute(self.store[eventId])

    def list(self, calendarId, timeMin, timeMax, singleEvents, orderBy):
        items = [
            {
                "id": "a",
                "summary": "One",
                "start": {"dateTime": "2026-11-06T10:00:00+05:30"},
                "end": {"dateTime": "2026-11-06T11:00:00+05:30"},
            },
            {
                "id": "b",
                "summary": "Two",
                "start": {"dateTime": "2026-11-06T10:30:00+05:30"},
                "end": {"dateTime": "2026-11-06T11:30:00+05:30"},
            },
        ]
        return FakeExecute({"items": items})


class FakeService:
    def __init__(self):
        self.recorder = []
        self._events = FakeEvents(self.recorder)

    def events(self):
        return self._events


def test_event_body_has_no_attendees():
    body = event_body(title="Call", start="2026-11-06T17:00:00+05:30")
    assert "attendees" not in body
    assert body["start"]["timeZone"] == "Asia/Kolkata"


def test_create_never_invites():
    service = FakeService()
    created = create_event(service, title="Call the bank", start="2026-11-06T17:00:00+05:30")
    assert created["id"] == "evt-new"
    assert service.recorder[0]["sendUpdates"] == "none"
    assert "attendees" not in service.recorder[0]["body"]


def test_mark_done_prefixes_and_does_not_delete():
    service = FakeService()
    marked = mark_done(service, "evt-1")
    assert marked["summary"].startswith("Done: ")
    assert not hasattr(service.events(), "delete")
    assert all(call["op"] != "delete" for call in service.recorder)


def test_mark_cancelled_prefixes_and_does_not_delete():
    service = FakeService()
    marked = mark_cancelled(service, "evt-1")
    assert marked["summary"].startswith("Cancelled: ")
    assert all(call["op"] != "delete" for call in service.recorder)


def test_update_keeps_send_updates_none():
    service = FakeService()
    update_event(service, "evt-1", title="Moved")
    assert service.recorder[0]["sendUpdates"] == "none"


def test_list_flags_conflicts_and_routes_mailbox(tmp_path):
    personal = FakeService()
    professional = FakeService()
    profile = tmp_path / "profiles" / "person1"
    profile.mkdir(parents=True)
    (profile / ".env").write_text(
        "GMAIL_ADDRESS=me@example.com\nGMAIL_APP_PASSWORD=abcdefghijklmnop\n"
        "GMAIL_PROFESSIONAL_ADDRESS=work@example.com\nGMAIL_PROFESSIONAL_APP_PASSWORD=ponmlkjihgfedcba\n",
        encoding="utf-8",
    )
    payload = list_events(
        profile_dir=profile,
        mailbox="both",
        start="2026-11-06T00:00:00+05:30",
        end="2026-11-07T00:00:00+05:30",
        services={"personal": personal, "professional": professional},
    )
    mailboxes = {event["mailbox"] for event in payload["events"]}
    assert mailboxes == {"personal", "professional"}
    assert any(event.get("conflict") for event in payload["events"])


def test_overlapping_flag_helper():
    events = [
        {
            "id": "a",
            "start": {"dateTime": "2026-11-06T10:00:00+05:30"},
            "end": {"dateTime": "2026-11-06T11:00:00+05:30"},
        },
        {
            "id": "b",
            "start": {"dateTime": "2026-11-06T12:00:00+05:30"},
            "end": {"dateTime": "2026-11-06T13:00:00+05:30"},
        },
    ]
    flagged = flag_conflicts(events)
    assert flagged[0]["conflict"] is False
    assert flagged[1]["conflict"] is False
