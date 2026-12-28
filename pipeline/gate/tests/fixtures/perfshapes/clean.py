import json


def load_one(path):
    return json.loads(path.read_text())


def recent_bounded(con):
    return con.execute(
        "SELECT job_id, record FROM events"
        " ORDER BY id DESC LIMIT ?", (10,)).fetchall()


def tail_events(path):
    with path.open("rb") as fh:
        fh.seek(0, 2)
        return fh.tell()


def one_record(conn, run_id):
    return conn.execute(
        "SELECT * FROM runs WHERE run_id = ?",
        (run_id,)).fetchall()


def per_job_counts(conn):
    return conn.execute(
        "SELECT job_id, COUNT(*) FROM events"
        " GROUP BY job_id").fetchall()


def stream_events(conn):
    for row in conn.execute(
            "SELECT id, record FROM events WHERE id > ?",
            (0,)):
        yield row
