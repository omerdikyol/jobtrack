"""Repeat applications, recruiter mail from elsewhere, and hand-added steps."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from jobtrack.models import Classification
from jobtrack.store import Store
from jobtrack.web import create_app
from jobtrack.workspace import overview
from tests.helpers import make_message

BASE = datetime(2026, 11, 29, 9, tzinfo=timezone.utc)
LINKEDIN = "LinkedIn <jobs-noreply@linkedin.com>"
SENT = "Başvurunuz AnkaGo şirketine gönderildi"
ROLE = "Backend & AI Engineer"


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "test.db", ghost_after_days=0) as s:
        yield s


def mail(mid, day, subject=SENT, sender=LINKEDIN, thread=None, body="", job_url=""):
    message = make_message(
        subject,
        message_id=mid,
        thread_id=thread or mid,
        sender=sender,
        date=BASE + timedelta(days=day),
        body=body,
    )
    message.job_url = job_url
    return message


def said(kind, company="AnkaGo", role=ROLE):
    return Classification(kind=kind, score=8, company=company, role=role, matched=[kind])


def ankago(store, second_role=ROLE):
    """The reported timeline: applied, rejected, applied again."""
    history = [
        (mail("a1", 0, thread="t"), said("applied")),
        (mail("r1", 3, "AnkaGo şirketindeki başvurunuz"), said("rejected")),
        (mail("a2", 6, thread="t"), said("applied", role=second_role)),
    ]
    return [store.record(m, c)[1] for m, c in history], history


@pytest.mark.parametrize("second_role", [ROLE, None])
def test_applying_again_after_rejection_is_a_new_application(store, second_role):
    (first, rejected, second), history = ankago(store, second_role)

    assert first == rejected != second
    assert store.get_application(first).status == "rejected"
    assert store.get_application(second).status == "applied"

    # The next rejection answers the open attempt, not the closed one.
    _, answered = store.record(mail("r2", 9, "Update"), said("rejected"))
    assert answered == second

    # A full recheck keeps them apart.
    for message, cls in history:
        store.record(message, cls, replace=True)
    assert len(store.list_applications()) == 2
    assert [e.message_id for e in store.get_events(first)] == ["a1", "r1"]


def test_third_attempt_and_edits_keep_working(store):
    (_, _, second), _ = ankago(store)
    store.record(mail("r2", 9, "Update"), said("rejected"))
    _, third = store.record(mail("a3", 12), said("applied"))

    assert third != second and len(store.list_applications()) == 3
    # Saving the detail form of a repeat must not collide with its sibling.
    store.update_application(third, {"company": "AnkaGo", "role": ROLE, "notes": "x"})


def test_the_other_channel_confirming_is_not_a_new_application(store):
    _, first = store.record(mail("a1", 0), said("applied"))
    _, twin = store.record(
        mail("a2", 0.01, "Thanks for applying", sender="AnkaGo <hr@ankago.com>"),
        said("applied"),
    )
    assert twin == first


def test_linkedin_confirming_another_posting_is_a_new_application(store):
    _, first = store.record(mail("a1", 0, job_url="https://l/jobs/view/1/"), said("applied"))
    _, second = store.record(mail("a2", 0.1, job_url="https://l/jobs/view/2/"), said("applied"))
    assert first != second


def test_already_merged_history_can_be_split(store):
    (first, _, second), _ = ankago(store)
    # Put it into the state the old matching left behind.
    with store.conn:
        store.conn.execute("UPDATE events SET application_id = ?", (first,))
        store.conn.execute("DELETE FROM applications WHERE id = ?", (second,))

    (question,) = store.reviews()
    assert question["type"] == "split" and question["message_id"] == "a2"
    new = store.split_application("a2")

    assert store.get_application(first).status == "rejected"
    assert store.get_application(new).status == "applied"
    assert store.reviews() == []


def recruiter(mid, subject, body="", name="Jane <jane@talentpartners.io>"):
    return mail(mid, 5, subject, sender=name, body=body)


def test_recruiter_from_another_domain_joins_the_application(store):
    _, app = store.record(mail("a1", 0), said("applied"))
    _, joined = store.record(
        recruiter("x", "Interview for your AnkaGo application"),
        said("interview", company="Talentpartners", role=None),
    )
    assert joined == app
    assert store.reviews() == []


def test_an_uncertain_recruiter_mail_asks(store):
    _, backend = store.record(mail("a1", 0), said("applied"))
    _, data = store.record(mail("a2", 0), said("applied", role="Data Engineer"))
    _, new = store.record(
        recruiter("x", "Your AnkaGo interview"),
        said("interview", company="Talentpartners", role=None),
    )

    assert new not in (backend, data)
    (question,) = store.reviews()
    assert sorted(question["candidates"]) == sorted([backend, data])

    assert store.move_message("x", data)
    assert store.get_application(data).status == "interview"
    assert store.get_application(new) is None
    assert store.reviews() == []


@pytest.mark.parametrize(
    "subject,body",
    [
        # Only mentioned in passing.
        ("Interview invitation", "We saw you worked with AnkaGo before."),
        # Only the title matches.
        ("Interview invitation", f"About the {ROLE} position."),
    ],
)
def test_weak_evidence_is_never_attached_silently(store, subject, body):
    _, app = store.record(mail("a1", 0), said("applied"))
    _, new = store.record(
        recruiter("x", subject, body), said("interview", company="Talentpartners", role=None)
    )
    assert new != app
    assert store.reviews()[0]["candidates"] == [app]

    store.dismiss_review("x")
    assert store.reviews() == []


def test_phone_rejection_is_a_step_and_can_be_undone(tmp_path):
    db = tmp_path / "web.db"
    client = TestClient(create_app(db_path=db, llm_mode="off"))
    app = client.post("/api/applications", json={"company": "Acme"}).json()["application"]
    url = f"/api/applications/{app['id']}"

    added = client.post(f"{url}/steps", json={"kind": "rejected", "note": "by phone"})
    assert added.json()["application"]["status"] == "rejected"
    step = client.get(url).json()["events"][-1]
    assert step["source"] == "manual" and step["snippet"] == "by phone"

    assert client.delete(f"/api/events/{step['id']}").status_code == 200
    assert client.get(url).json()["application"]["status"] == "applied"
    only = client.get(url).json()["events"][0]
    assert client.delete(f"/api/events/{only['id']}").status_code == 400


def test_silence_alone_does_not_need_attention(store):
    store.record(mail("a1", -400), said("applied"))
    assert overview(store)["attention"] == []


def test_review_endpoints(tmp_path):
    db = tmp_path / "web.db"
    with Store(db) as store:
        _, app = store.record(mail("a1", 0), said("applied"))
        store.record(
            recruiter("x", "Interview invitation", f"The {ROLE} role."),
            said("interview", company="Talentpartners", role=None),
        )
    client = TestClient(create_app(db_path=db, llm_mode="off"))
    (question,) = client.get("/api/overview").json()["reviews"]
    answer = client.post(
        f"/api/reviews/{question['message_id']}/accept", json={"target_id": app}
    )
    assert answer.json() == {"application_id": app}
    assert client.get("/api/overview").json()["reviews"] == []


URL = "https://www.linkedin.com/jobs/view/7/"


@pytest.mark.parametrize("merged_by_old_matching", [False, True])
def test_rejection_with_the_job_link_reaches_the_open_attempt(store, merged_by_old_matching):
    _, first = store.record(mail("a1", 0, job_url=URL), said("applied"))
    store.record(mail("r1", 3, "Update", job_url=URL), said("rejected"))
    _, second = store.record(mail("a2", 6, job_url=URL), said("applied"))
    if merged_by_old_matching:
        with store.conn:
            store.conn.execute("UPDATE events SET application_id = ?", (first,))
            store.conn.execute("DELETE FROM applications WHERE id = ?", (second,))
        second = store.split_application("a2")

    _, answered = store.record(mail("r2", 9, "Update", job_url=URL), said("rejected"))

    assert answered == second != first


def test_recheck_places_recruiter_mail_that_sits_alone(store):
    message = recruiter("x", "Interview for your AnkaGo application")
    cls = said("interview", company="Talentpartners", role=None)
    # Imported before the application it belongs to was known.
    _, orphan = store.record(message, cls)
    _, app = store.record(mail("a1", 0), said("applied"))

    _, placed = store.record(message, cls, replace=True)

    assert placed == app and store.get_application(orphan) is None


def test_recheck_asks_once_about_an_old_orphan(store):
    message = recruiter("x", "Interview invitation", f"The {ROLE} role.")
    cls = said("interview", company="Talentpartners", role=None)
    store.record(message, cls)
    store.record(mail("a1", 0), said("applied"))

    store.record(message, cls, replace=True)
    assert [q["message_id"] for q in store.reviews()] == ["x"]

    store.dismiss_review("x")
    store.record(message, cls, replace=True)
    assert store.reviews() == []


def test_backfill_fills_only_empty_job_urls(store):
    _, plain = store.record(mail("b1", 0), said("applied"))
    _, kept = store.record(mail("b2", 1, job_url="https://l/jobs/view/9/"), said("applied", role="Other"))
    before = store.conn.execute("SELECT status, role, last_event_at FROM applications ORDER BY id").fetchall()
    fetched = []

    def fetch(message_id):
        fetched.append(message_id)
        return mail(message_id, 0, job_url="https://www.linkedin.com/jobs/view/5/")

    assert store.backfill_job_urls(fetch, dry_run=True) == (1, 1)
    assert store.conn.execute("SELECT job_url FROM applications WHERE id=?", (plain,)).fetchone()[0] in (None, "")
    assert store.backfill_job_urls(fetch) == (1, 1)
    urls = dict(store.conn.execute("SELECT id, job_url FROM applications").fetchall())
    assert urls[plain] == "https://www.linkedin.com/jobs/view/5/"
    assert urls[kept] == "https://l/jobs/view/9/"
    assert "b2" not in fetched
    after = store.conn.execute("SELECT status, role, last_event_at FROM applications ORDER BY id").fetchall()
    assert before == after


def test_each_interview_is_marked_completed_on_its_own(tmp_path):
    client = TestClient(create_app(db_path=tmp_path / "web.db", llm_mode="off"))
    app = client.post("/api/applications", json={"company": "Acme"}).json()["application"]
    url = f"/api/applications/{app['id']}"
    for _ in range(3):
        client.post(f"{url}/steps", json={"kind": "interview"})
    interviews = [e for e in client.get(url).json()["events"] if e["kind"] == "interview"]
    assert len(interviews) == 3 and not any(e["completed_on"] for e in interviews)

    assert client.patch(f"/api/events/{interviews[0]['id']}", json={"completed": True}).status_code == 200
    done = [e["completed_on"] is not None for e in client.get(url).json()["events"] if e["kind"] == "interview"]
    assert done == [True, False, False]
    assert client.get(url).json()["application"]["status"] == "interview"

    client.patch(f"/api/events/{interviews[0]['id']}", json={"completed": False})
    assert not any(e["completed_on"] for e in client.get(url).json()["events"])

    applied = client.get(url).json()["events"][0]
    assert client.patch(f"/api/events/{applied['id']}", json={"completed": True}).status_code == 400
    assert client.patch("/api/events/99999", json={"completed": True}).status_code == 404


def test_application_is_completed_only_when_every_interview_is(tmp_path):
    client = TestClient(create_app(db_path=tmp_path / "web.db", llm_mode="off"))
    app = client.post("/api/applications", json={"company": "Acme"}).json()["application"]
    url = f"/api/applications/{app['id']}"
    for _ in range(2):
        client.post(f"{url}/steps", json={"kind": "interview"})
    ids = [e["id"] for e in client.get(url).json()["events"] if e["kind"] == "interview"]

    def seen():
        listed = next(a for a in client.get("/api/applications").json()["applications"] if a["id"] == app["id"])
        return listed["interviews_done"], listed["interviews_total"], listed["status_label"]

    client.patch(f"/api/events/{ids[0]}", json={"completed": True})
    assert seen() == (1, 2, "Interviewing")
    client.patch(f"/api/events/{ids[1]}", json={"completed": True})
    assert seen() == (2, 2, "Interviewing (Completed)")


def test_an_interview_can_be_declined_and_declining_replaces_completing(tmp_path):
    client = TestClient(create_app(db_path=tmp_path / "web.db", llm_mode="off"))
    app = client.post("/api/applications", json={"company": "Acme"}).json()["application"]
    url = f"/api/applications/{app['id']}"
    for _ in range(2):
        client.post(f"{url}/steps", json={"kind": "interview"})
    ids = [e["id"] for e in client.get(url).json()["events"] if e["kind"] == "interview"]

    def label():
        return client.get(url).json()["application"]["status_label"]

    client.patch(f"/api/events/{ids[0]}", json={"completed": True})
    client.patch(f"/api/events/{ids[0]}", json={"declined": True})
    first = next(e for e in client.get(url).json()["events"] if e["id"] == ids[0])
    assert first["completed_on"] is None and first["declined_on"] is not None
    assert label() == "Interviewing"

    client.patch(f"/api/events/{ids[1]}", json={"declined": True})
    assert label() == "Interviewing (Declined)"
    client.patch(f"/api/events/{ids[1]}", json={"completed": True})
    assert label() == "Interviewing (Completed)"

    client.patch(f"/api/events/{ids[0]}", json={"declined": False})
    assert label() == "Interviewing"
    assert client.patch(f"/api/events/{ids[0]}", json={}).status_code == 422
    assert client.patch(f"/api/events/{ids[0]}", json={"completed": True, "declined": True}).status_code == 422


def test_an_emails_kind_can_be_corrected(tmp_path):
    client = TestClient(create_app(db_path=tmp_path / "web.db", llm_mode="off"))
    app = client.post("/api/applications", json={"company": "Acme"}).json()["application"]
    url = f"/api/applications/{app['id']}"
    client.post(f"{url}/steps", json={"kind": "interview"})
    event = next(e for e in client.get(url).json()["events"] if e["kind"] == "interview")
    path = f"/api/events/{event['id']}"
    client.patch(path, json={"completed": True})

    assert client.patch(path, json={"kind": "applied"}).status_code == 200
    detail = client.get(url).json()
    changed = next(e for e in detail["events"] if e["id"] == event["id"])
    assert changed["kind"] == "applied" and changed["completed_on"] is None
    assert detail["application"]["status"] == "applied"

    assert client.patch(path, json={"kind": "fiction"}).status_code == 422
    assert client.patch(path, json={"kind": "offer", "completed": True}).status_code == 422
    assert client.patch("/api/events/99999", json={"kind": "offer"}).status_code == 404


def test_a_corrected_synced_email_is_left_alone_by_sync(tmp_path):
    with Store(tmp_path / "s.db") as store:
        msg = make_message("Next steps", message_id="gmail1")
        _, app_id = store.record(msg, Classification("interview", 3, "Acme"))
        store.update_application(app_id, {"status_override": "offer"})
        event_id = store.conn.execute("SELECT id FROM events").fetchone()[0]
        assert store.set_event_kind(event_id, "incomplete") == app_id
        app = store.get_application(app_id)
        assert app.status == "incomplete" and app.status_override is None
        assert "gmail1" in store.hand_added_ids()
