import json


def sweep_records(runs_dir):
    out = []
    for path in runs_dir.glob("*.json"):
        out.append(json.loads(path.read_text()))
    return out


def emit_event(outbox_path):
    lines = outbox_path.read_text().splitlines()
    seq = int(json.loads(lines[-1])["seq"]) if lines else 0
    return seq + 1


class Ledger:
    def recent(self, con):
        sql = ("SELECT job_id, record FROM events"
               " WHERE kind IN (?) ORDER BY id DESC")
        return con.execute(sql, ("run",)).fetchall()


def sent_messages(conn):
    return conn.execute(
        "SELECT * FROM messages WHERE state = 'sent'"
        " ORDER BY id").fetchall()


def every_record(store):
    return list(store.iter_all())
