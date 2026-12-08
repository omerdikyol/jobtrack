"""Filing mail that sync missed, by Gmail link or search."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import jobtrack.web as web_mod
from jobtrack.gmail_link import parse
from jobtrack.models import Classification
from jobtrack.store import Store
from jobtrack.sync import run_sync
from tests.helpers import make_message

BASE = datetime(2026, 11, 1, tzinfo=timezone.utc)
# A token and the thread id behind it, as reported on Stack Overflow 50800330.
TOKEN, THREAD = "FMfcgxvzLhhSPCtzSXwHlfFgGQtTjVKn", "1672c124d784ff7c"


@pytest.mark.parametrize(
    "text,expected",
    [
        (f"https://mail.google.com/mail/u/0/#inbox/{TOKEN}", ("id", THREAD)),
        (f"https://mail.google.com/mail/u/1/#search/acme/{TOKEN}?compose=new", ("id", THREAD)),
        (f"https://mail.google.com/mail/u/0/#all/{THREAD}", ("id", THREAD)),
        (THREAD, ("id", THREAD)),
        (
            "https://mail.google.com/mail/u/0/?view=om&permmsgid=msg-f%3A1617567580158230396",
            ("id", THREAD),
        ),
        ("https://mail.google.com/mail/u/0/#inbox", ("unreadable", "")),
        ("https://mail.google.com/mail/u/0/#sent/QgrcJHsBpWPmnnnotARealToken", ("unreadable", "")),
        ("<abc@mail.acme.com>", ("search", "rfc822msgid:abc@mail.acme.com")),
        ("jane@acme.com", ("search", "{rfc822msgid:jane@acme.com from:jane@acme.com}")),
        ("from:jane@acme.com offer", ("search", "from:jane@acme.com offer")),
    ],
)
def test_parse(text, expected):
    assert parse(text) == expected


def mail(mid, day, subject, sender="Jane <jane@talentpartners.io>", thread=THREAD, body=""):
    return make_message(
        subject,
        body=body,
        sender=sender,
        message_id=mid,
        thread_id=thread,
        date=BASE + timedelta(days=day),
    )


MISSED = [
    mail("m1", 2, "Catching up", body="Are you free to talk on Tuesday?"),
    mail("m2", 3, "Re: Catching up", body="We will not be moving forward."),
]


class FakeGmail:
    def __init__(self, messages):
        self.messages = {m.message_id: m for m in messages}

    def get_thread(self, thread_id):
        found = [m for m in self.messages.values() if m.thread_id == thread_id]
        if not found:
            error = RuntimeError("not found")
            error.resp = type("Resp", (), {"status": 404})()
            raise error
        return found

    def get_message(self, message_id):
        return self.messages[message_id]

    def iter_message_ids(self, query, limit=0):
        return iter(list(self.messages)[: limit or None] if "talentpartners" in query else [])

    def profile_email(self):
        return "me@example.com"


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "web.db"
    with Store(path) as store:
        store.record(
            mail("a1", 0, "Thanks for applying to Acme", "Acme <jobs@acme.com>", "t-a"),
            Classification("applied", 8, "Acme", "Data Engineer"),
        )
    return path


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(web_mod, "ensure_data_dir", lambda: None)
    monkeypatch.setattr(web_mod, "get_credentials", lambda **kwargs: object())
    monkeypatch.setattr(web_mod, "GmailClient", lambda creds: FakeGmail(MISSED))
    return TestClient(web_mod.create_app(db, llm_mode="off"))


def test_find_by_link_then_add_several_steps_to_an_application(client, db):
    found = client.post(
        "/api/emails/find", json={"query": f"https://mail.google.com/mail/u/0/#inbox/{TOKEN}"}
    ).json()["emails"]
    assert [m["id"] for m in found] == ["m1", "m2"]
    assert found[0]["current_id"] is None

    added = client.post(
        "/api/emails/add",
        json={
            "application_id": 1,
            "emails": [{"id": "m2", "kind": "rejected"}, {"id": "m1", "kind": "interview"}],
        },
    )
    assert added.status_code == 201, added.text

    detail = client.get("/api/applications/1").json()
    assert detail["application"]["status"] == "rejected"
    assert [e["kind"] for e in detail["events"]] == ["applied", "interview", "rejected"]
    assert detail["events"][1]["source"] == "manual"

    # The thread is now known, so looking again says where it is.
    again = client.post("/api/emails/find", json={"query": THREAD}).json()["emails"]
    assert [m["current_id"] for m in again] == [1, 1]

    removed = client.delete(f"/api/events/{detail['events'][2]['id']}")
    assert removed.status_code == 200
    assert client.get("/api/applications/1").json()["application"]["status"] == "interview"


def test_new_application_needs_a_company(client):
    body = {"emails": [{"id": "m1", "kind": "interview"}]}
    assert client.post("/api/emails/add", json=body).status_code == 400

    added = client.post("/api/emails/add", json={**body, "company": "Globex"})
    app = client.get(f"/api/applications/{added.json()['application_id']}").json()
    assert app["application"]["company"] == "Globex"
    assert app["application"]["status"] == "interview"


def test_unreadable_link_and_empty_search(client):
    bad = client.post(
        "/api/emails/find", json={"query": "https://mail.google.com/mail/u/0/#inbox"}
    )
    assert bad.status_code == 422 and "search words" in bad.json()["detail"]
    assert client.post("/api/emails/find", json={"query": "nothing"}).json() == {"emails": []}
    found = client.post("/api/emails/find", json={"query": "from:talentpartners.io"})
    assert len(found.json()["emails"]) == 2


class Rejecting:
    """A classifier that still thinks none of it is about a job."""

    llm_active = False
    failures = 0
    disabled_reason = None
    last_review = None

    def analyze(self, message):
        return None, "rules"


@pytest.mark.parametrize("track_sent", [False, True])
def test_an_added_email_survives_ignore_and_recheck(db, track_sent):
    message = MISSED[0]
    with Store(db) as store:
        store.ignore_message("m1", "rules-v8")
        assert store.suggest_application(message)["ignored"]

        store.add_email(message, "interview", 1)
        run_sync(
            store,
            FakeGmail(MISSED[:1]),
            Rejecting(),
            query="talentpartners",
            recheck=True,
            track_sent=track_sent,
        )

        assert [e.message_id for e in store.get_events(1)] == ["a1", "m1"]
        assert store.get_application(1).status == "interview"
        assert "m1" not in store.ignored_message_ids()


def test_an_email_filed_elsewhere_moves(db):
    with Store(db) as store:
        _, other = store.record(MISSED[0], Classification("outreach", 8, "Talentpartners"))
        store.add_email(MISSED[0], "interview", 1)

        assert store.get_application(other) is None
        assert [e.kind for e in store.get_events(1)] == ["applied", "interview"]
        assert store.hand_added_ids() == {"m1"}


def test_a_reply_in_a_filed_thread_is_suggested_there(db):
    with Store(db) as store:
        store.add_email(MISSED[0], "interview", 1)
        assert store.suggest_application(MISSED[1])["suggested_id"] == 1


def test_refiling_an_agency_email_does_not_rename_the_employer(db):
    with Store(db) as store:
        store.record(MISSED[0], Classification("outreach", 8, "Talentpartners"))
        store.move_message("m1", 1)

        assert store._company_aliases(1) == []
        later = mail("m9", 5, "Your interview", thread="t-9")
        _, other = store.record(later, Classification("interview", 8, "Talentpartners"))
        assert other != 1
