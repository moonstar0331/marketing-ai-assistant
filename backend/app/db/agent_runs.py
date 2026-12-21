from sqlite3 import Connection


LATEST_STEP = """s.attempt = (SELECT max(a.attempt) FROM agent_run_steps a
                               WHERE a.run_id = s.run_id AND a.channel = s.channel)"""


def get_run(db: Connection, campaign_id: str, run_id: str):
    row = db.execute("SELECT * FROM agent_runs WHERE campaign_id = ? AND id = ?", (campaign_id, run_id)).fetchone()
    if row is None:
        raise KeyError(run_id)
    return row


def latest_steps(db: Connection, run_id: str):
    return db.execute(f"""SELECT s.*, g.provider, g.status, g.external_dispatched_at, d.deleted_at, d.current_revision_id
                          FROM agent_run_steps s JOIN generation_requests g ON g.id = s.generation_request_id
                          JOIN drafts d ON d.id = g.draft_id WHERE s.run_id = ? AND {LATEST_STEP}
                          ORDER BY s.rowid""", (run_id,)).fetchall()


def active_run(db: Connection, campaign_id: str):
    return db.execute(f"""SELECT r.* FROM agent_runs r JOIN agent_run_steps s ON s.run_id = r.id
                          JOIN generation_requests g ON g.id = s.generation_request_id
                          WHERE r.campaign_id = ? AND r.cancelled_at IS NULL AND {LATEST_STEP}
                          AND g.status IN ('preview', 'queued', 'running') LIMIT 1""", (campaign_id,)).fetchone()
