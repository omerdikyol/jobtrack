"""Place mail that names its employer only in passing, such as a recruiter
writing from their own domain, and recognise a second application to a job."""

from __future__ import annotations

import re
import unicodedata
from datetime import timedelta

from jobtrack.classify import ATS_DOMAINS, FREEMAIL_DOMAINS, fold
from jobtrack.models import EmailMessage

CLOSED = ("rejected", "offer")
# Confirmations of one submission arrive within this; a second one later is new.
SAME_SUBMISSION = timedelta(days=1)
MAX_CANDIDATES = 6


def words(text: str | None) -> str:
    """Lower-case ASCII words padded with spaces, for whole-word containment."""
    plain = (
        unicodedata.normalize("NFKD", (text or "").casefold().replace("ı", "i"))
        .encode("ascii", "ignore")
        .decode()
    )
    return f" {' '.join(re.findall(r'[a-z0-9]+', plain))} "


def reapplied(earlier: list, sender: str, thread_id: str | None, date) -> bool:
    """Whether a confirmation dated ``date`` starts a new application.

    ``earlier`` holds ``(kind, sender, thread_id, date)`` for the mail the
    matched application already had before it. True after a rejection or offer,
    or when LinkedIn, which confirms a submission once, confirms again.
    """
    if not earlier:
        return False
    linkedin = "linkedin.com" in (sender or "").lower()
    closed = [e for e in earlier if e[0] in CLOSED]
    if closed:
        if thread_id and any(e[2] == thread_id for e in closed):
            return False
        # An instant rejection can beat the other channel's confirmation.
        other_channel = all(("linkedin.com" in e[1].lower()) != linkedin for e in earlier)
        return not (other_channel and date - min(e[3] for e in earlier) < SAME_SUBMISSION)
    return linkedin and any(
        e[0] == "applied" and "linkedin.com" in e[1].lower() and date - e[3] >= SAME_SUBMISSION
        for e in earlier
    )


def place(msg: EmailMessage, kind: str, company: str | None, role: str | None, apps: list):
    """``(application id, [])`` when sure, else ``(None, candidate ids)``.

    ``apps`` are dicts with id, names (company and aliases), role, status and
    last_event_at. Sure means one employer, one open application that fits,
    and the employer named where a mention is not incidental: the subject, the
    sender, or alongside the job title.
    """
    if kind in ("applied", "viewed", "incomplete"):
        return None, []
    domain = msg.sender_email.rpartition("@")[2].lower()
    linkedin = domain.endswith("linkedin.com")
    labels = (
        []
        if domain in FREEMAIL_DOMAINS or any(domain.endswith(d) for d in ATS_DOMAINS)
        else [part.replace("-", "") for part in domain.split(".")[:-1]]
    )
    headline = words(f"{msg.subject} {msg.sender_name}")
    body = fold(f"{msg.snippet} {(msg.body or '')[:8000]}")
    everything = words(f"{msg.subject} {msg.snippet} {(msg.body or '')[:8000]}")
    stated = words(company).strip()
    title = words(role).strip()

    hits, titled, strong = [], set(), set()
    for app in apps:
        app_title = words(app["role"]).strip()
        if _other_requisition(app_title, title):
            continue
        # One-word titles ("Developer") appear in any recruiting mail.
        if app_title and (
            app_title == title or (" " in app_title and f" {app_title} " in everything)
        ):
            titled.add(app["id"])
        for name in app["names"]:
            key = words(name).strip()
            if len(key) < 3:
                continue
            squeezed = key.replace(" ", "")
            if (
                key == stated
                or f" {key} " in headline
                or (len(squeezed) >= 4 and squeezed in labels)
            ):
                strong.add(app["id"])
                hits.append(app)
                break
            # Case-sensitive in running text: "Apply" the company, not the verb.
            if not linkedin and re.search(r"(?<!\w)" + re.escape(fold(name)) + r"(?!\w)", body):
                hits.append(app)
                break
    if kind == "outreach":
        hits = [a for a in hits if a["id"] in strong]

    def ranked(items):
        items = sorted(items, key=lambda a: a["last_event_at"], reverse=True)
        items.sort(key=lambda a: (a["id"] not in titled, a["status"] in CLOSED))
        return [a["id"] for a in items[:MAX_CANDIDATES]]

    if not hits:
        if kind == "outreach" or linkedin:
            return None, []
        return None, ranked([a for a in apps if a["id"] in titled and a["status"] not in CLOSED])

    if kind != "outreach" and len({words(a["names"][0]) for a in hits}) == 1:
        named = [a for a in hits if a["id"] in titled]
        open_ = [a for a in hits if a["status"] not in CLOSED]
        pick = None
        if len(named) == 1:
            pick = named[0]
        elif not named and len(open_) == 1 and open_[0]["id"] in strong:
            if not title or not words(open_[0]["role"]).strip():
                pick = open_[0]
        if pick and pick["status"] not in CLOSED:
            return pick["id"], []
    return None, ranked(hits)


def _other_requisition(a: str, b: str) -> bool:
    ids_a, ids_b = (set(re.findall(r"\b\d{3,}\b", x)) for x in (a, b))
    return bool(ids_a and ids_b and not ids_a & ids_b)
