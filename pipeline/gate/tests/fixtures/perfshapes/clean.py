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
