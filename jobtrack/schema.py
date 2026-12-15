"""Additive, versioned SQLite migrations. Existing email history stays intact."""

from __future__ import annotations

import sqlite3

from jobtrack.categories import identity_key, infer_category

VERSION = 10


def migrate(conn: sqlite3.Connection) -> None:
    # Serialize startup across the web server and scheduled CLI processes.
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > VERSION:
            raise RuntimeError("This database needs a newer version of jobtrack.")
        if version < 1:
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(applications)")
            }
            for name, definition in {
                "notes": "TEXT NOT NULL DEFAULT ''",
                "follow_up_on": "TEXT",
                "status_override": "TEXT",
            }.items():
                if name not in columns:
                    conn.execute(
                        f"ALTER TABLE applications ADD COLUMN {name} {definition}"
                    )
            conn.execute("""CREATE TABLE IF NOT EXISTS sync_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                owner_pid INTEGER NOT NULL,
                query TEXT NOT NULL,
                dry_run INTEGER NOT NULL DEFAULT 0,
                scanned INTEGER NOT NULL DEFAULT 0,
                summary TEXT,
                error TEXT
            )""")
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_single_sync ON sync_runs(status) WHERE status = 'running'"
            )
            conn.execute("""CREATE TABLE IF NOT EXISTS ignored_messages (
                message_id TEXT NOT NULL,
                analysis_key TEXT NOT NULL,
                PRIMARY KEY (message_id, analysis_key)
            )""")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_date ON events(event_date DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_applications_activity ON applications(last_event_at DESC)"
            )
            conn.execute("PRAGMA user_version = 1")

        if version < 2:
            conn.execute(
                "ALTER TABLE applications ADD COLUMN category TEXT NOT NULL DEFAULT 'employment' CHECK(category IN ('employment', 'freelance'))"
            )
            for app in conn.execute(
                "SELECT id, company_key FROM applications"
            ).fetchall():
                emails = conn.execute(
                    "SELECT sender, subject, snippet FROM events WHERE application_id = ?",
                    (app["id"],),
                ).fetchall()
                if any(infer_category(*email) == "freelance" for email in emails):
                    conn.execute(
                        "UPDATE applications SET category = 'freelance', company_key = ? WHERE id = ?",
                        (identity_key(app["company_key"], "freelance"), app["id"]),
                    )
            conn.execute(
                "CREATE INDEX idx_applications_category ON applications(category, last_event_at DESC)"
            )
            conn.execute("PRAGMA user_version = 2")

        if version < 3:
            conn.execute("ALTER TABLE events ADD COLUMN review TEXT")
            conn.execute("""CREATE TABLE message_reviews (
                message_id TEXT PRIMARY KEY,
                subject TEXT NOT NULL,
                sender TEXT NOT NULL,
                event_date TEXT NOT NULL,
                status TEXT NOT NULL,
                review TEXT NOT NULL
            )""")
            conn.execute(
                "CREATE INDEX idx_reviews_status ON message_reviews(status, event_date DESC)"
            )
            conn.execute("PRAGMA user_version = 3")

        if version < 4:
            # Filled from the mail that announced the application; a correction
            # made in the workspace stays, exactly like notes and follow-up dates.
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(applications)")
            }
            if "location" not in columns:
                conn.execute("ALTER TABLE applications ADD COLUMN location TEXT")
            conn.execute("PRAGMA user_version = 4")

        # Intermediate builds stamped version 4 or 5 without the location
        # column or the merge table. Ensure both exist for any database that
        # predates version 6, without touching rows that are already there.
        columns = {row[1] for row in conn.execute("PRAGMA table_info(applications)")}
        if "location" not in columns:
            conn.execute("ALTER TABLE applications ADD COLUMN location TEXT")
        conn.execute("""CREATE TABLE IF NOT EXISTS application_merge_messages (
            message_id TEXT PRIMARY KEY,
            application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE
        )""")
        if version < 5:
            conn.execute("PRAGMA user_version = 5")

        # A snapshot keeps "mark as not an application" reversible. Marks made
        # before this table existed have no row here and can only be recovered
        # from their Gmail messages. Create it idempotently so an already
        # stamped database is healed too, then record the new schema version.
        conn.execute("""CREATE TABLE IF NOT EXISTS false_positive_marks (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            application_id INTEGER NOT NULL,
            company        TEXT NOT NULL,
            role           TEXT,
            category       TEXT NOT NULL DEFAULT 'employment',
            message_ids    TEXT NOT NULL,
            snapshot       TEXT NOT NULL,
            created_at     TEXT NOT NULL
        )""")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_false_positive_marks_created "
            "ON false_positive_marks(created_at DESC)"
        )
        if version < 6:
            conn.execute("PRAGMA user_version = 6")

        if version < 7:
            # Interview times, assessment deadlines, and meeting links.
            columns = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
            if "details" not in columns:
                conn.execute("ALTER TABLE events ADD COLUMN details TEXT")
            conn.execute("PRAGMA user_version = 7")

        if version < 8:
            # LinkedIn posting URL: ties follow-up mail to the exact job.
            columns = {row[1] for row in conn.execute("PRAGMA table_info(applications)")}
            if "job_url" not in columns:
                conn.execute("ALTER TABLE applications ADD COLUMN job_url TEXT")
            conn.execute("PRAGMA user_version = 8")

        if version < 9:
            # Set by the user when they took or skipped the assessment; no mail says so.
            columns = {row[1] for row in conn.execute("PRAGMA table_info(applications)")}
            for column in ("assessment_outcome", "assessment_outcome_on"):
                if column not in columns:
                    conn.execute(f"ALTER TABLE applications ADD COLUMN {column} TEXT")
            conn.execute("PRAGMA user_version = 9")

        if version < 10:
            # A pre-release build also stamped 9 with a different column
            # (assessment_done_on); heal databases that skipped the real v9.
            columns = {row[1] for row in conn.execute("PRAGMA table_info(applications)")}
            for column in ("assessment_outcome", "assessment_outcome_on"):
                if column not in columns:
                    conn.execute(f"ALTER TABLE applications ADD COLUMN {column} TEXT")
            conn.execute("PRAGMA user_version = 10")

        # A link to the CV that was sent, set by whatever made it (CV Studio). Purely
        # additive, so the version stays put here too.
        if "cv_url" not in {r[1] for r in conn.execute("PRAGMA table_info(applications)")}:
            conn.execute("ALTER TABLE applications ADD COLUMN cv_url TEXT")

        # Day the user marked an interview done (one interview = one event). Additive.
        if "completed_on" not in {r[1] for r in conn.execute("PRAGMA table_info(events)")}:
            conn.execute("ALTER TABLE events ADD COLUMN completed_on TEXT")
        # Day the user turned an interview down. Exclusive with completed_on.
        if "declined_on" not in {r[1] for r in conn.execute("PRAGMA table_info(events)")}:
            conn.execute("ALTER TABLE events ADD COLUMN declined_on TEXT")

        # Open "which application is this?" questions. Purely additive, so the
        # version stays put and an older jobtrack can still open the database.
        conn.execute("""CREATE TABLE IF NOT EXISTS match_suggestions (
            message_id TEXT PRIMARY KEY,
            candidates TEXT NOT NULL
        )""")
